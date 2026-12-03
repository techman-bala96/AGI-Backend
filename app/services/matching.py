"""
Slot matching: assign best images to slots using ATU slot_brief + rules + hybrid scoring.

Uses Logic DSL; resolves must_include_roles / must_exclude_roles against registered
identity role_key; scores scene_type via TN event lexicon; rejects defective frames.
"""
from __future__ import annotations

import numpy as np

from ..core.config import settings
from ..models.models import Image, Slot, SlotRule
from ..repositories.slot_matching_repository import SlotMatchingRepository
from ..services.crop import smart_crop_service
from ..services.logic_dsl import evaluate_logic, image_present_identity_ids
from ..services.ai.ranking import get_ranker, extract_features
from ..services.scene_match import has_defect, scene_relevance_score
from ..services.shot_taxonomy import assignment_problems, classify_shot, shot_types


def _slot_aspect(slot: Slot) -> float:
    w = slot.width_pct or 100.0
    h = slot.height_pct or 100.0
    return w / h if h else 1.0


def _image_pose_type(image: Image) -> str | None:
    meta = image.technical_metadata or {}
    pose = meta.get("pose")
    if isinstance(pose, dict):
        return pose.get("type") or pose.get("classification")
    return str(pose) if pose else None


def _image_object_labels(image: Image) -> set:
    if not image.objects:
        return set()
    return {str(o.label).strip().lower() for o in image.objects if o.label}


def _norm_role(value: str | None) -> str:
    return (value or "").strip().lower().replace(" ", "_").replace("-", "_")


def _identity_ids_for_roles(
    role_keys: list[str] | None,
    identities: list,
) -> list[int]:
    """Map role keys → identity registration IDs (may be empty if not registered yet)."""
    if not role_keys:
        return []
    want = {_norm_role(r) for r in role_keys if r}
    ids: list[int] = []
    for ident in identities:
        key = _norm_role(getattr(ident, "role_key", None))
        label = _norm_role(getattr(ident, "label", None))
        if key in want or label in want:
            ids.append(ident.id)
    return ids


def _resolve_rule_identities(rule: SlotRule, identities: list) -> tuple[list[int], list[int]]:
    """Merge explicit identity IDs with role-key resolution."""
    include = list(rule.must_include or [])
    exclude = list(rule.must_not_include or [])
    for iid in _identity_ids_for_roles(getattr(rule, "must_include_roles", None), identities):
        if iid not in include:
            include.append(iid)
    for iid in _identity_ids_for_roles(getattr(rule, "must_exclude_roles", None), identities):
        if iid not in exclude:
            exclude.append(iid)
    # Default: exclude identities whose role is photographer/second_shooter if rule asks exclude roles
    return include, exclude


def _present_role_keys(image: Image, identities: list, identity_embeddings: dict) -> set[str]:
    present: set[str] = set()
    faces = [np.asarray(face.embedding) for face in (image.faces or []) if getattr(face, "embedding", None) is not None]
    if not faces:
        return present
    for ident in identities:
        centroid = identity_embeddings.get(ident.id)
        if centroid is None or not getattr(ident, "role_key", None):
            continue
        vector = np.asarray(centroid)
        if any(float(np.dot(face, vector)) >= 0.5 for face in faces):
            present.add(_norm_role(ident.role_key))
    return present


def _image_satisfies_rule(
    image: Image,
    rule: SlotRule,
    identity_embeddings: dict,
    identities: list,
) -> bool:
    must_include, must_not_include = _resolve_rule_identities(rule, identities)

    if getattr(rule, "pose_type", None):
        img_pose = _image_pose_type(image)
        if not img_pose or img_pose.lower() != rule.pose_type.strip().lower():
            return False

    required_objs = getattr(rule, "required_objects", None) or []
    if required_objs:
        img_labels = _image_object_labels(image)
        want = {str(l).strip().lower() for l in required_objs}
        # Soften: if objects not detected on image at all, don't hard-fail (models may be stubbed)
        if img_labels and not (want & img_labels):
            # Allow through if scene_type keyword also missing — scoring will demote
            scene = (getattr(rule, "scene_type", None) or "").lower()
            if scene and any(scene in lab for lab in img_labels):
                pass
            else:
                # Hard fail only when YOLO labels exist but none match
                return False

    if has_defect(image, min_quality=float(getattr(rule, "min_quality_score", 0) or 0) or 0.12):
        return False

    known_shots = set(shot_types())
    wanted_shot = getattr(rule, "scene_type", None)
    if wanted_shot not in known_shots:
        wanted_shot = None
    required_roles = list(getattr(rule, "must_include_roles", None) or [])
    labels = set(_image_object_labels(image))
    meta = image.technical_metadata or {}
    for key in ("scene_tags", "tags"):
        extra = meta.get(key)
        if isinstance(extra, list):
            labels.update(str(item).lower() for item in extra)
    predicted = classify_shot(labels, len(image.faces or []), _image_pose_type(image))
    present_roles = _present_role_keys(image, identities, identity_embeddings)
    if assignment_problems(
        wanted_shot=wanted_shot,
        predicted_shot=predicted,
        required_roles=required_roles,
        present_roles=present_roles,
    ):
        return False

    if not image.faces:
        if rule.min_faces and rule.min_faces > 0:
            return False
        if rule.logic_json:
            return evaluate_logic(rule.logic_json, set(), None, _image_object_labels(image))
        if must_include:
            return False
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
        if not evaluate_logic(
            rule.logic_json, present_ids, _image_pose_type(image), _image_object_labels(image)
        ):
            return False
        return True

    centroid_arr = {k: np.asarray(v) for k, v in identity_embeddings.items()}
    for ident_id in must_include:
        centroid = centroid_arr.get(ident_id)
        if centroid is None:
            # Identity registered without embedding yet — cannot satisfy
            continue
        sims = [float(np.dot(f, centroid)) for f in face_embeddings]
        if not sims or max(sims) < 0.5:
            return False
    # If roles were required but none of those identities have embeddings, keep candidate
    # only when no must_include IDs resolved with embeddings
    required_with_emb = [i for i in must_include if i in centroid_arr]
    if must_include and required_with_emb:
        # already checked above
        pass
    elif getattr(rule, "must_include_roles", None) and not must_include:
        return False

    for ident_id in must_not_include:
        centroid = centroid_arr.get(ident_id)
        if centroid is None:
            continue
        sims = [float(np.dot(f, centroid)) for f in face_embeddings]
        if any(s >= 0.5 for s in sims):
            return False
    return True


class _DefaultRule:
    must_include = None
    must_not_include = None
    must_include_roles = None
    must_exclude_roles = None
    min_faces = 0
    max_faces = None
    min_quality_score = 0.0
    pose_type = None
    required_objects = None
    scene_type = None
    chapter = None


def _score_image(
    image: Image,
    rule,
    identity_embeddings: dict,
    identities: list,
    slot: Slot | None = None,
) -> float:
    score = 0.0
    score += (image.quality_score or 0) * 0.18

    must_include, _ = _resolve_rule_identities(rule, identities) if not isinstance(rule, _DefaultRule) else ([], [])
    if isinstance(rule, _DefaultRule):
        must_include = list(getattr(rule, "must_include", None) or [])

    if image.faces:
        avg_smile = float(np.mean([f.smile_score or 0 for f in image.faces]))
        score += avg_smile * 0.18
        if must_include and identity_embeddings:
            matched = False
            for ident_id in must_include:
                centroid = identity_embeddings.get(ident_id)
                if centroid is not None:
                    cen = np.asarray(centroid)
                    sims = [float(np.dot(np.asarray(f.embedding), cen)) for f in image.faces]
                    score += max(sims) * 0.28
                    matched = True
                    break
            if not matched:
                score += 0.10
        else:
            score += 0.22
    else:
        score += 0.20

    if image.technical_metadata and "sharpness" in image.technical_metadata:
        score += min(1.0, image.technical_metadata["sharpness"] / 1000.0) * 0.10
    else:
        score += 0.08

    if getattr(rule, "pose_type", None):
        img_pose = _image_pose_type(image)
        if img_pose and img_pose.lower() == rule.pose_type.strip().lower():
            score += 0.07

    required_objs = getattr(rule, "required_objects", None) or []
    if required_objs and image.objects:
        img_labels = _image_object_labels(image)
        if {str(l).strip().lower() for l in required_objs} & img_labels:
            score += 0.07

    # Scene brief from rule + slot.instructions
    scene_type = getattr(rule, "scene_type", None)
    chapter = getattr(rule, "chapter", None)
    instruction_text = None
    if slot and isinstance(slot.instructions, dict):
        instruction_text = slot.instructions.get("text")
        scene_type = scene_type or slot.instructions.get("scene_type")
        chapter = chapter or slot.instructions.get("chapter")
        if not required_objs:
            required_objs = slot.instructions.get("required_objects") or []
    scene_score = scene_relevance_score(
        image,
        scene_type=scene_type,
        chapter=chapter,
        required_objects=required_objs,
        instruction_text=instruction_text,
    )
    score += scene_score * 0.12

    if image.faces:
        eye_scores = [f.eye_open_score for f in image.faces if f.eye_open_score is not None]
        if eye_scores and min(eye_scores) < 0.25:
            score *= 0.65
        elif eye_scores:
            score += min(0.05, float(np.mean(eye_scores)) * 0.05)

    return min(1.0, score)


def _window_for(image, slot_aspect: float):
    """Head-and-shoulders-safe crop for this photograph in this window, or None."""
    meta = image.technical_metadata or {}
    return smart_crop_service.calculate_crop(
        {"width": image.width or meta.get("width", 1), "height": image.height or meta.get("height", 1)},
        [f.bounding_box for f in (image.faces or []) if getattr(f, "bounding_box", None)],
        slot_aspect,
    )


class SlotMatchingService:
    @staticmethod
    async def match_slots(album_id: int, repo: SlotMatchingRepository):
        ctx = await repo.load_context(album_id)
        identities = ctx.identities
        slots = ctx.slots
        available_images = ctx.images
        rules_by_slot = ctx.rules_by_slot

        identity_embeddings = {}
        for ident in identities:
            try:
                average = ident.face_embeddings_avg
            except Exception:
                average = None
            if average is not None:
                identity_embeddings[ident.id] = np.array(average)

        # Sync role keys → identity IDs onto rules before scoring (persist for briefing UI)
        for slot in slots:
            rule = rules_by_slot.get(slot.id)
            if not rule:
                continue
            include, exclude = _resolve_rule_identities(rule, identities)
            if include:
                rule.must_include = include
            if exclude:
                rule.must_not_include = exclude
            # Backfill scene/chapter from instructions if missing on rule
            if isinstance(slot.instructions, dict):
                if not rule.scene_type:
                    rule.scene_type = slot.instructions.get("scene_type")
                shot = slot.instructions.get("shot_type")
                if shot in set(shot_types()):
                    rule.scene_type = shot
                if not getattr(rule, "must_include_roles", None):
                    rule.must_include_roles = slot.instructions.get("must_include_roles")
                if not rule.chapter:
                    rule.chapter = slot.instructions.get("chapter")
                if not rule.must_include_roles:
                    rule.must_include_roles = slot.instructions.get("must_include_roles")
                if not rule.must_exclude_roles:
                    rule.must_exclude_roles = slot.instructions.get("must_exclude_roles")

        max_uses = getattr(settings, "MAX_SLOT_USES_PER_IMAGE", 1) or 1
        penalty = getattr(settings, "DUPLICATE_USE_PENALTY", 0.5) or 0.5
        used_image_counts: dict[int, int] = {}
        filled = 0

        # Priority: rules with higher priority / more constraints first
        def _slot_priority(s: Slot) -> tuple:
            r = rules_by_slot.get(s.id)
            pri = -(getattr(r, "priority", 0) or 0) if r else 0
            roles = len(getattr(r, "must_include_roles", None) or []) if r else 0
            return (pri, -roles, s.z_index or 0)

        ordered_slots = sorted(slots, key=_slot_priority)

        for slot in ordered_slots:
            rule = rules_by_slot.get(slot.id)
            best_image = None
            best_score = -1.0
            slot_aspect = _slot_aspect(slot)
            uncut_fallback = (None, -1.0)

            ranker = get_ranker()
            rule_or_default = rule or _DefaultRule()
            for img in available_images:
                prior_uses = used_image_counts.get(img.id, 0)
                if prior_uses >= max_uses:
                    continue
                if has_defect(img):
                    continue
                if rule and not _image_satisfies_rule(img, rule, identity_embeddings, identities):
                    continue
                hybrid = _score_image(img, rule_or_default, identity_embeddings, identities, slot)
                if prior_uses > 0:
                    hybrid *= penalty ** prior_uses
                meta = img.technical_metadata or {}
                w = img.width or meta.get("width", 1)
                h = img.height or meta.get("height", 1)
                feats = extract_features(img, rule_or_default, identity_embeddings, w, h)
                rank_score = ranker.predict(feats)
                if rank_score is not None:
                    sc = 0.55 * rank_score + 0.45 * hybrid
                else:
                    sc = hybrid
                if prior_uses > 0:
                    sc *= penalty ** prior_uses
                if sc > best_score:
                    if _window_for(img, slot_aspect) is None:
                        # This photograph cannot fill this window without cutting a person.
                        if sc > uncut_fallback[1]:
                            uncut_fallback = (img, sc)
                        continue
                    best_score = sc
                    best_image = img

            # Soft retry: if nothing matched with hard object/pose constraints, relax objects
            if best_image is None and rule and (rule.required_objects or rule.pose_type):
                for img in available_images:
                    prior_uses = used_image_counts.get(img.id, 0)
                    if prior_uses >= max_uses or has_defect(img):
                        continue
                    # Temporarily ignore pose/objects by checking faces/roles only
                    saved_pose, saved_objs = rule.pose_type, rule.required_objects
                    rule.pose_type = None
                    rule.required_objects = None
                    ok = _image_satisfies_rule(img, rule, identity_embeddings, identities)
                    rule.pose_type, rule.required_objects = saved_pose, saved_objs
                    if not ok:
                        continue
                    sc = _score_image(img, rule, identity_embeddings, identities, slot) * 0.85
                    if prior_uses > 0:
                        sc *= penalty ** prior_uses
                    if sc > best_score and _window_for(img, slot_aspect) is not None:
                        best_score = sc
                        best_image = img

            if best_image is None and rule and (
                list(getattr(rule, "must_include_roles", None) or [])
                or getattr(rule, "scene_type", None) in set(shot_types())
            ):
                slot.status = "FLAGGED"
            if best_image:
                slot.image_id = best_image.id
                slot.score = best_score
                slot.status = "AUTO_FILLED"
                used_image_counts[best_image.id] = used_image_counts.get(best_image.id, 0) + 1
                filled += 1
                slot.crop_data = {
                    "crop_region": _window_for(best_image, slot_aspect),
                    "scale": 1.0,
                    "offset_x": 0.0,
                    "offset_y": 0.0,
                    "rotation": 0.0,
                }
            elif uncut_fallback[0] is not None:
                # Only photographs that would be cut fit this rule: show one whole on calm
                # paper (contain) and send the window to manual review instead of slicing anyone.
                img = uncut_fallback[0]
                slot.image_id = img.id
                slot.score = uncut_fallback[1]
                slot.status = "FLAGGED"
                used_image_counts[img.id] = used_image_counts.get(img.id, 0) + 1
                slot.crop_data = {
                    "crop_region": [0.0, 0.0, 1.0, 1.0],
                    "fit": "contain",
                    "review_reason": "no window of this shape keeps every head and shoulder whole",
                    "scale": 1.0,
                    "offset_x": 0.0,
                    "offset_y": 0.0,
                    "rotation": 0.0,
                }

        await repo.commit()
        return f"Matched {filled}/{len(slots)} slots to images"


slot_matching_service = SlotMatchingService()
