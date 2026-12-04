"""Inköpslistor: alternativ/ersättningar, export och visningshjälp."""

from __future__ import annotations

import csv
import io
import itertools
import math

from ..models import Product, ShoppingItem, ShoppingList
from .allergens import is_allowed
from .products import upsert_offer
from .stores import get_price_source

CATEGORY_EMOJIS = {
    "mjölk": "🥛",
    "mejeri": "🥛",
    "dairy": "🥛",
    "yoghurt": "🥛",
    "kvarg": "🥛",
    "grädde": "🥛",
    "bröd": "🍞",
    "ägg": "🥚",
    "smör": "🧈",
    "ost": "🧀",
    "kyckling": "🍗",
    "lax": "🐟",
    "fisk": "🐟",
    "torsk": "🐟",
    "räk": "🦐",
    "färs": "🥩",
    "fläsk": "🥓",
    "kött": "🥩",
    "bacon": "🥓",
    "korv": "🌭",
    "protein": "🍗",
    "ris": "🍚",
    "pasta": "🍝",
    "spaghetti": "🍝",
    "potatis": "🥔",
    "kolhydrater": "🍞",
    "tomat": "🍅",
    "gurka": "🥒",
    "sallad": "🥬",
    "spenat": "🥬",
    "morot": "🥕",
    "morötter": "🥕",
    "lök": "🧅",
    "vitlök": "🧄",
    "broccoli": "🥦",
    "paprika": "🫑",
    "majs": "🌽",
    "grönsaker": "🥬",
    "banan": "🍌",
    "äpple": "🍎",
    "apelsin": "🍊",
    "blåbär": "🫐",
    "frukt": "🍎",
    "avokado": "🥑",
    "havregryn": "🥣",
    "gryn": "🥣",
    "linser": "🫘",
    "bönor": "🫘",
    "kikärt": "🫘",
    "tofu": "🧊",
    "nöt": "🥜",
    "mandel": "🥜",
    "olja": "🫒",
    "kryddor": "🧂",
    "skafferi": "🥫",
}

STORE_URLS = {
    "ica": "https://www.ica.se/handla/",
    "coop": "https://www.coop.se/handla/",
    "willys": "https://www.willys.se/",
    "hemköp": "https://www.hemkop.se/",
    "hemkop": "https://www.hemkop.se/",
    "lidl": "https://www.lidl.se/",
    "city gross": "https://www.citygross.se/",
}


def emoji_for(product: Product | dict | None) -> str:
    if not product:
        return "🛒"
    get = product.get if isinstance(product, dict) else lambda k: getattr(product, k, None)
    category = (get("category") or "").lower()
    if category in CATEGORY_EMOJIS:
        return CATEGORY_EMOJIS[category]
    name = (get("name") or "").lower()
    return next((e for k, e in CATEGORY_EMOJIS.items() if k in name), "🛒")


def _allergies(shopping_list: ShoppingList) -> list[str]:
    return shopping_list.plan.get_allergies_list() if shopping_list.plan else []


def _target_grams(item: ShoppingItem) -> float:
    if item.needed_grams:
        return item.needed_grams
    return (item.product.pack_grams or 500) * (item.quantity or 1) if item.product else 500


def packs_for(product: Product, grams: float) -> int:
    pack = product.pack_grams
    return max(1, min(30, math.ceil(grams / pack * 0.97))) if pack else 1


def find_alternatives(item: ShoppingItem, limit: int = 8) -> dict:
    lst = item.shopping_list
    allergies = _allergies(lst)
    source = get_price_source(lst.store, lst.store_id)
    term = item.search_term or (item.product.name if item.product else "")
    offers = source.search(term, limit=limit + 2)
    if allergies:
        for offer in offers:
            source.load_details(offer)
    current_ext = item.product.external_id if item.product else None
    products: list[Product] = []
    for offer in offers:
        if offer.external_id == current_ext or not is_allowed(offer.allergen_tags, allergies):
            continue
        products.append(upsert_offer(offer))
    grams = _target_grams(item)

    def line_cost(p: Product) -> float:
        price = lst.price_for(p)
        return (price.price if price else 0) * packs_for(p, grams)

    single = []
    for p in sorted(products, key=line_cost)[:limit]:
        d = p.to_dict()
        d["packs_needed"] = packs_for(p, grams)
        d["line_total"] = round(line_cost(p), 2)
        single.append(d)

    combined = []
    sized = [p for p in products if p.pack_grams and lst.price_for(p)]
    for a, b in itertools.combinations(sized, 2):
        best = None
        for qa in range(1, 7):
            rest = grams - qa * a.pack_grams
            qb = max(1, math.ceil(rest / b.pack_grams)) if rest > 0 else 0
            if qb == 0 or qb > 6:
                continue
            cost = qa * lst.price_for(a).price + qb * lst.price_for(b).price
            if best is None or cost < best[0]:
                best = (cost, qa, qb)
        if best:
            cost, qa, qb = best
            combined.append(
                {
                    "products": [a.to_dict(), b.to_dict()],
                    "quantities": [qa, qb],
                    "total_price": round(cost, 2),
                    "total_grams": round(qa * a.pack_grams + qb * b.pack_grams),
                }
            )
    single_best = min((s["line_total"] for s in single), default=None)
    combined = [c for c in combined if single_best is None or c["total_price"] < single_best]
    combined.sort(key=lambda c: c["total_price"])
    return {"single": single, "combined": combined[:3]}


def _csv_cell(value) -> str:
    text = "" if value is None else str(value)
    # Skydd mot formelinjektion när CSV öppnas i Excel
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def export_csv(lst: ShoppingList) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Produkt", "Märke", "Vikt", "Antal", "Pris", "Totalt", "Kategori", "Prisinfo"])
    total = 0.0
    for item in lst.items:
        p = item.product
        price = lst.price_for(p)
        line = (price.price if price else 0) * (item.quantity or 0)
        total += line
        writer.writerow(
            [
                _csv_cell(p.name),
                _csv_cell(p.brand),
                _csv_cell(p.weight),
                item.quantity,
                f"{price.price:.2f}".replace(".", ",") if price else "",
                f"{line:.2f}".replace(".", ","),
                _csv_cell(p.category),
                ("Live" if price.is_live else "Uppskattat") if price else "",
            ]
        )
    writer.writerow([])
    writer.writerow(["TOTALT", "", "", "", "", f"{total:.2f}".replace(".", ","), "", ""])
    if (lst.household_size or 1) > 1:
        writer.writerow(["Per person", "", "", "", "", f"{total / lst.household_size:.2f}".replace(".", ","), "", ""])
    return "﻿" + out.getvalue()  # BOM så att Excel läser UTF-8 rätt


def export_text(lst: ShoppingList) -> dict:
    lines = [f"📋 {lst.name}"]
    if lst.store:
        lines.append(f"🏪 {lst.store}")
    lines.append("")
    categories: dict[str, list[ShoppingItem]] = {}
    for item in lst.items:
        categories.setdefault(item.product.category or "övrigt", []).append(item)
    total = 0.0
    for cat, items in categories.items():
        lines.append(f"── {cat.upper()} ──")
        for item in items:
            price = lst.price_for(item.product)
            total += (price.price if price else 0) * item.quantity
            qty = f" x{item.quantity}" if item.quantity > 1 else ""
            lines.append(f"☐ {item.product.name}{qty}" + (f" ({price.price:.0f} kr)" if price else ""))
        lines.append("")
    lines.append(f"💰 Totalt: {total:.0f} kr")
    if (lst.household_size or 1) > 1:
        lines.append(f"👥 Per person: {total / lst.household_size:.0f} kr")
    return {"text": "\n".join(lines), "total": round(total, 2), "item_count": len(lst.items)}


def export_for_store(lst: ShoppingList, store: str) -> dict:
    store_lower = store.lower()
    items, total = [], 0.0
    for item in lst.items:
        p = item.product
        price = p.best_price(store) if p else None
        line = (price.price if price else 0) * item.quantity
        total += line
        items.append(
            {
                "name": p.name,
                "brand": p.brand,
                "weight": p.weight,
                "quantity": item.quantity,
                "price": price.price if price else None,
                "is_live": bool(price and price.is_live),
                "total": round(line, 2),
                "url": p.source_url,
            }
        )
    simple = []
    for it in items:
        name = it["name"]
        if it["brand"] and name.endswith(it["brand"]):
            name = name[: -len(it["brand"])].strip()
        simple.append(f"{name} x{it['quantity']}" if it["quantity"] > 1 else name)
    detailed = [f"Inköpslista – {store}", "-" * 30]
    detailed += [f"• {it['name']}" + (f" x{it['quantity']}" if it["quantity"] > 1 else "") for it in items]
    detailed += ["-" * 30, f"Totalt: {total:.0f} kr"]
    url = STORE_URLS.get(store_lower, "")
    return {
        "store": store,
        "store_url": url,
        "items": items,
        "total": round(total, 2),
        "text_for_clipboard": "\n".join(simple),
        "detailed_text": "\n".join(detailed),
        "note": f"Listan kopierad! Gå till {url or store} och sök upp varorna.",
        "instruction": "Tips: varorna med länk öppnar produkten direkt hos Willys/Hemköp.",
        "export_options": [
            {"type": "clipboard", "description": "Kopiera som text"},
            {"type": "csv", "description": "Ladda ner som CSV"},
        ],
    }
