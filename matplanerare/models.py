"""Databasmodeller.

All användardata (planer, listor, recept, jobb) är kopplad till ett anonymt
session_id som lagras i en signerad sessionscookie. Produkter och priser delas
mellan användare och identifieras av (source, external_id).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import UniqueConstraint

from .constants import NUTRIENT_KEYS
from .extensions import db
from .services.units import parse_pack_grams


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class UserSession(db.Model):
    __tablename__ = "user_sessions"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(36), unique=True, nullable=False, index=True)
    postal_code = db.Column(db.String(10))
    preferred_store = db.Column(db.String(50))  # kedja, t.ex. "Hemköp"
    store_id = db.Column(db.String(20))  # specifik butik hos kedjan
    store_name = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=utcnow)
    last_active = db.Column(db.DateTime, default=utcnow)

    def to_dict(self) -> dict:
        from .constants import LIVE_PRICE_CHAINS

        return {
            "postal_code": self.postal_code,
            "preferred_store": self.preferred_store,
            "store_id": self.store_id,
            "store_name": self.store_name,
            "live_price_chains": LIVE_PRICE_CHAINS,
        }


class Product(db.Model):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_product_source_ext"),)

    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(20), nullable=False, default="manual")  # willys|hemkop|catalog|manual
    external_id = db.Column(db.String(80), nullable=False, default=lambda: uuid.uuid4().hex)
    name = db.Column(db.String(200), nullable=False)
    brand = db.Column(db.String(100))
    weight = db.Column(db.String(50))
    category = db.Column(db.String(100))
    image_url = db.Column(db.String(500))
    source_url = db.Column(db.String(500))
    ean = db.Column(db.String(20))
    ingredients = db.Column(db.Text)
    # Allergen-/kosttaggar: gluten, lactose, nuts, eggs, fish, soy, meat, animal.
    # None = okänt (detaljer inte hämtade), [] = inga kända.
    allergen_tags = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    prices = db.relationship("Price", backref="product", lazy="selectin", cascade="all, delete-orphan")
    nutrition = db.relationship(
        "Nutrition", backref="product", uselist=False, lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def pack_grams(self) -> float | None:
        return parse_pack_grams(self.weight, self.name)

    def get_allergen_list(self) -> list[str]:
        return list(self.allergen_tags or [])

    def best_price(self, chain: str | None = None, store_id: str | None = None) -> Price | None:
        """Pris i vald butik > vald kedja > lägsta kända pris."""
        if not self.prices:
            return None
        if chain:
            same_chain = [p for p in self.prices if p.store.lower() == chain.lower()]
            if store_id:
                exact = [p for p in same_chain if p.store_id == store_id]
                if exact:
                    return exact[0]
            if same_chain:
                return min(same_chain, key=lambda p: (not p.is_live, p.price))
        return min(self.prices, key=lambda p: p.price)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "brand": self.brand,
            "weight": self.weight,
            "category": self.category,
            "image_url": self.image_url,
            "source": self.source,
            "source_url": self.source_url,
            "allergen_tags": self.get_allergen_list(),
            "prices": [p.to_dict() for p in sorted(self.prices, key=lambda p: p.price)],
            "nutrition": self.nutrition.to_dict() if self.nutrition else None,
        }


class Price(db.Model):
    __tablename__ = "prices"
    __table_args__ = (UniqueConstraint("product_id", "store", "store_id", name="uq_price_store"),)

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False, index=True)
    store = db.Column(db.String(50), nullable=False)  # kedja
    store_id = db.Column(db.String(20))  # None = kedjans standardpris
    price = db.Column(db.Float, nullable=False)
    unit_price = db.Column(db.Float)
    unit_price_unit = db.Column(db.String(10))
    on_sale = db.Column(db.Boolean, default=False)
    promotion = db.Column(db.String(200))
    is_live = db.Column(db.Boolean, default=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    def to_dict(self) -> dict:
        return {
            "store": self.store,
            "store_id": self.store_id,
            "price": self.price,
            "unit_price": self.unit_price,
            "unit_price_unit": self.unit_price_unit,
            "on_sale": bool(self.on_sale),
            "promotion": self.promotion,
            "is_live": bool(self.is_live),
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Nutrition(db.Model):
    """Näringsvärden per 100 g."""

    __tablename__ = "nutrition"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False, unique=True)
    calories = db.Column(db.Float)
    protein = db.Column(db.Float)
    carbs = db.Column(db.Float)
    sugar = db.Column(db.Float)
    fat = db.Column(db.Float)
    saturated_fat = db.Column(db.Float)
    fiber = db.Column(db.Float)
    salt = db.Column(db.Float)
    vitamin_a = db.Column(db.Float)
    vitamin_c = db.Column(db.Float)
    vitamin_d = db.Column(db.Float)
    vitamin_e = db.Column(db.Float)
    vitamin_b12 = db.Column(db.Float)
    calcium = db.Column(db.Float)
    iron = db.Column(db.Float)
    magnesium = db.Column(db.Float)
    potassium = db.Column(db.Float)
    zinc = db.Column(db.Float)

    FIELDS = [
        "calories",
        "protein",
        "carbs",
        "sugar",
        "fat",
        "saturated_fat",
        "fiber",
        "salt",
        "vitamin_a",
        "vitamin_c",
        "vitamin_d",
        "vitamin_e",
        "vitamin_b12",
        "calcium",
        "iron",
        "magnesium",
        "potassium",
        "zinc",
    ]

    def update_from(self, data: dict) -> None:
        for key in self.FIELDS:
            if data.get(key) is not None:
                setattr(self, key, float(data[key]))

    def to_dict(self) -> dict:
        return {
            "calories": self.calories,
            "protein": self.protein,
            "carbs": self.carbs,
            "sugar": self.sugar,
            "fat": self.fat,
            "saturated_fat": self.saturated_fat,
            "fiber": self.fiber,
            "salt": self.salt,
            "vitamins": {
                "a": self.vitamin_a,
                "c": self.vitamin_c,
                "d": self.vitamin_d,
                "e": self.vitamin_e,
                "b12": self.vitamin_b12,
            },
            "minerals": {
                "calcium": self.calcium,
                "iron": self.iron,
                "magnesium": self.magnesium,
                "potassium": self.potassium,
                "zinc": self.zinc,
            },
        }


PLAN_TARGETS = {
    # nyckel: (standardvärde, standardläge)
    "calories": (2000, "target"),
    "protein": (60, "min"),
    "carbs": (280, "target"),
    "fat": (70, "max"),
    "fiber": (30, "min"),
    "sugar": (50, "max"),
    "salt": (6, "max"),
    "vitamin_c": (80, "min"),
    "vitamin_d": (15, "min"),
    "vitamin_a": (800, "min"),
    "calcium": (900, "min"),
    "iron": (12, "min"),
    "potassium": (3500, "ignore"),
}


class NutritionPlan(db.Model):
    """Dagliga näringsmål per person. Läge: target|min|max|ignore."""

    __tablename__ = "nutrition_plans"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(36), index=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    allergies = db.Column(db.JSON, default=list)
    created_at = db.Column(db.DateTime, default=utcnow)

    calories_target = db.Column(db.Float, default=2000)
    protein_target = db.Column(db.Float, default=60)
    carbs_target = db.Column(db.Float, default=280)
    fat_target = db.Column(db.Float, default=70)
    fiber_target = db.Column(db.Float, default=30)
    sugar_target = db.Column(db.Float, default=50)
    salt_target = db.Column(db.Float, default=6)
    vitamin_c_target = db.Column(db.Float, default=80)
    vitamin_d_target = db.Column(db.Float, default=15)
    vitamin_a_target = db.Column(db.Float, default=800)
    calcium_target = db.Column(db.Float, default=900)
    iron_target = db.Column(db.Float, default=12)
    potassium_target = db.Column(db.Float, default=3500)

    calories_mode = db.Column(db.String(10), default="target")
    protein_mode = db.Column(db.String(10), default="min")
    carbs_mode = db.Column(db.String(10), default="target")
    fat_mode = db.Column(db.String(10), default="max")
    fiber_mode = db.Column(db.String(10), default="min")
    sugar_mode = db.Column(db.String(10), default="max")
    salt_mode = db.Column(db.String(10), default="max")
    vitamin_c_mode = db.Column(db.String(10), default="min")
    vitamin_d_mode = db.Column(db.String(10), default="min")
    vitamin_a_mode = db.Column(db.String(10), default="min")
    calcium_mode = db.Column(db.String(10), default="min")
    iron_mode = db.Column(db.String(10), default="min")
    potassium_mode = db.Column(db.String(10), default="ignore")

    def get_allergies_list(self) -> list[str]:
        return list(self.allergies or [])

    def target(self, key: str) -> tuple[float, str]:
        return getattr(self, f"{key}_target"), getattr(self, f"{key}_mode")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "allergies": self.get_allergies_list(),
            "daily_targets": {
                key: {"value": getattr(self, f"{key}_target"), "mode": getattr(self, f"{key}_mode")}
                for key in PLAN_TARGETS
            },
            # bakåtkompatibla nycklar som mallarna använder
            "calories": self.calories_target,
            "protein": self.protein_target,
            "carbs": self.carbs_target,
            "fat": self.fat_target,
            "fiber": self.fiber_target,
            "calories_target": self.calories_target,
            "protein_target": self.protein_target,
            "carbs_target": self.carbs_target,
            "fat_target": self.fat_target,
        }


class ShoppingList(db.Model):
    __tablename__ = "shopping_lists"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(36), index=True, nullable=False)
    name = db.Column(db.String(200))
    store = db.Column(db.String(50))
    store_id = db.Column(db.String(20))
    days = db.Column(db.Integer, default=7)
    plan_id = db.Column(db.Integer, db.ForeignKey("nutrition_plans.id", ondelete="SET NULL"))
    budget = db.Column(db.Float)
    household_size = db.Column(db.Integer, default=1)
    total_cost = db.Column(db.Float, default=0)
    ai_generated = db.Column(db.Boolean, default=False)
    # Ögonblicksbild av näringsberäkningen när listan skapades
    nutrition_report = db.Column(db.JSON)
    warnings = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=utcnow)

    plan = db.relationship("NutritionPlan", backref="shopping_lists")
    items = db.relationship(
        "ShoppingItem",
        backref="shopping_list",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="ShoppingItem.id",
    )

    def price_for(self, product: Product | None) -> Price | None:
        return product.best_price(self.store, self.store_id) if product else None

    def recalculate_total(self) -> float:
        total = 0.0
        for item in self.items:
            price = self.price_for(item.product)
            if price:
                total += price.price * (item.quantity or 0)
        self.total_cost = round(total, 2)
        return self.total_cost

    def get_cost_per_person(self) -> float:
        if not self.total_cost or not self.household_size:
            return 0
        return round(self.total_cost / self.household_size, 2)

    def calculate_nutrition_summary(self) -> dict:
        """Totalt näringsinnehåll i det som köps (hela förpackningar)."""
        summary = {k: 0.0 for k in NUTRIENT_KEYS + ["vitamin_c", "vitamin_d", "calcium", "iron"]}
        for item in self.items:
            nutr = item.product.nutrition if item.product else None
            if not nutr:
                continue
            factor = (item.estimate_grams() / 100) * (item.quantity or 0)
            for key in summary:
                value = getattr(nutr, key, None)
                if value:
                    summary[key] += value * factor
        return {k: round(v, 1) for k, v in summary.items()}

    def to_dict(self, include_items: bool = True) -> dict:
        report = self.nutrition_report or {}
        data = {
            "id": self.id,
            "name": self.name,
            "store": self.store,
            "store_id": self.store_id,
            "days": self.days,
            "plan_id": self.plan_id,
            "budget": self.budget,
            "household_size": self.household_size,
            "total_cost": self.total_cost,
            "cost_per_person": self.get_cost_per_person(),
            "ai_generated": bool(self.ai_generated),
            "warnings": self.warnings or [],
            "nutrition_coverage": report.get("coverage"),
            "nutrition_totals": report.get("totals"),
            "nutrition_targets": report.get("targets"),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "item_count": len(self.items),
        }
        if include_items:
            data["items"] = [item.to_dict() for item in self.items]
            data["nutrition_summary"] = self.calculate_nutrition_summary()
        return data


class ShoppingItem(db.Model):
    __tablename__ = "shopping_items"

    id = db.Column(db.Integer, primary_key=True)
    list_id = db.Column(db.Integer, db.ForeignKey("shopping_lists.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    quantity = db.Column(db.Integer, default=1)
    checked = db.Column(db.Boolean, default=False)
    # Vad behovet var (från receptet) – används för kvantitet och alternativ
    search_term = db.Column(db.String(120))
    needed_grams = db.Column(db.Float)
    original_product_id = db.Column(db.Integer, db.ForeignKey("products.id"))

    product = db.relationship("Product", foreign_keys=[product_id], lazy="joined")
    original_product = db.relationship("Product", foreign_keys=[original_product_id])

    def estimate_grams(self) -> float:
        grams = self.product.pack_grams if self.product else None
        return grams or 500.0

    def to_dict(self) -> dict:
        price = self.shopping_list.price_for(self.product) if self.shopping_list else None
        return {
            "id": self.id,
            "product": self.product.to_dict() if self.product else None,
            "quantity": self.quantity,
            "checked": bool(self.checked),
            "search_term": self.search_term,
            "needed_grams": self.needed_grams,
            "price": price.to_dict() if price else None,
            "line_total": round(price.price * (self.quantity or 0), 2) if price else None,
            "original_product": self.original_product.to_dict() if self.original_product else None,
            "was_substituted": self.original_product_id is not None,
        }


class Recipe(db.Model):
    __tablename__ = "recipes"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(36), index=True)
    shopping_list_id = db.Column(db.Integer, db.ForeignKey("shopping_lists.id"), index=True)
    day = db.Column(db.Integer, default=1)
    meal_type = db.Column(db.String(50))
    name = db.Column(db.String(200))
    portions = db.Column(db.Integer, default=1)
    calories_per_portion = db.Column(db.Integer)
    protein_per_portion = db.Column(db.Integer)
    prep_time_minutes = db.Column(db.Integer)
    ingredients = db.Column(db.JSON, default=list)
    instructions = db.Column(db.JSON, default=list)
    created_at = db.Column(db.DateTime, default=utcnow)

    shopping_list = db.relationship(
        "ShoppingList", backref=db.backref("recipes", lazy=True, cascade="all, delete-orphan")
    )

    def get_ingredients(self) -> list:
        return list(self.ingredients or [])

    def get_instructions(self) -> list:
        return list(self.instructions or [])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "day": self.day,
            "meal_type": self.meal_type,
            "name": self.name,
            "portions": self.portions,
            "calories_per_portion": self.calories_per_portion,
            "protein_per_portion": self.protein_per_portion,
            "prep_time_minutes": self.prep_time_minutes,
            "ingredients": self.get_ingredients(),
            "instructions": self.get_instructions(),
        }


class GenerationJob(db.Model):
    """Bakgrundsjobb för generering (AI-anrop kan ta en minut eller två)."""

    __tablename__ = "generation_jobs"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = db.Column(db.String(36), index=True, nullable=False)
    kind = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(10), default="pending")  # pending|running|done|error
    progress = db.Column(db.String(200))
    params = db.Column(db.JSON)
    result = db.Column(db.JSON)
    error = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    def to_dict(self) -> dict:
        return {
            "job_id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "result": self.result,
            "error": self.error,
        }
