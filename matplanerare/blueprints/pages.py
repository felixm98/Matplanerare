"""HTML-sidor."""

from __future__ import annotations

from flask import Blueprint, render_template

from ..constants import ALLERGENS, RDI_VALUES, STORES
from ..extensions import db
from ..models import NutritionPlan, Recipe, ShoppingList
from ..security import current_sid, owned_list, user_settings
from ..services.planner.ai import ai_available
from ..services.shopping import emoji_for

bp = Blueprint("pages", __name__)


def _settings() -> dict:
    row = user_settings()
    return (
        row.to_dict() if row else {"postal_code": None, "preferred_store": None, "store_id": None, "store_name": None}
    )


def _lists():
    return (
        db.session.execute(
            db.select(ShoppingList).filter_by(session_id=current_sid()).order_by(ShoppingList.created_at.desc())
        )
        .scalars()
        .all()
    )


def _plans():
    return (
        db.session.execute(
            db.select(NutritionPlan).filter_by(session_id=current_sid()).order_by(NutritionPlan.created_at)
        )
        .scalars()
        .all()
    )


@bp.get("/")
def index():
    return render_template("index.html", stores=STORES, user_settings=_settings())


@bp.get("/meals")
def meals_overview():
    return render_template("meals_overview.html", lists=_lists(), stores=STORES)


@bp.get("/plan")
def nutrition_plan():
    return render_template("plan.html", plans=_plans(), allergens=ALLERGENS, rdi_values=RDI_VALUES, stores=STORES)


@bp.get("/search")
def search_page():
    return render_template("search.html", stores=STORES)


@bp.get("/shopping-list")
def shopping_list_page():
    return render_template(
        "shopping_list.html", lists=_lists(), plans=_plans(), stores=STORES, user_settings=_settings()
    )


@bp.get("/generate")
def generate_page():
    return render_template(
        "generate.html",
        plans=_plans(),
        stores=STORES,
        allergens=ALLERGENS,
        ai_available=ai_available(),
        user_settings=_settings(),
    )


@bp.get("/shopping-list/<int:list_id>/view")
def shopping_list_view(list_id: int):
    lst = owned_list(list_id)
    categories: dict[str, list[dict]] = {}
    for item in lst.items:
        price = lst.price_for(item.product)
        categories.setdefault(item.product.category or "övrigt", []).append(
            {
                "item": item,
                "product": item.product,
                "price": price.price if price else None,
                "store": price.store if price else None,
                "price_obj": price.to_dict() if price else None,
                "emoji": emoji_for(item.product),
            }
        )
    return render_template("shopping_view.html", shopping_list=lst, categories=categories, get_emoji=emoji_for)


@bp.get("/shopping-list/<int:list_id>/meals")
def meal_plan_view(list_id: int):
    lst = owned_list(list_id)
    plan = lst.plan
    recipes = (
        db.session.execute(db.select(Recipe).filter_by(shopping_list_id=lst.id).order_by(Recipe.day, Recipe.id))
        .scalars()
        .all()
    )
    plan_data = (
        plan.to_dict()
        if plan
        else {"calories_target": 2000, "protein_target": 60, "carbs_target": 280, "fat_target": 70}
    )
    return render_template(
        "meal_plan.html",
        shopping_list=lst,
        plan=plan,
        recipes=recipes,
        has_ai_recipes=bool(recipes),
        shopping_list_data=lst.to_dict(),
        plan_data=plan_data,
        recipes_data=[r.to_dict() for r in recipes],
        ai_available=ai_available(),
    )
