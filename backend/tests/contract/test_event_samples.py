"""Contract tests validating all 10 v1 event samples against their JSON Schemas."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from jsonschema import Draft202012Validator, FormatChecker

REPO_ROOT = Path(__file__).resolve().parents[3]
EVENTS_DIR = REPO_ROOT / "contracts" / "events"

EXPECTED_EVENT_TYPES = (
    "UserRegistered",
    "UserProfileUpdated",
    "UserDeactivated",
    "PostCreated",
    "PostUpdated",
    "PostDeleted",
    "PostLiked",
    "PostSaved",
    "UserFollowed",
    "UserBlocked",
)


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_all_expected_event_samples_and_schemas_exist() -> None:
    sample_names = {p.name for p in EVENTS_DIR.glob("*.v1.json")}
    schema_names = {p.name for p in EVENTS_DIR.glob("*.v1.schema.json")}
    assert (EVENTS_DIR / "envelope.schema.json").is_file()
    assert sample_names == {f"{event_type}.v1.json" for event_type in EXPECTED_EVENT_TYPES}
    assert schema_names == {f"{event_type}.v1.schema.json" for event_type in EXPECTED_EVENT_TYPES}


@pytest.mark.parametrize("event_type", EXPECTED_EVENT_TYPES)
def test_event_sample_matches_envelope_and_type_schema(event_type: str) -> None:
    envelope_schema = _load_json(EVENTS_DIR / "envelope.schema.json")
    type_schema = _load_json(EVENTS_DIR / f"{event_type}.v1.schema.json")
    sample = _load_json(EVENTS_DIR / f"{event_type}.v1.json")

    Draft202012Validator(envelope_schema, format_checker=FormatChecker()).validate(sample)
    Draft202012Validator(type_schema, format_checker=FormatChecker()).validate(sample)


def test_invalid_event_sample_is_rejected_by_schema() -> None:
    type_schema = _load_json(EVENTS_DIR / "PostLiked.v1.schema.json")
    bad_sample = _load_json(EVENTS_DIR / "PostLiked.v1.json")
    bad_sample["data"].pop("authorId")

    with pytest.raises(jsonschema.ValidationError):
        Draft202012Validator(type_schema, format_checker=FormatChecker()).validate(bad_sample)


def test_user_profile_updated_rejects_non_uuid_media_id() -> None:
    type_schema = _load_json(EVENTS_DIR / "UserProfileUpdated.v1.schema.json")
    bad_sample = _load_json(EVENTS_DIR / "UserProfileUpdated.v1.json")
    bad_sample["data"]["avatarMediaId"] = "m1"

    with pytest.raises(jsonschema.ValidationError):
        Draft202012Validator(type_schema, format_checker=FormatChecker()).validate(bad_sample)
