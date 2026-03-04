"""
Slot matching: assign best images to slots using rules and hybrid scoring.
Uses Logic DSL (AND/OR/NOT/NAND/NOR + IDENTITY + POSE + OBJECT); pose/object in rule and scoring.
Global duplicate control via MAX_SLOT_USES_PER_IMAGE and penalty.
"""
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from ..models.models import (
    Image, Face, Slot, Sheet, SlotRule, IdentityRegistration, DetectedObject,
)
from ..services.crop import smart_crop_service
from ..services.logic_dsl import evaluate_logic, image_present_identity_ids
from ..services.ai.ranking import get_ranker, extract_features
from ..core.config import settings


def _slot_aspect(slot: Slot) -> float:
    w = slot.width_pct or 100.0
    h = slot.height_pct or 100.0
    return w / h if h else 1.0


def _image_pose_type(image: Image) -> str | None:
    """Return pose classification from technical_metadata.pose."""
    meta = image.technical_metadata or {}
    pose = meta.get("pose")
    if isinstance(pose, dict):
        return pose.get("type") or pose.get("classification")
    return str(pose) if pose else None


def _image_object_labels(image: Image) -> set:
    """Return set of detected object labels (lowercase)."""
    if not image.objects:
        return set()
    return {str(o.label).strip().lower() for o in image.objects if o.label}


def _image_satisfies_rule(image: Image, rule: SlotRule, identity_embeddings: dict) -> bool:
    """Check if image satisfies slot rule: logic_json DSL, pose_type, required_objects, must_include, min/max faces."""
    # Pose constraint (rule-level)
    if getattr(rule, "pose_type", None):
        img_pose = _image_pose_type(image)
        if not img_pose or img_pose.lower() != rule.pose_type.strip().lower():
            return False
    # Required objects (rule-level): at least one of required_objects must be present
    required_objs = getattr(rule, "required_objects", None) or []
    if required_objs:
        img_labels = _image_object_labels(image)
        want = {str(l).strip().lower() for l in required_objs}
        if not (want & img_labels):
            return False
    if not image.faces:
        if rule.min_faces and rule.min_faces > 0:
            return False
        if rule.logic_json:
            present = set()
            return evaluate_logic(rule.logic_json, present, None, _image_object_labels(image))
        return True
    face_embeddings = [np.asarray(f.embedding) for f in image.faces]
    if rule.min_faces and len(face_embeddings) < rule.min_faces:
        return False
    if rule.max_faces and len(face_embeddings) > rule.max_faces:
        return False
    if rule.min_quality_score and (image.quality_score or 0) < rule.min_quality_score:
        return False
    if rule.logic_json:
        present_ids = image_present_identity_ids(face_embeddings, identity_embeddings, threshold=0.5)
        if not evaluate_logic(rule.logic_json, present_ids, _image_pose_type(image), _image_object_labels(image)):
            return False
        return True
    # Fallback: must_include / must_not_include
    must_include = rule.must_include or []
    must_not_include = rule.must_not_include or []
    centroid_arr = {k: np.asarray(v) for k, v in identity_embeddings.items()}
    for ident_id in must_include:
        centroid = centroid_arr.get(ident_id)
        if centroid is None:
            continue
        sims = [np.dot(f, centroid) for f in face_embeddings]
        if not sims or max(sims) < 0.5:
            return False
    for ident_id in must_not_include:
        centroid = centroid_arr.get(ident_id)
        if centroid is None:
            continue
        sims = [np.dot(f, centroid) for f in face_embeddings]
        if any(s >= 0.5 for s in sims):
            return False
    return True


class _DefaultRule:
    must_include = None
    must_not_include = None
    min_faces = 0
    max_faces = None
    min_quality_score = 0.0
    pose_type = None
    required_objects = None


def _score_image(image: Image, rule, identity_embeddings: dict) -> float:
    """Hybrid score: quality, face size, smile, identity similarity, pose match, object relevance."""
    score = 0.0
    score += (image.quality_score or 0) * 0.22
    if image.faces:
        avg_smile = np.mean([f.smile_score or 0 for f in image.faces])
        score += avg_smile * 0.22
        must_include = getattr(rule, "must_include", None) or []
        if must_include and identity_embeddings:
            for ident_id in must_include:
                centroid = identity_embeddings.get(ident_id)
                if centroid is not None:
                    cen = np.asarray(centroid)
                    sims = [np.dot(np.asarray(f.embedding), cen) for f in image.faces]
                    score += max(sims) * 0.30
                    break
            else:
                score += 0.30
        else:
            score += 0.30
    else:
        score += 0.30
    if image.technical_metadata and "sharpness" in image.technical_metadata:
        score += min(1.0, image.technical_metadata["sharpness"] / 1000.0) * 0.12
    else:
        score += 0.12
    # Pose bonus: if rule has pose_type and image matches, small bonus
    if getattr(rule, "pose_type", None):
        img_pose = _image_pose_type(image)
        if img_pose and img_pose.lower() == rule.pose_type.strip().lower():
            score += 0.07
    # Object bonus: if rule has required_objects and image has one, small bonus
    required_objs = getattr(rule, "required_objects", None) or []
    if required_objs and image.objects:
        img_labels = _image_object_labels(image)
        if {str(l).strip().lower() for l in required_objs} & img_labels:
            score += 0.07
    # Eye-open filter: penalize images where all faces have eyes closed
    if image.faces:
        eye_scores = [f.eye_open_score for f in image.faces if f.eye_open_score is not None]
        if eye_scores and min(eye_scores) < 0.25:
            score *= 0.7  # Strong penalty if any face has eyes closed
        elif eye_scores:
            score += min(0.05, np.mean(eye_scores) * 0.05)  # Slight bonus for open eyes
    return min(1.0, score)


class SlotMatchingService:
    @staticmethod
    async def match_slots(album_id: int, db):
        # Load identity centroids for this album
        ident_result = await db.execute(
            select(IdentityRegistration).where(IdentityRegistration.album_id == album_id)
        )
        identities = ident_result.scalars().all()
        identity_embeddings = {}
        for ident in identities:
            if ident.face_embeddings_avg is not None:
                identity_embeddings[ident.id] = np.array(ident.face_embeddings_avg)

        slot_query = (
            select(Slot)
            .join(Sheet)
            .where(Sheet.album_id == album_id)
            .order_by(Sheet.order, Slot.z_index)
        )
        result = await db.execute(slot_query)
        slots = result.scalars().all()

        img_query = (
            select(Image)
            .where(Image.album_id == album_id, Image.status == "ANALYZED")
            .options(selectinload(Image.faces), selectinload(Image.objects))
        )
        img_result = await db.execute(img_query)
        available_images = img_result.scalars().all()

        # Load slot rules for these slots
        slot_ids = [s.id for s in slots]
        rule_result = await db.execute(select(SlotRule).where(SlotRule.slot_id.in_(slot_ids)))
        rules_by_slot = {r.slot_id: r for r in rule_result.scalars().all()}

        max_uses = getattr(settings, "MAX_SLOT_USES_PER_IMAGE", 1) or 1
        penalty = getattr(settings, "DUPLICATE_USE_PENALTY", 0.5) or 0.5
        used_image_counts: dict[int, int] = {}
        for slot in slots:
            rule = rules_by_slot.get(slot.id)
            best_image = None
            best_score = -1.0
            slot_aspect = _slot_aspect(slot)

            ranker = get_ranker()
            rule_or_default = rule or _DefaultRule()
            for img in available_images:
                prior_uses = used_image_counts.get(img.id, 0)
                if prior_uses >= max_uses:
                    continue
                if rule and not _image_satisfies_rule(img, rule, identity_embeddings):
                    continue
                hybrid = _score_image(img, rule_or_default, identity_embeddings)
                # Duplicate penalty: reduce score each time image already used
                if prior_uses > 0:
                    hybrid *= penalty ** prior_uses
                meta = img.technical_metadata or {}
                w = img.width or meta.get("width", 1)
                h = img.height or meta.get("height", 1)
                feats = extract_features(img, rule_or_default, identity_embeddings, w, h)
                rank_score = ranker.predict(feats)
                if rank_score is not None:
                    sc = 0.6 * rank_score + 0.4 * hybrid
                else:
                    sc = hybrid
                if prior_uses > 0:
                    sc *= penalty ** prior_uses
                if sc > best_score:
                    best_score = sc
                    best_image = img

            if best_image:
                slot.image_id = best_image.id
                slot.score = best_score
                slot.status = "AUTO_FILLED"
                used_image_counts[best_image.id] = used_image_counts.get(best_image.id, 0) + 1
                face_bboxes = [f.bounding_box for f in best_image.faces]
                meta = best_image.technical_metadata or {}
                crop_region = smart_crop_service.calculate_crop(
                    {"width": best_image.width or meta.get("width", 1), "height": best_image.height or meta.get("height", 1)},
                    face_bboxes,
                    slot_aspect,
                )
                slot.crop_data = {
                    "crop_region": crop_region,
                    "scale": 1.0,
                    "offset_x": 0.0,
                    "offset_y": 0.0,
                    "rotation": 0.0,
                }

        await db.commit()
        return f"Matched {len(used_image_counts)} slots to images"


slot_matching_service = SlotMatchingService()
