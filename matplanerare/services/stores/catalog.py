"""Offline-katalog med uppskattade priser.

Används för kedjor utan livepriser (ICA, Coop, Lidl, City Gross), när
livepriser är avstängda och som reserv när butikens API inte svarar.
Priserna är uppskattningar (se data/catalog.json) och visas som "Uppskattat".
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from ..units import parse_pack_grams
from .base import Offer

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "catalog.json"


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-zåäö0-9]+", text.lower()) if len(t) > 1}


@lru_cache(maxsize=1)
def _load() -> dict:
    with open(CATALOG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def catalog_products() -> list[dict]:
    return _load()["products"]


def catalog_image(key: str | None) -> str | None:
    return _load()["images"].get(key) if key else None


class CatalogProvider:
    is_live = False

    def __init__(self, chain: str | None = None):
        self.chain = chain or "Uppskattat"

    def _offer(self, p: dict) -> Offer:
        prices = p.get("prices") or {}
        price = prices.get(self.chain)
        if price is None and prices:
            # Kedjan finns inte i katalogen: använd medelpriset som uppskattning
            price = round(sum(prices.values()) / len(prices), 2)
        return Offer(
            source="catalog",
            external_id=_slug(f"{p['name']}-{p.get('brand') or ''}"),
            name=p["name"],
            brand=p.get("brand"),
            weight=p.get("weight"),
            pack_grams=parse_pack_grams(p.get("weight"), p["name"]),
            price=price,
            store=self.chain,
            category=p.get("category"),
            image_url=catalog_image(p.get("image_key")),
            is_live=False,
            prices_by_store=dict(prices),
            nutrition=dict(p.get("nutrition") or {}) or None,
            allergen_tags=list(p.get("allergens") or []),
            details_loaded=True,
        )

    def search(self, query: str, store_id: str | None = None, limit: int = 8) -> list[Offer]:
        q = query.lower().strip()
        q_tokens = _tokens(q)
        scored = []
        for p in catalog_products():
            name = p["name"].lower()
            cat = (p.get("category") or "").lower()
            score = 0.0
            if q and (q in name or name in q):
                score += 3
            if q and (cat == q or cat in q or q in cat):
                score += 2
            overlap = q_tokens & (_tokens(name) | {cat})
            score += len(overlap)
            # delord: "kycklingfilé" ~ "kyckling"
            if not overlap and any(t.startswith(cat) or cat.startswith(t) for t in q_tokens if len(t) > 3 and cat):
                score += 1
            if score > 0:
                scored.append((score, p))
        scored.sort(key=lambda sp: (-sp[0], min((sp[1].get("prices") or {"x": 0}).values())))
        return [self._offer(p) for _, p in scored[:limit]]

    def load_details(self, offer: Offer, store_id: str | None = None) -> Offer:
        return offer
