"""Contract tests for the 5-subgraph supergraph schema and FE GraphQL operations (B-Duy2)."""

from __future__ import annotations

import os
from pathlib import Path

from graphql import (
    DefinitionNode,
    DirectiveDefinitionNode,
    DocumentNode,
    EnumTypeDefinitionNode,
    FieldDefinitionNode,
    GraphQLSchema,
    InputObjectTypeDefinitionNode,
    InterfaceTypeDefinitionNode,
    ObjectTypeDefinitionNode,
    ObjectTypeExtensionNode,
    ScalarTypeDefinitionNode,
    SchemaDefinitionNode,
    UnionTypeDefinitionNode,
    build_ast_schema,
    parse,
    validate,
)

from tests.contract.test_fe_operations import checked_operations
from tomateto.services.content.federation import export_sdl as export_content_sdl
from tomateto.services.discovery.federation import export_sdl as export_discovery_sdl
from tomateto.services.identity.federation import export_sdl as export_identity_sdl
from tomateto.services.notification.app import export_sdl as export_notification_sdl
from tomateto.services.social.federation import export_sdl as export_social_sdl

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
# During integration, point this to the app/lib of the branch awaiting merge.
APP_LIB_DIR = Path(os.environ.get("FLUTTER_APP_LIB", REPO_ROOT / "app" / "lib"))
SUBGRAPHS_DIR = REPO_ROOT / "infra" / "router" / "subgraphs"

_FEDERATION_INTERNAL_TYPES = frozenset({"_Service", "_Entity", "_Any", "_FieldSet"})
_FEDERATION_INTERNAL_DIRECTIVES = frozenset(
    {
        "key",
        "external",
        "requires",
        "provides",
        "shareable",
        "inaccessible",
        "override",
        "tag",
        "composeDirective",
        "extends",
    }
)
_FEDERATION_INTERNAL_FIELDS = frozenset({"_entities", "_service"})


def _subgraph_sdls() -> dict[str, str]:
    return {
        "identity": export_identity_sdl(),
        "content": export_content_sdl(),
        "social": export_social_sdl(),
        "notification": export_notification_sdl(),
        "discovery": export_discovery_sdl(),
    }


def compose_supergraph_schema(subgraphs: dict[str, str]) -> GraphQLSchema:
    """Compose Federation subgraph SDLs into a single executable-validation ``GraphQLSchema``."""
    directives: dict[str, DirectiveDefinitionNode] = {}
    scalars: dict[str, ScalarTypeDefinitionNode] = {}
    enums: dict[str, EnumTypeDefinitionNode] = {}
    inputs: dict[str, InputObjectTypeDefinitionNode] = {}
    unions: dict[str, UnionTypeDefinitionNode] = {}
    interfaces: dict[str, InterfaceTypeDefinitionNode] = {}
    objects: dict[str, tuple[ObjectTypeDefinitionNode, dict[str, FieldDefinitionNode]]] = {}

    for sdl in subgraphs.values():
        doc = parse(sdl)
        for defn in doc.definitions:
            if isinstance(defn, SchemaDefinitionNode):
                continue
            if isinstance(defn, DirectiveDefinitionNode):
                if defn.name.value not in _FEDERATION_INTERNAL_DIRECTIVES:
                    directives[defn.name.value] = defn
            elif isinstance(defn, ScalarTypeDefinitionNode):
                if defn.name.value not in _FEDERATION_INTERNAL_TYPES:
                    scalars[defn.name.value] = defn
            elif isinstance(defn, EnumTypeDefinitionNode):
                enums[defn.name.value] = defn
            elif isinstance(defn, InputObjectTypeDefinitionNode):
                inputs[defn.name.value] = defn
            elif isinstance(defn, UnionTypeDefinitionNode):
                if defn.name.value not in _FEDERATION_INTERNAL_TYPES:
                    unions[defn.name.value] = defn
            elif isinstance(defn, InterfaceTypeDefinitionNode):
                interfaces[defn.name.value] = defn
            elif isinstance(defn, ObjectTypeDefinitionNode | ObjectTypeExtensionNode):
                type_name = defn.name.value
                if type_name in _FEDERATION_INTERNAL_TYPES:
                    continue
                if type_name not in objects:
                    objects[type_name] = (
                        ObjectTypeDefinitionNode(
                            name=defn.name,
                            interfaces=defn.interfaces,
                            directives=(),
                            fields=(),
                        ),
                        {},
                    )
                _, field_map = objects[type_name]
                for field in defn.fields or ():
                    if field.name.value in _FEDERATION_INTERNAL_FIELDS:
                        continue
                    if any(d.name.value == "inaccessible" for d in field.directives or ()):
                        continue
                    is_external = any(d.name.value == "external" for d in (field.directives or ()))
                    if field.name.value not in field_map or not is_external:
                        field_map[field.name.value] = field

    merged_objects: list[DefinitionNode] = [
        ObjectTypeDefinitionNode(
            name=base.name,
            interfaces=base.interfaces,
            directives=(),
            fields=tuple(field_map.values()),
        )
        for base, field_map in objects.values()
    ]
    merged_doc = DocumentNode(
        definitions=(
            *directives.values(),
            *scalars.values(),
            *enums.values(),
            *inputs.values(),
            *unions.values(),
            *interfaces.values(),
            *merged_objects,
        )
    )
    return build_ast_schema(merged_doc)


def test_five_subgraph_sdls_parse_and_match_committed_files() -> None:
    """All 5 subgraph SDLs must parse cleanly and match ``infra/router/subgraphs/*.graphql``."""
    sdls = _subgraph_sdls()
    assert set(sdls.keys()) == {"identity", "content", "social", "notification", "discovery"}
    for name, sdl in sdls.items():
        parse(sdl)
        committed = SUBGRAPHS_DIR / f"{name}.graphql"
        assert committed.is_file(), f"Missing committed subgraph SDL: {committed}"
        assert sdl == committed.read_text(encoding="utf-8")


def test_identity_lookup_fields_stay_off_public_user() -> None:
    schema = compose_supergraph_schema(_subgraph_sdls())
    assert validate(schema, parse("{post(id:1){author{username bio visibleFields}}}"))
    assert not validate(schema, parse("{profile(userId:1){username bio visibleFields}}"))


def test_all_fe_operations_validate_against_composed_supergraph() -> None:
    """All FE operations (including ``isLikedByViewer``/``isSavedByViewer``) must validate."""
    supergraph = compose_supergraph_schema(_subgraph_sdls())
    operations = checked_operations(APP_LIB_DIR)
    assert any(op.name == "DiscoverySearch" for op in operations)

    all_sources = "\n".join(op.source for op in operations)
    assert "isLikedByViewer" in all_sources
    assert "isSavedByViewer" in all_sources

    failures: list[str] = []
    for op in operations:
        errors = validate(supergraph, parse(op.source))
        if errors:
            err_msgs = "; ".join(err.message for err in errors)
            failures.append(f"{op.file} ({op.name}): {err_msgs}")

    assert failures == [], "FE ops failed against supergraph:\n" + "\n".join(failures)


def test_renaming_is_liked_by_viewer_breaks_fe_operation_validation() -> None:
    """Negative contract test: renaming ``isLikedByViewer`` must fail FE operation validation."""
    sdls = _subgraph_sdls()
    assert "isLikedByViewer" in sdls["social"]
    sdls["social"] = sdls["social"].replace("isLikedByViewer", "isLikedByViewerRenamed")

    broken_supergraph = compose_supergraph_schema(sdls)
    operations = checked_operations(APP_LIB_DIR)

    all_errors: list[str] = []
    for op in operations:
        errors = validate(broken_supergraph, parse(op.source))
        all_errors.extend(err.message for err in errors)

    assert any(
        "isLikedByViewer" in msg for msg in all_errors
    ), "Expected validation error mentioning 'isLikedByViewer' after renaming field in social SDL"


def test_discovery_search_detects_a_renamed_field() -> None:
    sdls = _subgraph_sdls()
    sdls["discovery"] = sdls["discovery"].replace("search(query:", "renamedSearch(query:")
    schema = compose_supergraph_schema(sdls)
    search = next(op for op in checked_operations(APP_LIB_DIR) if op.name == "DiscoverySearch")
    assert any(
        "Cannot query field 'search'" in e.message for e in validate(schema, parse(search.source))
    )


def test_discovery_s10_operations_are_in_the_supergraph() -> None:
    schema = compose_supergraph_schema(_subgraph_sdls())
    document = parse("""
        query PlacesAndDishes {
          nearbyPlaces { usedDefaultLocation places { name distanceMeters } }
          randomDish { state reason dish { id name } }
        }
        mutation Draft($id: ID!) { useAssistantDraft(messageId: $id) { dishName caption } }
    """)
    assert validate(schema, document) == []
