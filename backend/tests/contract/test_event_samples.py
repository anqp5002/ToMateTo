"""Validate every published event version and keep the original v1 contract coverage."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from jsonschema import Draft202012Validator, FormatChecker

from tomateto.service_kit.events import Event

REPO_ROOT = Path(__file__).resolve().parents[3]
EVENTS_DIR = REPO_ROOT / "contracts" / "events"
SCHEMAS_DIR = EVENTS_DIR / "schema"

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


SAMPLES = sorted(EVENTS_DIR.glob("*.json"))


def test_all_expected_event_samples_and_schemas_exist() -> None:
    samples = {p.stem for p in SAMPLES}
    schemas = {p.name.removesuffix(".schema.json") for p in SCHEMAS_DIR.glob("*.json")}
    assert {f"{name}.v1" for name in EXPECTED_EVENT_TYPES} <= samples
    assert samples == schemas


@pytest.mark.parametrize("path", SAMPLES, ids=lambda path: path.stem)
def test_event_sample_matches_type_schema(path: Path) -> None:
    sample = _load_json(path)
    assert path.stem == f"{sample['type']}.v{sample['version']}"
    schema = _load_json(SCHEMAS_DIR / f"{path.stem}.schema.json")
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    validator.validate(sample)

    # Validate what the relay actually sends, including the version and payload.
    wire = Event.from_dict(sample).to_dict()
    validator.validate(wire)
    assert wire["version"] == sample["version"]
    assert wire["data"] == sample["data"]

    with pytest.raises(jsonschema.ValidationError):
        validator.validate({**sample, "version": sample["version"] + 1})


def test_invalid_event_sample_is_rejected_by_schema() -> None:
    type_schema = _load_json(SCHEMAS_DIR / "PostLiked.v1.schema.json")
    bad_sample = _load_json(EVENTS_DIR / "PostLiked.v1.json")
    bad_sample["data"].pop("authorId")

    with pytest.raises(jsonschema.ValidationError):
        Draft202012Validator(type_schema, format_checker=FormatChecker()).validate(bad_sample)


def test_user_profile_updated_rejects_non_uuid_media_id() -> None:
    type_schema = _load_json(SCHEMAS_DIR / "UserProfileUpdated.v1.schema.json")
    bad_sample = _load_json(EVENTS_DIR / "UserProfileUpdated.v1.json")
    bad_sample["data"]["avatarMediaId"] = "m1"

    with pytest.raises(jsonschema.ValidationError):
        Draft202012Validator(type_schema, format_checker=FormatChecker()).validate(bad_sample)
