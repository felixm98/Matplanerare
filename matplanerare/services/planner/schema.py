"""Strukturer för måltidsplaner. Används både som AI-utdataformat
(structured outputs) och av den regelbaserade planeraren."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

MealType = Literal["frukost", "lunch", "middag", "mellanmål"]
Category = Literal["protein", "mejeri", "kolhydrater", "grönsaker", "frukt", "skafferi", "kryddor", "övrigt"]


class Ingredient(BaseModel):
    name: str
    amount: float
    unit: str


class PlannedRecipe(BaseModel):
    day: int
    meal_type: MealType
    name: str
    portions: int
    calories_per_portion: int
    protein_per_portion: int
    prep_time_minutes: int
    ingredients: list[Ingredient]
    instructions: list[str]


class Per100g(BaseModel):
    kcal: float
    protein: float
    carbs: float
    fat: float


class ShoppingNeed(BaseModel):
    key: str
    display_name: str
    search_term: str
    category: Category
    total_grams: float
    estimated_per_100g: Per100g
    pantry_staple: bool


class MealPlanOut(BaseModel):
    recipes: list[PlannedRecipe]
    shopping: list[ShoppingNeed]
    notes: str


class MatchChoice(BaseModel):
    key: str
    candidate: int  # index i kandidatlistan, -1 = ingen passar
    reason: str


class MatchOut(BaseModel):
    choices: list[MatchChoice]
