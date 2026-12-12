"""Check the Sprint A contract against the core, subgraph and Flutter source."""

import json
import re
from pathlib import Path
from typing import Any, cast

import pytest
from graphql import (
    GraphQLEnumType,
    GraphQLInputObjectType,
    GraphQLObjectType,
    GraphQLSchema,
    build_schema,
    get_named_type,
    parse,
    validate,
)
from graphql.utilities import find_breaking_changes
from jsonschema import Draft202012Validator, FormatChecker

from tomateto.presentation.graphql.schema import schema as core_schema
from tomateto.service_kit.events import InMemoryBus
from tomateto.services.discovery.app import schema as discovery_schema
from tomateto.services.discovery.router_sdl import composition_sdl

FIXTURES = Path(__file__).parent
REPO = FIXTURES.parents[2]
EVENTS = REPO / "contracts" / "events"
EVENT_TYPES = (
    "PostCreated",
    "PostUpdated",
    "PostDeleted",
    "PostLiked",
    "UserRegistered",
    "UserProfileUpdated",
    "UserDeactivated",
    "UserBlocked",
    "UserFollowed",
)
_DART_STRING = re.compile(
    r"(?P<raw>r)?(?P<quote>'''|\"\"\"|'|\")(?P<value>.*?)(?P=quote)", re.DOTALL
)
_OPERATION = re.compile(r"^(?:query|mutation|subscription)(?=\s|\(|\{)")


@pytest.mark.parametrize("event_type", EVENT_TYPES)
def test_event_samples_match_contract(event_type: str) -> None:
    definition = json.loads(
        (EVENTS / "schema" / f"{event_type}.v1.schema.json").read_text(encoding="utf-8")
    )
    Draft202012Validator.check_schema(definition)
    validator = Draft202012Validator(definition, format_checker=FormatChecker())
    sample = json.loads((EVENTS / f"{event_type}.v1.json").read_text(encoding="utf-8"))
    validator.validate(sample)
    validator.validate(InMemoryBus.load_sample(event_type).to_payload())


def _flutter_operations() -> dict[str, str]:
    operations: dict[str, str] = {}
    for file in sorted((REPO / "app/lib").rglob("*.dart")):
        source = file.read_text(encoding="utf-8")
        constants = dict(re.findall(r"const\s+String\s+(\w+)\s*=\s*'''([^']*)'''", source))
        strings = list(_DART_STRING.finditer(source))
        index = 0
        while index < len(strings):
            token = strings[index]
            value = token["value"].strip()
            index += 1
            if not _OPERATION.match(value):
                continue
            end = token.end()
            while index < len(strings) and source[end : strings[index].start()].isspace():
                value += strings[index]["value"]
                end = strings[index].end()
                index += 1
            if token["raw"] is None:
                value = re.sub(
                    r"(?<!\\)\$(\w+)", lambda match, values=constants: values[match[1]], value
                )
                value = value.replace(r"\$", "$")
            line = source.count("\n", 0, token.start()) + 1
            operations[f"{file.relative_to(REPO).as_posix()}:{line}"] = value
    return operations


def test_flutter_operations_validate_against_core() -> None:
    operations = _flutter_operations()
    assert operations, "No Flutter operations found in app/lib"
    schema = build_schema(core_schema.as_str())
    errors = {
        label: [error.message for error in validation]
        for label, operation in operations.items()
        if (validation := validate(schema, parse(operation)))
    }
    assert not errors
    print(f"Flutter: {len(operations)}/{len(operations)} operations valid against core SDL.")


def test_core_has_no_breaking_changes() -> None:
    baseline = build_schema((FIXTURES / "root-s9.graphql").read_text(encoding="utf-8"))
    assert find_breaking_changes(baseline, build_schema(core_schema.as_str())) == []


def _reachable_fields(
    baseline: GraphQLSchema, subgraph: GraphQLSchema, field_names: dict[str, set[str]]
) -> None:
    pending: list[Any] = []
    for name, expected_names in field_names.items():
        original = cast(GraphQLObjectType, baseline.get_type(name))
        actual = cast(GraphQLObjectType, subgraph.get_type(name))
        assert {field for field in actual.fields if not field.startswith("_")} == expected_names
        for field_name in expected_names:
            expected = original.fields[field_name]
            produced = actual.fields[field_name]
            assert str(expected.type) == str(produced.type)
            assert _arguments(expected.args) == _arguments(produced.args)
            pending.extend([produced.type, *(argument.type for argument in produced.args.values())])
    checked: set[str] = set()
    while pending:
        current = get_named_type(pending.pop())
        if current.name in checked:
            continue
        checked.add(current.name)
        reference = baseline.get_type(current.name)
        assert reference is not None
        if current.name == "Post":
            assert isinstance(current, GraphQLObjectType)
            assert list(current.fields) == ["id"]
        elif isinstance(current, GraphQLObjectType | GraphQLInputObjectType):
            assert isinstance(reference, GraphQLObjectType | GraphQLInputObjectType)
            assert _arguments(current.fields) == _arguments(reference.fields)
            pending.extend(field.type for field in current.fields.values())
        elif isinstance(current, GraphQLEnumType):
            assert isinstance(reference, GraphQLEnumType)
            assert set(current.values) == set(reference.values)


def _arguments(fields: dict[str, Any]) -> dict[str, tuple[str, Any]]:
    return {
        name: (str(field.type), getattr(field, "default_value", None))
        for name, field in fields.items()
    }


def test_discovery_subgraph_keeps_its_s9_fields_and_references_content_post() -> None:
    baseline = build_schema((FIXTURES / "root-s9.graphql").read_text(encoding="utf-8"))
    subgraph = build_schema(discovery_schema.as_str(), assume_valid_sdl=True)
    _reachable_fields(
        baseline,
        subgraph,
        {
            "Query": {"assistantHistory", "assistantSessions", "search", "trending"},
            "Mutation": {"askAssistant", "retryAssistant"},
        },
    )
    sdl = discovery_schema.as_str()
    for name in ("Post", "PublicUser"):
        entity = subgraph.get_type(name)
        assert isinstance(entity, GraphQLObjectType)
        assert list(entity.fields) == ["id"]
        assert f'type {name} @key(fields: "id", resolvable: false)' in sdl


def test_only_router_exports_shareable_page_info() -> None:
    compose = composition_sdl()
    assert '"@shareable"' in compose
    assert "type PageInfo @shareable" in compose
    assert "input PageInput {" in compose
    assert "@shareable" not in core_schema.as_str()
    assert "@shareable" not in discovery_schema.as_str()
    assert "isLikedByViewer: Boolean" in core_schema.as_str()
    assert "isSavedByViewer: Boolean" in core_schema.as_str()
