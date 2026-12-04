"""JSON-API. Alla användarresurser kontrolleras mot sessionens ägare."""

from __future__ import annotations

from flask import Blueprint, Response, current_app, jsonify, request
from pydantic import BaseModel, ValidationError

from ..constants import ALLERGENS, RDI_VALUES, STORES
from ..extensions import db, limiter
from ..models import PLAN_TARGETS, NutritionPlan, Product, ShoppingItem, ShoppingList
from ..schemas import (
    AddItemIn,
    GenerateIn,
    ItemUpdateIn,
    ListIn,
    ListUpdateIn,
    NewProductIn,
    PlanIn,
    SettingsIn,
)
from ..security import current_sid, owned_item, owned_list, owned_plan, touch_session, user_settings
from ..services import jobs
from ..services.planner import pipeline
from ..services.products import upsert_offer
from ..services.shopping import export_csv, export_for_store, export_text, find_alternatives, packs_for
from ..services.stores import StoreUnavailable, get_price_source, nearest_stores

bp = Blueprint("api", __name__, url_prefix="/api")


class BadRequest(Exception):
    def __init__(self, message: str):
        self.message = message


@bp.errorhandler(BadRequest)
def _bad_request(exc: BadRequest):
    return jsonify({"error": exc.message}), 400


def parse(model: type[BaseModel], partial_defaults: dict | None = None):
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise BadRequest("Ogiltig JSON.")
    if partial_defaults:
        data = {**partial_defaults, **data}
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(p) for p in first.get("loc", []))
        raise BadRequest(f"Ogiltigt värde för {field}: {first.get('msg')}") from None


# ---- Näringsplaner ---------------------------------------------------------------
def _apply_plan(plan: NutritionPlan, data: PlanIn) -> None:
    plan.name = data.name
    plan.allergies = data.allergies
    for key in PLAN_TARGETS:
        setattr(plan, f"{key}_target", getattr(data, key))
        setattr(plan, f"{key}_mode", getattr(data, f"{key}_mode"))


@bp.route("/plans", methods=["GET", "POST"])
def plans():
    if request.method == "POST":
        touch_session()
        plan = NutritionPlan(session_id=current_sid())
        _apply_plan(plan, parse(PlanIn))
        db.session.add(plan)
        db.session.commit()
        return jsonify(plan.to_dict()), 201
    rows = db.session.execute(db.select(NutritionPlan).filter_by(session_id=current_sid())).scalars()
    return jsonify([p.to_dict() for p in rows])


@bp.route("/plans/<int:plan_id>", methods=["GET", "PUT", "DELETE"])
def plan_detail(plan_id: int):
    plan = owned_plan(plan_id)
    if request.method == "DELETE":
        db.session.delete(plan)
        db.session.commit()
        return "", 204
    if request.method == "PUT":
        current = {"name": plan.name, "allergies": plan.get_allergies_list()}
        for key in PLAN_TARGETS:
            current[key] = getattr(plan, f"{key}_target")
            current[f"{key}_mode"] = getattr(plan, f"{key}_mode")
        _apply_plan(plan, parse(PlanIn, current))
        db.session.commit()
    return jsonify(plan.to_dict())


@bp.get("/allergens")
def allergens():
    return jsonify(ALLERGENS)


@bp.get("/rdi")
def rdi():
    return jsonify(RDI_VALUES)


# ---- Inställningar och butiker -----------------------------------------------------
@bp.route("/user-settings", methods=["GET", "PUT"])
def settings():
    row = user_settings(create=True)
    if request.method == "PUT":
        data = parse(SettingsIn)
        fields = data.model_dump(exclude_unset=True)
        for key, value in fields.items():
            setattr(row, key, value)
        if "preferred_store" in fields and "store_id" not in fields:
            row.store_id = row.store_name = None
    db.session.commit()
    return jsonify(row.to_dict())


@bp.get("/stores")
@limiter.limit("30 per minute")
def stores():
    chain = request.args.get("chain", "")
    if chain not in STORES:
        raise BadRequest("Okänd butikskedja.")
    try:
        found = nearest_stores(chain, request.args.get("postal_code"))
    except StoreUnavailable:
        return jsonify({"error": f"Kunde inte hämta butiker från {chain} just nu."}), 502
    return jsonify([s.to_dict() for s in found])


# ---- Produkter -----------------------------------------------------------------------
@bp.get("/search")
@limiter.limit("60 per minute")
def search():
    query = (request.args.get("q") or "").strip()[:100]
    limit = max(1, min(request.args.get("limit", 20, type=int), 40))
    if not query:
        return jsonify([])
    row = user_settings()
    chain = request.args.get("store") or (row.preferred_store if row else None) or "Willys"
    store_id = row.store_id if row and row.preferred_store == chain else None
    offers = get_price_source(chain, store_id).search(query, limit=limit)
    products = [upsert_offer(o) for o in offers]
    db.session.commit()
    return jsonify([p.to_dict() for p in products])


@bp.route("/products", methods=["GET", "POST"])
def products():
    if request.method == "POST":
        data = parse(NewProductIn)
        product = Product(source="manual", **data.model_dump())
        db.session.add(product)
        db.session.commit()
        return jsonify(product.to_dict()), 201
    ids = request.args.get("ids", "")
    wanted = [int(i) for i in ids.split(",") if i.isdigit()][:100]
    rows = db.session.execute(db.select(Product).where(Product.id.in_(wanted))).scalars() if wanted else []
    return jsonify([p.to_dict() for p in rows])


# ---- Inköpslistor ------------------------------------------------------------------------
@bp.route("/shopping-lists", methods=["GET", "POST"])
def shopping_lists():
    if request.method == "POST":
        touch_session()
        data = parse(ListIn)
        if data.plan_id is not None:
            owned_plan(data.plan_id)
        lst = ShoppingList(
            session_id=current_sid(),
            name=data.name,
            store=data.store if data.store in STORES else None,
            days=data.days,
            plan_id=data.plan_id,
        )
        db.session.add(lst)
        db.session.commit()
        return jsonify(lst.to_dict()), 201
    rows = db.session.execute(
        db.select(ShoppingList).filter_by(session_id=current_sid()).order_by(ShoppingList.created_at.desc())
    ).scalars()
    return jsonify([lst.to_dict(include_items=False) for lst in rows])


@bp.route("/shopping-lists/<int:list_id>", methods=["GET", "PUT", "DELETE"])
def shopping_list(list_id: int):
    lst = owned_list(list_id)
    if request.method == "DELETE":
        db.session.delete(lst)
        db.session.commit()
        return "", 204
    if request.method == "PUT":
        data = parse(ListUpdateIn)
        if data.name:
            lst.name = data.name
        if data.store in STORES and data.store != lst.store:
            lst.store, lst.store_id = data.store, None
        lst.recalculate_total()
        db.session.commit()
    result = lst.to_dict()
    result["recipes_count"] = len(lst.recipes)
    return jsonify(result)


@bp.post("/shopping-lists/<int:list_id>/items")
def add_item(list_id: int):
    lst = owned_list(list_id)
    data = parse(AddItemIn)
    product = db.session.get(Product, data.product_id) if data.product_id else None
    if product is None and data.product is not None:
        product = Product(source="manual", **data.product.model_dump())
        db.session.add(product)
    if product is None:
        raise BadRequest("Ingen produkt angiven.")
    existing = next((i for i in lst.items if i.product_id == product.id), None)
    if existing:
        existing.quantity += data.quantity
        item = existing
    else:
        item = ShoppingItem(product=product, quantity=data.quantity, search_term=product.name)
        lst.items.append(item)
    lst.recalculate_total()
    db.session.commit()
    return jsonify(item.to_dict()), 201


@bp.route("/shopping-items/<int:item_id>", methods=["PUT", "DELETE"])
def shopping_item(item_id: int):
    item = owned_item(item_id)
    lst = item.shopping_list
    if request.method == "DELETE":
        lst.items.remove(item)
        lst.recalculate_total()
        db.session.commit()
        return "", 204
    data = parse(ItemUpdateIn)
    if data.quantity is not None:
        item.quantity = data.quantity
    if data.checked is not None:
        item.checked = data.checked
    lst.recalculate_total()
    db.session.commit()
    return jsonify(item.to_dict())


@bp.get("/shopping-items/<int:item_id>/alternatives")
@limiter.limit("30 per minute")
def alternatives(item_id: int):
    item = owned_item(item_id)
    result = find_alternatives(item)
    db.session.commit()
    return jsonify(result)


@bp.post("/shopping-items/<int:item_id>/substitute")
def substitute(item_id: int):
    item = owned_item(item_id)
    lst = item.shopping_list
    body = request.get_json(silent=True) or {}
    new_id = body.get("new_product_id")
    if new_id is not None:
        product = db.session.get(Product, int(new_id)) if str(new_id).isdigit() else None
    else:
        options = find_alternatives(item)["single"]
        product = db.session.get(Product, options[0]["id"]) if options else None
    if product is None:
        return jsonify({"error": "Ingen lämplig ersättning hittades"}), 404
    if not item.original_product_id:
        item.original_product_id = item.product_id
    item.product = product
    item.quantity = packs_for(product, item.needed_grams) if item.needed_grams else item.quantity
    lst.recalculate_total()
    db.session.commit()
    return jsonify({"success": True, "item": item.to_dict(), "message": f"Bytte till {product.name}"})


@bp.post("/shopping-items/<int:item_id>/revert")
def revert(item_id: int):
    item = owned_item(item_id)
    if not item.original_product_id:
        raise BadRequest("Produkten har inte bytts ut.")
    item.product_id, item.original_product_id = item.original_product_id, None
    db.session.flush()
    db.session.refresh(item)
    if item.needed_grams:
        item.quantity = packs_for(item.product, item.needed_grams)
    item.shopping_list.recalculate_total()
    db.session.commit()
    return jsonify({"success": True, "item": item.to_dict(), "message": "Återställde originalprodukten"})


@bp.post("/shopping-items/<int:item_id>/substitute-combined")
def substitute_combined(item_id: int):
    item = owned_item(item_id)
    lst = item.shopping_list
    body = request.get_json(silent=True) or {}
    ids, qtys = body.get("product_ids") or [], body.get("quantities") or []
    if not ids or len(ids) != len(qtys) or len(ids) > 5:
        raise BadRequest("product_ids och quantities krävs och måste vara lika långa.")
    try:
        pairs = [(db.session.get(Product, int(pid)), max(1, min(99, int(q)))) for pid, q in zip(ids, qtys, strict=True)]
    except (TypeError, ValueError):
        raise BadRequest("Ogiltiga produkt-id eller antal.") from None
    if any(p is None for p, _ in pairs):
        return jsonify({"error": "En av produkterna hittades inte"}), 404
    original = item.original_product_id or item.product_id
    item.original_product_id = original
    (first, first_qty), rest = pairs[0], pairs[1:]
    item.product, item.quantity = first, first_qty
    for product, qty in rest:
        lst.items.append(
            ShoppingItem(product=product, quantity=qty, original_product_id=original, search_term=item.search_term)
        )
    item.needed_grams = None  # behovet täcks nu av flera rader
    lst.recalculate_total()
    db.session.commit()
    return jsonify({"success": True, "message": f"Ersatte med {len(pairs)} produkter", "items_created": len(pairs)})


# ---- Export ----------------------------------------------------------------------------------
@bp.get("/shopping-lists/<int:list_id>/export/csv")
def export_list_csv(list_id: int):
    lst = owned_list(list_id)
    return Response(
        export_csv(lst),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=inkopslista_{lst.id}.csv"},
    )


@bp.get("/shopping-lists/<int:list_id>/export/text")
def export_list_text(list_id: int):
    return jsonify(export_text(owned_list(list_id)))


@bp.get("/shopping-lists/<int:list_id>/export/store/<store>")
def export_list_store(list_id: int, store: str):
    lst = owned_list(list_id)
    if store.lower() not in {s.lower() for s in STORES} | {"hemkop"}:
        raise BadRequest("Okänd butik.")
    return jsonify(export_for_store(lst, store))


# ---- Generering (bakgrundsjobb) ---------------------------------------------------------------
def _ai_limit() -> str:
    return current_app.config["AI_RATE_LIMIT"]


@bp.post("/generate-list")
@limiter.limit(_ai_limit, exempt_when=lambda: not (request.get_json(silent=True) or {}).get("use_ai_recipes"))
def generate_list():
    params = parse(GenerateIn)
    owned_plan(params.plan_id)
    touch_session()
    sid = current_sid()
    job = jobs.start_job(
        sid, "generate", params.model_dump(), lambda progress: pipeline.generate(sid, params, progress)
    )
    db.session.refresh(job)
    return jsonify({**job.to_dict(), "status_url": f"/api/jobs/{job.id}"}), 202


@bp.post("/shopping-lists/<int:list_id>/regenerate-recipes")
@limiter.limit(_ai_limit)
def regenerate_recipes(list_id: int):
    lst = owned_list(list_id)
    if not lst.plan_id:
        raise BadRequest("Ingen näringsplan kopplad till listan.")
    body = request.get_json(silent=True) or {}
    meal_flags = {
        k: body[k] for k in ("include_breakfast", "include_lunch", "include_dinner", "include_snacks") if k in body
    }
    params = parse(
        GenerateIn,
        {
            "plan_id": lst.plan_id,
            "days": lst.days or 7,
            "store": lst.store,
            "budget": lst.budget,
            "household_size": lst.household_size or 1,
            "use_ai_recipes": True,
            **meal_flags,
        },
    )
    sid = current_sid()
    job = jobs.start_job(
        sid,
        "regenerate",
        params.model_dump(),
        lambda progress: pipeline.generate(sid, params, progress, existing_list_id=list_id),
    )
    db.session.refresh(job)
    return jsonify({**job.to_dict(), "status_url": f"/api/jobs/{job.id}"}), 202


@bp.get("/jobs/<job_id>")
def job_status(job_id: str):
    job = jobs.get_job(job_id, current_sid())
    if job is None:
        return jsonify({"error": "Jobbet hittades inte"}), 404
    return jsonify(job.to_dict())
