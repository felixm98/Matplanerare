"""Regelbaserad planerare – används när AI inte är konfigurerad.

Väljer receptmallar (data/recipes.json) per måltid, byter ingredienser vid
allergier/kostval, skalar portioner mot kalorimålet och summerar inköpsbehovet.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ...constants import FORBIDDEN_TAGS, MEAL_SHARES
from .schema import Ingredient, MealPlanOut, Per100g, PlannedRecipe, ShoppingNeed

DATA = Path(__file__).resolve().parents[2] / "data" / "recipes.json"


@lru_cache(maxsize=1)
def _data() -> dict:
    with open(DATA, encoding="utf-8") as fh:
        return json.load(fh)


def meal_shares(meal_types: list[str]) -> dict[str, float]:
    total = sum(MEAL_SHARES[m] for m in meal_types) or 1
    return {m: MEAL_SHARES[m] / total for m in meal_types}


def _adapt(recipe: dict, allergies: list[str]) -> list[dict] | None:
    """Ingredienslista efter byten, eller None om receptet inte går att anpassa."""
    ingredients = _data()["ingredients"]
    items = [dict(i) for i in recipe["ingredients"]]
    for allergy in allergies:
        for old, new in recipe.get("substitutions", {}).get(allergy, {}).items():
            for item in items:
                if item["key"] == old:
                    item["key"] = new
    forbidden = set()
    for allergy in allergies:
        forbidden |= FORBIDDEN_TAGS.get(allergy, set())
    for item in items:
        if set(ingredients[item["key"]]["tags"]) & forbidden:
            return None
    return items


def _kcal(items: list[dict]) -> float:
    ingredients = _data()["ingredients"]
    return sum(ingredients[i["key"]]["per100g"]["kcal"] * i["grams"] / 100 for i in items)


def _protein(items: list[dict]) -> float:
    ingredients = _data()["ingredients"]
    return sum(ingredients[i["key"]]["per100g"]["protein"] * i["grams"] / 100 for i in items)


def build_rule_plan(
    *, days: int, meal_types: list[str], household_size: int, daily_kcal: float, allergies: list[str]
) -> tuple[MealPlanOut, list[str]]:
    data = _data()
    warnings: list[str] = []
    shares = meal_shares(meal_types)
    recipes: list[PlannedRecipe] = []
    totals: dict[str, float] = {}

    for meal in meal_types:
        options = []
        for r in data["recipes"]:
            if r["meal_type"] != meal:
                continue
            adapted = _adapt(r, allergies)
            if adapted:
                options.append((r, adapted))
        if not options:
            warnings.append(f"Hittade inga {meal}srecept som passar valda allergier/kostval.")
            continue
        target = daily_kcal * shares[meal]
        for day in range(1, days + 1):
            recipe, items = options[(day - 1) % len(options)]
            base_kcal = _kcal(items) or target
            factor = max(0.6, min(2.2, target / base_kcal))
            scaled = [{"key": i["key"], "grams": round(i["grams"] * factor)} for i in items]
            for i in scaled:
                totals[i["key"]] = totals.get(i["key"], 0) + i["grams"] * household_size
            recipes.append(
                PlannedRecipe(
                    day=day,
                    meal_type=meal,  # type: ignore[arg-type]
                    name=recipe["name"],
                    portions=household_size,
                    calories_per_portion=round(_kcal(scaled)),
                    protein_per_portion=round(_protein(scaled)),
                    prep_time_minutes=recipe["prep_time_minutes"],
                    ingredients=[
                        Ingredient(name=i["key"], amount=i["grams"] * household_size, unit="g") for i in scaled
                    ],
                    instructions=recipe["instructions"],
                )
            )

    shopping = [
        ShoppingNeed(
            key=key,
            display_name=key,
            search_term=data["ingredients"][key]["search"],
            category=data["ingredients"][key]["category"],
            total_grams=round(grams),
            estimated_per_100g=Per100g(**data["ingredients"][key]["per100g"]),
            pantry_staple=False,
        )
        for key, grams in totals.items()
    ]
    recipes.sort(key=lambda r: (r.day, list(MEAL_SHARES).index(r.meal_type)))
    notes = "Planen bygger på receptmallar. Lägg till en ANTHROPIC_API_KEY för AI-planerade, varierade recept."
    return MealPlanOut(recipes=recipes, shopping=shopping, notes=notes), warnings
