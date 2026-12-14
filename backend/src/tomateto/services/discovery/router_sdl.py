"""Export Discovery's composition SDL without changing the monolith schema."""

from graphql import (
    ConstDirectiveNode,
    ListValueNode,
    NameNode,
    ObjectTypeDefinitionNode,
    SchemaDefinitionNode,
    StringValueNode,
    parse,
    print_ast,
)

from tomateto.services.discovery.app import schema


def composition_sdl() -> str:
    document = parse(schema.as_str())
    for definition in document.definitions:
        if isinstance(definition, ObjectTypeDefinitionNode) and definition.name.value == "PageInfo":
            definition.directives = (
                *definition.directives,
                ConstDirectiveNode(name=NameNode(value="shareable")),
            )
        if isinstance(definition, SchemaDefinitionNode):
            for directive in definition.directives:
                if directive.name.value == "link":
                    for argument in directive.arguments:
                        if argument.name.value == "import" and isinstance(
                            argument.value, ListValueNode
                        ):
                            argument.value.values = (
                                *argument.value.values,
                                StringValueNode(value="@shareable"),
                            )
    return print_ast(document)


if __name__ == "__main__":
    print(composition_sdl())
