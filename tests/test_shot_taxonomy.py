"""Shot type and required people are both enforced, for every event in the file."""
from app.services.shot_taxonomy import (
    assignment_problems,
    chapter_rule,
    chapters_for,
    classify_shot,
    taxonomy,
)
def test_all_thirteen_events_have_an_ordered_story():
    events = taxonomy()["events"]
    assert len(events) == 13
    for name, body in events.items():
        orders = [row["order"] for row in body["chapters"]]
        assert orders == list(range(1, len(orders) + 1)), name
        assert body["chapters"]


def test_birthday_cake_requires_the_birthday_person_and_allows_family():
    row = chapter_rule("birthday", "cake")
    assert row["shot_type"] == "cake_cutting"
    assert row["required_roles"] == ["birthday_person"]
    assert "mother" in row["optional_roles"]
    assert "father" in row["optional_roles"]
    assert row["subject_tags"] == ["cake"]


def test_classifier_rejects_a_portrait_for_a_cake_slot():
    predicted = classify_shot(labels=["person"], face_count=1, pose="portrait")
    problems = assignment_problems(
        wanted_shot="cake_cutting",
        predicted_shot=predicted,
        required_roles=["birthday_person"],
        present_roles=["birthday_person"],
    )
    assert any("Shot type mismatch" in item for item in problems)
    cake = classify_shot(labels=["cake", "person"], face_count=2, pose=None)
    assert cake == "cake_cutting"
    assert assignment_problems(
        wanted_shot="cake_cutting",
        predicted_shot=cake,
        required_roles=["birthday_person"],
        present_roles=["mother"],
    )


def test_missing_required_person_is_named_and_a_present_person_passes():
    missing = assignment_problems(
        wanted_shot="portrait",
        predicted_shot="portrait",
        required_roles=["birthday_person"],
        present_roles=[],
    )
    assert any("Missing required person" in item for item in missing)
    assert assignment_problems(
        wanted_shot="portrait",
        predicted_shot="portrait",
        required_roles=["birthday_person"],
        present_roles=["birthday_person", "mother"],
    ) == []


def test_gate_counts_on_a_fixed_fixture():
    rows = [
        assignment_problems(
            wanted_shot="cake_cutting",
            predicted_shot="portrait",
            required_roles=["birthday_person"],
            present_roles=["birthday_person"],
        ),
        assignment_problems(
            wanted_shot="cake_cutting",
            predicted_shot="cake_cutting",
            required_roles=["birthday_person"],
            present_roles=[],
        ),
        assignment_problems(
            wanted_shot="cake_cutting",
            predicted_shot="cake_cutting",
            required_roles=["birthday_person"],
            present_roles=["birthday_person"],
        ),
    ]
    mismatches = sum(any("Shot type mismatch" in item for item in row) for row in rows)
    missing = sum(any("Missing required person" in item for item in row) for row in rows)
    clean = sum(row == [] for row in rows)
    assert mismatches == 1
    assert missing == 1
    assert clean == 1
    assert len(chapters_for("wedding")) >= 8
