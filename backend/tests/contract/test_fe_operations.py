"""Extract the GraphQL documents used by Flutter without executing Dart code.

Support adjacent strings, shared selections and the paired branches in Identity.
An unresolved template must fail the contract check with its source location.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from graphql import GraphQLSyntaxError, OperationDefinitionNode, parse, validate

from tomateto.presentation.graphql.schema import schema
from tomateto.services.discovery.federation import schema as discovery_schema
from tomateto.services.notification.app import schema as notification_schema

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_LIB_DIR = REPO_ROOT / "app" / "lib"


@dataclass(frozen=True)
class DartGraphQLOperation:
    """A GraphQL operation extracted from a Dart source file."""

    file: Path
    name: str
    source: str


_STRING = re.compile(
    r"//[^\n]*|/\*.*?\*/|"
    r"""(?P<raw>r)?(?P<quote>'''|\"\"\"|'|")"""
    r"""(?P<value>(?:\\.|\$\{[^{}]*\}|(?!(?P=quote)|\\|\$\{).)*)(?P=quote)""",
    re.DOTALL,
)
_OPERATION = re.compile(r"^(?:query|mutation|subscription)(?=\s|\(|\{)")
_CONST = re.compile(r"\bconst\s+(?:String\s+)?(\w+)\s*=\s*$")
_CHOICE = re.compile(
    r"\bfinal\s+(?:String\s+)?(\w+)\s*=\s*([^;?]+?)\s*\?\s*'([^']*)'\s*:\s*'([^']*)'\s*;"
)
# RecoveryController forwards three strings and a variables map to _send.
_SEND = re.compile(
    r"\b_send\(\s*('[^']+'|\w+)\s*,\s*('[^']+'|\w+)\s*,\s*" r"\{[^{}]*\}\s*,\s*'([^']+)'\s*,"
)
_PLACEHOLDER = re.compile(r"(?<!\\)\$(?:\{([^{}]+)\}|(\w+))")


def _variants(source: str, template: str) -> Iterator[dict[str, str]]:
    """Keep operation, input type and selection on the same conditional branch."""
    choices = {
        name: (condition.strip(), yes, no) for name, condition, yes, no in _CHOICE.findall(source)
    }
    if "$selection" in template and "$operation" in template:
        calls = _SEND.findall(source)
        if not calls or len(calls) != len(re.findall(r"\b_send\((?!\s*String\b)", source)):
            raise ValueError("Unsupported recovery call")
    elif "$operation" in template and "$inputType" in template:
        calls = [("operation", "inputType", "")]
    else:
        yield {}
        return

    for operation, input_type, selection in calls:
        if operation.startswith("'") and input_type.startswith("'"):
            yield {
                "operation": operation[1:-1],
                "inputType": input_type[1:-1],
                "selection": selection,
            }
            continue
        condition, first, second = choices[operation]
        other, first_type, second_type = choices[input_type]
        if condition != other:
            raise ValueError("Operation and input type have different conditions")
        for branch, name, kind in ((True, first, first_type), (False, second, second_type)):
            yield {
                "operation": name,
                "inputType": kind,
                "selection": selection,
                condition: "true" if branch else "false",
            }


def _expand(template: str, values: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        expr = (match[1] or match[2]).strip()
        if "?" in expr:
            condition, options = expr.split("?", 1)
            yes, no = options.split(":", 1)
            expr = (yes if values[condition.strip()] == "true" else no).strip()
            if expr.startswith("'") and expr.endswith("'"):
                return expr[1:-1]
        return values[expr]

    return _PLACEHOLDER.sub(replace, template).replace(r"\$", "$")


def documents(source: str, path: str) -> Iterator[tuple[str, str]]:
    strings = [token for token in _STRING.finditer(source) if token["quote"]]
    constants: dict[str, str] = {}
    for token in strings:
        if assignment := _CONST.search(source, 0, token.start()):
            constants[assignment[1]] = token["value"]

    index = 0
    while index < len(strings):
        token = strings[index]
        index += 1
        if not _OPERATION.match(token["value"].lstrip()):
            continue
        first = index - 1
        while (
            index < len(strings)
            and not source[strings[index - 1].end() : strings[index].start()].strip()
        ):
            index += 1
        # Protect raw Dart variables such as $id from string interpolation.
        template = "".join(
            part["value"].replace("$", r"\$") if part["raw"] else part["value"]
            for part in strings[first:index]
        )
        line = source.count("\n", 0, token.start()) + 1
        column = token.start() - source.rfind("\n", 0, token.start())
        location = f"{path}:{line}:{column}"
        try:
            for variant in _variants(source, template):
                suffix = f" ({variant['operation']})" if variant else ""
                yield location + suffix, _expand(template, constants | variant).strip()
        except (KeyError, ValueError) as error:
            raise ValueError(f"{location}: unresolved GraphQL template: {error}") from error


def extract_fe_operations(app_lib_dir: Path) -> list[DartGraphQLOperation]:
    """Read all variants, including the sign-in and recovery templates."""
    operations: list[DartGraphQLOperation] = []
    for file in sorted(app_lib_dir.rglob("*.dart")):
        path = file.relative_to(app_lib_dir)
        for label, source in documents(file.read_text(encoding="utf-8"), path.as_posix()):
            try:
                document = parse(source)
            except GraphQLSyntaxError as exc:
                raise ValueError(f"{label}: {exc}") from exc
            for node in document.definitions:
                if isinstance(node, OperationDefinitionNode):
                    name = node.name.value if node.name else "<anonymous>"
                    operations.append(DartGraphQLOperation(path, name, source))
    return operations


SPRINT_A_OPS = (
    "Profile",
    "ProfilePosts",
    "FoundationSmoke",
    "SetLike",
    "SavePost",
    "RemoveSavedPost",
    "MyCollections",
    "CollectionItems",
    "SavedCollection",
    "CreateCollection",
    "RenameCollection",
    "DeleteCollection",
    *(["<anonymous>"] * 6),
)
DISCOVERY_OPS = (
    "DiscoverySearch",
    "AskAssistant",
    "RetryAssistant",
    "UseAssistantDraft",
    "Trends",
    "Nearby",
    "PickDish",
    "Conversations",
    "Conversation",
)
NOTIFICATION_OPS = ("Unread",)
TASTE_OPS = (
    "MyTaste",
    "ChangeTaste",
    "BrowseTasteHydrated",
    "DetailTaste",
    "AdjustRecipe",
    "DiscardDraft",
    "TasteEvents",
)
SOCIAL_READ_OPS = ("ReadPostLike",)
OWNER_PROFILE_OPS = ("OwnProfile", "UpdateProfile", "SetProfileVisibility")
SPRINT_B_IDENTITY_OPS = (
    "RegistrationUsername",
    "Login",
    "Register",
    "VerifyRegistration",
    "RefreshSession",
    "Logout",
    "LogoutWithRefresh",
    "RequestPasswordReset",
    "ResendResetOtp",
    "VerifyPasswordResetOtp",
    "ResetPassword",
)


def checked_operations(app_lib_dir: Path) -> list[DartGraphQLOperation]:
    """Verify the exact Flutter inventory, including Identity and Recovery."""
    assert app_lib_dir.is_dir(), f"Missing app/lib directory: {app_lib_dir}"
    operations = extract_fe_operations(app_lib_dir)
    # Compare as multisets so a duplicate cannot hide a missing operation.
    expected = (
        SPRINT_A_OPS
        + DISCOVERY_OPS
        + NOTIFICATION_OPS
        + TASTE_OPS
        + SPRINT_B_IDENTITY_OPS
        + SOCIAL_READ_OPS
        + OWNER_PROFILE_OPS
    )
    named = [op.name for op in operations if op.name != "<anonymous>"]
    assert len(named) == len(set(named)), "Duplicate named Flutter GraphQL operations"
    assert sorted(op.name for op in operations) == sorted(expected)
    return operations


def test_all_fe_operations_are_valid_against_serving_schemas() -> None:
    from tests.contract.test_supergraph_ops import _subgraph_sdls, compose_supergraph_schema

    composed = compose_supergraph_schema(_subgraph_sdls())
    operations = checked_operations(APP_LIB_DIR)
    failures: list[str] = []
    for op in operations:
        document = parse(op.source)
        # Notification and Taste are served by their federation subgraphs / supergraph.
        if op.name in NOTIFICATION_OPS:
            target = notification_schema._schema
        elif op.name == "BrowseTasteHydrated":
            target = composed
        elif op.name in TASTE_OPS:
            target = discovery_schema._schema
        else:
            target = schema._schema
        errors = validate(target, document)
        if errors:
            err_msgs = "; ".join(e.message for e in errors)
            failures.append(f"{op.file} ({op.name}): {err_msgs}")

    assert failures == [], "Invalid FE GraphQL operations:\n" + "\n".join(failures)
