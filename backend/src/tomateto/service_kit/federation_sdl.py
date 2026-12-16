"""Federation metadata for value objects shared by the static subgraphs."""

import re

import strawberry
from strawberry.printer import print_schema


def subgraph_sdl(schema: strawberry.Schema) -> str:
    # Keep the public, non-federated schema free of federation-only directives.
    return (
        re.sub(
            r"^type (PageInfo|Recipe|Restaurant|SuccessPayload) \{",
            r"type \1 @federation__shareable {",
            print_schema(schema),
            flags=re.MULTILINE,
        )
        + "\n"
    )
