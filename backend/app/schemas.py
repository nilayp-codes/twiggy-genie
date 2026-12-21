"""Request/response models at the HTTP boundary."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.allergens import normalise_allergens
from app.cities import CITY_CENTRES, normalise_city

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

_DIET_ALIASES: dict[str, Diet] = {
    "vegetarian": "veg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non veg": "nonveg",
    "nonvegetarian": "nonveg",
    "non-vegetarian": "nonveg",
    "egg": "eggetarian",
    "eggitarian": "eggetarian",
}


class EvalTokenRequest(BaseModel):
    """Lenient on purpose (D-12): only a missing/unknown diet or city, or budget <= 0, is a 422."""

    model_config = ConfigDict(extra="ignore")  # unknown keys are dropped, not rejected

    diet: Diet
    city: str
    allergens: list[str] = Field(default_factory=list)
    budget: int = 500

    @field_validator("diet", mode="before")
    @classmethod
    def _diet(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        key = v.strip().lower()
        return _DIET_ALIASES.get(key, key)

    @field_validator("city", mode="before")
    @classmethod
    def _city(cls, v: Any) -> Any:
        if not isinstance(v, str):
            raise ValueError("city must be a string")
        name = normalise_city(v)
        if name is None:
            raise ValueError(f"unknown city {v!r}; use one of {sorted(CITY_CENTRES)}")
        return name

    @field_validator("allergens", mode="before")
    @classmethod
    def _allergens(cls, v: Any) -> Any:
        if v is None:
            return []
        if isinstance(v, str):  # "peanut, dairy" -> list
            v = v.split(",")
        if not isinstance(v, list):
            raise ValueError("allergens must be a list of strings")
        return normalise_allergens([str(x) for x in v])

    @field_validator("budget", mode="before")
    @classmethod
    def _budget(cls, v: Any) -> Any:
        if v is None:
            return 500
        if isinstance(v, bool):
            raise ValueError("budget must be a number")
        try:
            n = float(v)  # accepts 500, 500.0, "500"
        except (TypeError, ValueError):
            raise ValueError("budget must be a number") from None
        if n <= 0:
            raise ValueError("budget must be greater than 0")
        return int(n)


class EvalTokenResponse(BaseModel):
    token: str
