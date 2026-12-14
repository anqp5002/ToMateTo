"""Extract the GraphQL documents used by Flutter without executing Dart code.

Support adjacent strings, shared selections and the paired branches in Identity.
An unresolved template must fail the contract check with its source location.
"""

import re
from collections.abc import Iterator
from pathlib import Path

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
            and source[strings[index - 1].end() : strings[index].start()].isspace()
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


def flutter_operations(lib: Path) -> dict[str, str]:
    operations: dict[str, str] = {}
    for file in sorted(lib.rglob("*.dart")):
        path = file.relative_to(lib.parent.parent).as_posix()
        for label, value in documents(file.read_text(encoding="utf-8"), path):
            if label in operations:
                raise ValueError(f"{label}: duplicate operation variant")
            operations[label] = value
    return operations
