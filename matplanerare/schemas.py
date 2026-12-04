"""Validering av inkommande JSON (pydantic)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .constants import ALLERGENS, STORES

Mode = Literal["target", "min", "max", "ignore"]


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PlanIn(_In):
    name: str = Field("Min plan", min_length=1, max_length=100)
    allergies: list[str] = []
    calories: float = Field(2000, ge=800, le=6000)
    protein: float = Field(60, ge=0, le=400)
    carbs: float = Field(280, ge=0, le=900)
    fat: float = Field(70, ge=0, le=400)
    fiber: float = Field(30, ge=0, le=150)
    sugar: float = Field(50, ge=0, le=400)
    salt: float = Field(6, ge=0, le=30)
    vitamin_c: float = Field(80, ge=0, le=5000)
    vitamin_d: float = Field(15, ge=0, le=500)
    vitamin_a: float = Field(800, ge=0, le=10000)
    calcium: float = Field(900, ge=0, le=5000)
    iron: float = Field(12, ge=0, le=200)
    potassium: float = Field(3500, ge=0, le=10000)
    calories_mode: Mode = "target"
    protein_mode: Mode = "min"
    carbs_mode: Mode = "target"
    fat_mode: Mode = "max"
    fiber_mode: Mode = "min"
    sugar_mode: Mode = "max"
    salt_mode: Mode = "max"
    vitamin_c_mode: Mode = "min"
    vitamin_d_mode: Mode = "min"
    vitamin_a_mode: Mode = "min"
    calcium_mode: Mode = "min"
    iron_mode: Mode = "min"
    potassium_mode: Mode = "ignore"

    @field_validator("allergies", mode="before")
    @classmethod
    def _allergies(cls, v):
        if isinstance(v, str):
            v = [a.strip() for a in v.split(",")]
        return [a for a in (v or []) if a in ALLERGENS]


class SettingsIn(_In):
    postal_code: str | None = Field(None, max_length=10)
    preferred_store: str | None = None
    store_id: str | None = Field(None, max_length=20)
    store_name: str | None = Field(None, max_length=120)

    @field_validator("postal_code")
    @classmethod
    def _postal(cls, v):
        if v in (None, ""):
            return None
        digits = "".join(ch for ch in v if ch.isdigit())
        if len(digits) != 5:
            raise ValueError("Postnumret ska ha fem siffror")
        return f"{digits[:3]} {digits[3:]}"

    @field_validator("preferred_store")
    @classmethod
    def _store(cls, v):
        if v in (None, ""):
            return None
        if v not in STORES:
            raise ValueError("Okänd butik")
        return v


class GenerateIn(_In):
    plan_id: int
    days: int = Field(7, ge=1, le=14)
    store: str | None = None
    budget: float | None = Field(None, gt=0, le=50000)
    household_size: int = Field(1, ge=1, le=12)
    prefer_cheaper: bool = False
    include_breakfast: bool = True
    include_lunch: bool = True
    include_dinner: bool = True
    include_snacks: bool = False
    use_ai_recipes: bool = False
    wishes: str | None = Field(None, max_length=500)

    @field_validator("budget", mode="before")
    @classmethod
    def _empty_budget(cls, v):
        return None if v in ("", 0, "0") else v

    @field_validator("store")
    @classmethod
    def _store(cls, v):
        return v if v in STORES else None

    def meal_types(self) -> list[str]:
        meals = []
        if self.include_breakfast:
            meals.append("frukost")
        if self.include_lunch:
            meals.append("lunch")
        if self.include_dinner:
            meals.append("middag")
        if self.include_snacks:
            meals.append("mellanmål")
        return meals


class ListIn(_In):
    name: str = Field("Min inköpslista", min_length=1, max_length=200)
    store: str | None = None
    days: int = Field(7, ge=1, le=31)
    plan_id: int | None = None


class ListUpdateIn(_In):
    name: str | None = Field(None, min_length=1, max_length=200)
    store: str | None = None


class ItemUpdateIn(_In):
    quantity: int | None = Field(None, ge=0, le=999)
    checked: bool | None = None


class NewProductIn(_In):
    name: str = Field(..., min_length=1, max_length=200)
    brand: str | None = Field(None, max_length=100)
    weight: str | None = Field(None, max_length=50)
    category: str | None = Field(None, max_length=100)


class AddItemIn(_In):
    product_id: int | None = None
    product: NewProductIn | None = None
    quantity: int = Field(1, ge=1, le=999)
