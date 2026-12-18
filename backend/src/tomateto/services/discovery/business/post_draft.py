"""The editable draft fields shared by stored replies and the GraphQL mapper."""

from collections.abc import Callable
from dataclasses import dataclass


def _text(value: object, sanitize: Callable[[str], str]) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid draft text")
    return sanitize(value.strip()).strip() or None


def _lines(value: object, sanitize: Callable[[str], str]) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("Invalid draft recipe")
    return tuple(line for item in value if (line := _text(item, sanitize)) is not None)


@dataclass(frozen=True)
class PostDraftData:
    dish_name: str
    caption: str | None
    ingredients: tuple[str, ...] | None
    instructions: tuple[str, ...] | None
    restaurant_name: str | None

    @classmethod
    def from_payload(
        cls, payload: dict[str, object] | None, sanitize: Callable[[str], str] = str
    ) -> "PostDraftData | None":
        if payload is None:
            return None
        try:
            dish_name = _text(payload.get("dishName"), sanitize)
            recipe = payload.get("recipe")
            if dish_name is None or (recipe is not None and not isinstance(recipe, dict)):
                return None
            return cls(
                dish_name=dish_name,
                caption=_text(payload.get("caption"), sanitize),
                ingredients=_lines(recipe.get("ingredients"), sanitize) if recipe else None,
                instructions=_lines(recipe.get("instructions"), sanitize) if recipe else None,
                restaurant_name=_text(payload.get("restaurantName"), sanitize),
            )
        except ValueError:
            return None

    def to_payload(self) -> dict[str, object]:
        recipe = (
            None
            if self.ingredients is None and self.instructions is None
            else {
                "ingredients": list(self.ingredients) if self.ingredients is not None else None,
                "instructions": list(self.instructions) if self.instructions is not None else None,
            }
        )
        return {
            "dishName": self.dish_name,
            "caption": self.caption,
            "recipe": recipe,
            "restaurantName": self.restaurant_name,
        }
