"""Från näringsplan till färdig inköpslista med recept.

1. Måltidsplan (Claude eller receptmallar) med inköpsbehov i gram.
2. Sök varje behov hos vald butik (livepriser när det går, annars katalog).
3. Välj vara (Claude eller regler), räkna antal förpackningar mot behovet.
4. Håll budget genom att byta till billigare alternativ vid behov.
5. Spara lista, varor, recept och en ärlig näringsrapport.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from flask import current_app

from ...extensions import db
from ...models import NutritionPlan, Recipe, ShoppingItem, ShoppingList, UserSession
from ...schemas import GenerateIn
from ..allergens import is_allowed
from ..products import upsert_offer
from ..stores import Offer, get_price_source
from . import ai
from .rules import build_rule_plan
from .schema import MealPlanOut, ShoppingNeed

log = logging.getLogger(__name__)
MAX_CANDIDATES = 5
MAX_PACKS = 30


class GenerationError(Exception):
    """Fel som kan visas för användaren."""


@dataclass
class Line:
    need: ShoppingNeed
    candidates: list[Offer] = field(default_factory=list)
    chosen: Offer | None = None
    packs: int = 1

    @property
    def cost(self) -> float:
        return (self.chosen.price or 0) * self.packs if self.chosen else 0.0


def _packs_for(offer: Offer, grams: float) -> int:
    if not offer.pack_grams:
        return 1
    return max(1, min(MAX_PACKS, math.ceil(grams / offer.pack_grams * 0.97)))  # 3 % tolerans


def _relevant(offer: Offer, term: str) -> bool:
    """Grov kontroll att träffen faktiskt är det som söktes (butikssök ger ibland annat först)."""
    words = [w for w in term.lower().replace("-", " ").split() if len(w) > 2 and not w[0].isdigit()]
    name = offer.name.lower()
    # stam utan böjningsändelse: "tomater" ~ "tomat", "morötter" ~ "morot" (ö/o), "ägg" ~ "ägg"
    return not words or any(w[: max(3, len(w) - 2)].replace("ö", "o") in name.replace("ö", "o") for w in words)


def _rule_choice(line: Line, allergies: list[str], cheap: bool) -> Offer | None:
    allowed = [c for c in line.candidates if is_allowed(c.allergen_tags, allergies)]
    relevant = [c for c in allowed if _relevant(c, line.need.search_term)]
    if not relevant and line.candidates and line.candidates[0].source == "catalog":
        relevant = allowed  # katalogsökningen är redan grov – ta bästa träffen
    if not relevant:
        return None
    # Billigaste sättet att täcka behovet bland de bästa träffarna: en 2 kg-ost är
    # inget bra köp när receptet behöver 30 g. Utan prefer_cheaper vägs sökrankning in.
    pool = relevant[:8] if cheap else relevant[:5]
    return min(pool, key=lambda c: _line_cost(c, line.need.total_grams) * (1 if cheap else 1 + 0.05 * pool.index(c)))


def _line_cost(offer: Offer, grams: float) -> float:
    return (offer.price or 0) * _packs_for(offer, grams)


def _parallel(fn, items, workers: int):
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(fn, items))


def generate(
    session_id: str,
    params: GenerateIn,
    progress: Callable[[str], None] = lambda _msg: None,
    existing_list_id: int | None = None,
) -> dict:
    cfg = current_app.config
    plan = db.session.execute(
        db.select(NutritionPlan).filter_by(id=params.plan_id, session_id=session_id)
    ).scalar_one_or_none()
    if plan is None:
        raise GenerationError("Näringsplanen hittades inte.")
    meal_types = params.meal_types()
    if not meal_types:
        raise GenerationError("Välj minst en måltid.")

    settings = db.session.execute(db.select(UserSession).filter_by(session_id=session_id)).scalar_one_or_none()
    chain = params.store or (settings.preferred_store if settings else None) or "Willys"
    store_id = settings.store_id if settings and settings.preferred_store == chain else None
    allergies = plan.get_allergies_list()
    warnings: list[str] = []

    # 1. Måltidsplan -----------------------------------------------------------
    use_ai = params.use_ai_recipes and ai.ai_available()
    if params.use_ai_recipes and not use_ai:
        warnings.append("AI är inte konfigurerad – planen bygger på receptmallar.")
    meal_plan: MealPlanOut
    if use_ai:
        try:
            meal_plan = ai.plan_meals(
                days=params.days,
                meal_types=meal_types,
                household_size=params.household_size,
                plan=plan,
                allergies=allergies,
                budget=params.budget,
                store=chain,
                wishes=params.wishes,
                progress=progress,
            )
        except (ai.AIError, ai.AIUnavailable) as exc:
            raise GenerationError(str(exc)) from exc
    else:
        progress("Väljer recept …")
        meal_plan, rule_warnings = build_rule_plan(
            days=params.days,
            meal_types=meal_types,
            household_size=params.household_size,
            daily_kcal=plan.calories_target,
            allergies=allergies,
        )
        warnings += rule_warnings

    pantry = [n.display_name for n in meal_plan.shopping if n.pantry_staple]
    if pantry:
        warnings.append("Antas finnas hemma: " + ", ".join(sorted(set(pantry))) + ".")
    lines = [Line(need=n) for n in meal_plan.shopping if not n.pantry_staple and n.total_grams > 0]

    # 2. Sök i butiken ---------------------------------------------------------
    source = get_price_source(chain, store_id)
    progress(f"Söker varor och priser hos {chain} …")
    workers = cfg["STORE_MAX_CONCURRENCY"]
    results = _parallel(lambda ln: source.search(ln.need.search_term, limit=MAX_CANDIDATES), lines, workers)
    for line, offers in zip(lines, results, strict=True):
        line.candidates = offers[:MAX_CANDIDATES]

    if allergies:
        # Ingrediensförteckningen behövs för att kunna utesluta allergener säkert
        progress("Kontrollerar allergener i ingrediensförteckningar …")
        all_offers = [c for ln in lines for c in ln.candidates if not c.details_loaded]
        _parallel(source.load_details, all_offers, workers)

    # 3. Välj varor -------------------------------------------------------------
    cheap = params.prefer_cheaper or params.budget is not None
    ai_choices: dict[str, int] = {}
    if use_ai:
        progress("AI väljer de bästa varorna …")
        try:
            ai_choices = ai.choose_products(
                [
                    {
                        "key": ln.need.key,
                        "behov": ln.need.display_name,
                        "gram_som_behövs": round(ln.need.total_grams),
                        "kandidater": [
                            {
                                **c.summary_for_ai(),
                                "förpackningar_som_behövs": _packs_for(c, ln.need.total_grams),
                                "kostnad_för_behovet_kr": round(_line_cost(c, ln.need.total_grams), 2),
                            }
                            for c in ln.candidates
                        ],
                    }
                    for ln in lines
                    if ln.candidates
                ],
                allergies,
                cheap,
            )
        except (ai.AIError, ai.AIUnavailable) as exc:
            log.warning("AI-matchning misslyckades, använder regler: %s", exc)
    for line in lines:
        idx = ai_choices.get(line.need.key)
        if (
            idx is not None
            and 0 <= idx < len(line.candidates)
            and is_allowed(line.candidates[idx].allergen_tags, allergies)
        ):
            line.chosen = line.candidates[idx]
        elif idx == -1:
            line.chosen = None
        else:
            line.chosen = _rule_choice(line, allergies, cheap)
        if line.chosen:
            line.packs = _packs_for(line.chosen, line.need.total_grams)

    # 4. Budget ---------------------------------------------------------------
    if params.budget:
        total = sum(ln.cost for ln in lines)
        for line in sorted(lines, key=lambda ln: ln.cost, reverse=True):
            if total <= params.budget:
                break
            options = [
                c
                for c in line.candidates
                if is_allowed(c.allergen_tags, allergies) and _relevant(c, line.need.search_term)
            ]
            if not options or not line.chosen:
                continue
            cheapest = min(options, key=lambda c: _line_cost(c, line.need.total_grams))
            new_cost = _line_cost(cheapest, line.need.total_grams)
            if new_cost < line.cost:
                total -= line.cost - new_cost
                line.chosen, line.packs = cheapest, _packs_for(cheapest, line.need.total_grams)
        if total > params.budget:
            warnings.append(
                f"Budgeten på {params.budget:.0f} kr räcker inte – billigaste möjliga lista kostar ca {total:.0f} kr."
            )

    missing = [ln.need.display_name for ln in lines if not ln.chosen]
    if missing:
        warnings.append("Hittade ingen lämplig vara för: " + ", ".join(missing) + ".")

    chosen = [ln for ln in lines if ln.chosen]
    progress("Hämtar näringsvärden …")
    _parallel(lambda ln: source.load_details(ln.chosen), [ln for ln in chosen if not ln.chosen.details_loaded], workers)

    if not source.is_live:
        warnings.append(f"Priserna för {chain} är uppskattade – livepriser finns för Willys och Hemköp.")
    elif source.live_failures:
        warnings.append(f"{chain} svarade inte för alla sökningar – vissa priser är uppskattade.")

    # 5. Spara ------------------------------------------------------------------
    progress("Sparar inköpslistan …")
    if existing_list_id:
        shopping_list = db.session.execute(
            db.select(ShoppingList).filter_by(id=existing_list_id, session_id=session_id)
        ).scalar_one()
        shopping_list.items.clear()
        for recipe in list(shopping_list.recipes):
            db.session.delete(recipe)
    else:
        shopping_list = ShoppingList(session_id=session_id)
        db.session.add(shopping_list)

    kind = "AI-plan" if use_ai else "Matplan"
    shopping_list.name = f"{kind} – {plan.name} ({params.days} dagar, {params.household_size} pers)"
    shopping_list.store = chain
    shopping_list.store_id = store_id
    shopping_list.days = params.days
    shopping_list.plan_id = plan.id
    shopping_list.budget = params.budget
    shopping_list.household_size = params.household_size
    shopping_list.ai_generated = use_ai

    for line in chosen:
        product = upsert_offer(line.chosen)
        if not product.category:
            product.category = line.need.category
        shopping_list.items.append(
            ShoppingItem(
                product=product,
                quantity=line.packs,
                search_term=line.need.search_term,
                needed_grams=round(line.need.total_grams),
            )
        )
    for r in meal_plan.recipes:
        db.session.add(
            Recipe(
                session_id=session_id,
                shopping_list=shopping_list,
                day=r.day,
                meal_type=r.meal_type,
                name=r.name,
                portions=r.portions,
                calories_per_portion=r.calories_per_portion,
                protein_per_portion=r.protein_per_portion,
                prep_time_minutes=r.prep_time_minutes,
                ingredients=[i.model_dump() for i in r.ingredients],
                instructions=list(r.instructions),
            )
        )

    report = nutrition_report(lines, plan, params.days, params.household_size)
    if report["estimated_share"] > 0.3:
        warnings.append(
            f"Näringsvärdena är delvis uppskattade ({round(report['estimated_share'] * 100)} % av energin saknar "
            "deklaration från butiken)."
        )
    shopping_list.nutrition_report = report
    shopping_list.warnings = warnings
    shopping_list.recalculate_total()
    db.session.commit()

    result = shopping_list.to_dict()
    result["recipes"] = [r.to_dict() for r in sorted(shopping_list.recipes, key=lambda r: (r.day, r.id or 0))]
    result["notes"] = meal_plan.notes
    return result


def nutrition_report(lines: list[Line], plan: NutritionPlan, days: int, household: int) -> dict:
    """Näring i det som planen faktiskt äter upp (behovet i gram, inte hela förpackningar)."""
    keys = ["calories", "protein", "carbs", "fat", "fiber"]
    totals = dict.fromkeys(keys, 0.0)
    estimated_kcal = 0.0
    for line in lines:
        grams = line.need.total_grams if line.chosen else 0
        if not grams:
            continue
        declared = line.chosen.nutrition if line.chosen else None
        if declared and declared.get("calories") is not None:
            per100 = {k: declared.get(k) or 0 for k in keys}
        else:
            est = line.need.estimated_per_100g
            per100 = {"calories": est.kcal, "protein": est.protein, "carbs": est.carbs, "fat": est.fat, "fiber": 0}
            estimated_kcal += est.kcal * grams / 100
        for k in keys:
            totals[k] += per100[k] * grams / 100
    targets = {k: plan.target(k)[0] * days * household for k in keys}
    coverage = {k: round(totals[k] / targets[k] * 100) if targets[k] else 0 for k in keys}
    return {
        "totals": {k: round(v) for k, v in totals.items()},
        "targets": {k: round(v) for k, v in targets.items()},
        "coverage": coverage,
        "per_person_per_day": {k: round(totals[k] / max(1, days * household)) for k in keys},
        "estimated_share": round(estimated_kcal / totals["calories"], 2) if totals["calories"] else 0,
    }
