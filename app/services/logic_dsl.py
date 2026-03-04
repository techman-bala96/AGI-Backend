"""
Slot rule Logic DSL: evaluate AND/OR/NOT/NAND/NOR + IDENTITY(id) + POSE + OBJECT expressions.
logic_json format:
  {"op": "AND"|"OR"|"NOT"|"NAND"|"NOR", "children": [node, ...]}
  {"op": "IDENTITY", "id": <IdentityRegistration.id>}
  {"op": "POSE", "type": "full_body"|"half_body"|"close_up"}
  {"op": "OBJECT", "labels": ["cake", "stage"]}  # at least one object present
"""
from typing import Any


def _identity_present(identity_id: int, present_identity_ids: set[int]) -> bool:
    return identity_id in present_identity_ids


def _evaluate_node(
    node: dict[str, Any],
    present_identity_ids: set[int],
    image_pose_type: str | None = None,
    image_object_labels: set[str] | None = None,
) -> bool:
    if not node or "op" not in node:
        return True
    op = node["op"].upper()
    if op == "IDENTITY":
        ident_id = node.get("id")
        if ident_id is None:
            return True
        return _identity_present(int(ident_id), present_identity_ids)
    if op == "POSE":
        want = (node.get("type") or "").strip().lower()
        if not want:
            return True
        if not image_pose_type:
            return False
        return image_pose_type.lower() == want
    if op == "OBJECT":
        want_labels = node.get("labels") or node.get("label")
        if not want_labels:
            return True
        if isinstance(want_labels, str):
            want_labels = [want_labels]
        want_set = {str(l).strip().lower() for l in want_labels if l}
        if not want_set or not image_object_labels:
            return not want_set
        return bool(want_set & image_object_labels)
    children = node.get("children") or []
    if op == "NOT":
        return not _evaluate_node(children[0], present_identity_ids, image_pose_type, image_object_labels) if children else True
    if op == "AND":
        return all(_evaluate_node(c, present_identity_ids, image_pose_type, image_object_labels) for c in children)
    if op == "OR":
        return any(_evaluate_node(c, present_identity_ids, image_pose_type, image_object_labels) for c in children)
    if op == "NAND":
        return not all(_evaluate_node(c, present_identity_ids, image_pose_type, image_object_labels) for c in children)
    if op == "NOR":
        return not any(_evaluate_node(c, present_identity_ids, image_pose_type, image_object_labels) for c in children)
    return True


def evaluate_logic(
    logic_json: dict[str, Any] | None,
    present_identity_ids: set[int],
    image_pose_type: str | None = None,
    image_object_labels: set[str] | None = None,
) -> bool:
    """
    Returns True if the expression is satisfied given the set of identity IDs
    that are present in the image, optional image pose type, and object labels.
    """
    if not logic_json:
        return True
    return _evaluate_node(logic_json, present_identity_ids, image_pose_type, image_object_labels)


def image_present_identity_ids(
    face_embeddings: list,
    identity_embeddings: dict[int, list],
    threshold: float = 0.5,
) -> set[int]:
    """Given list of face embedding arrays and dict identity_id -> centroid, return set of identity IDs present in image."""
    import numpy as np
    present = set()
    for ident_id, centroid in identity_embeddings.items():
        cen = np.asarray(centroid)
        for fe in face_embeddings:
            f = np.asarray(fe)
            if np.dot(f, cen) >= threshold:
                present.add(ident_id)
                break
    return present
