"""Gemensamma typer för prisleverantörer (butiker)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Offer:
    """En produkt som den ser ut hos en butik vid en viss tidpunkt."""

    source: str  # "willys" | "hemkop" | "catalog"
    external_id: str
    name: str
    store: str  # kedjans visningsnamn, t.ex. "Hemköp"
    price: float | None = None  # pris per förpackning
    brand: str | None = None
    weight: str | None = None
    pack_grams: float | None = None
    store_id: str | None = None
    unit_price: float | None = None
    unit_price_unit: str | None = None
    promotion: str | None = None
    image_url: str | None = None
    source_url: str | None = None
    category: str | None = None
    labels: list[str] = field(default_factory=list)
    is_live: bool = False
    # För katalogen: uppskattade priser för flera kedjor
    prices_by_store: dict[str, float] = field(default_factory=dict)
    nutrition: dict[str, float] | None = None  # per 100 g
    ingredients: str | None = None
    allergen_tags: list[str] | None = None  # None = okänt
    ean: str | None = None
    details_loaded: bool = False

    def summary_for_ai(self) -> dict[str, Any]:
        """Kompakt beskrivning till matchningssteget i AI-flödet."""
        return {
            "name": self.name,
            "brand": self.brand,
            "size": self.weight,
            "price_sek": self.price,
            "compare_price": f"{self.unit_price} kr/{self.unit_price_unit}" if self.unit_price else None,
            "promotion": self.promotion,
            "allergen_tags": self.allergen_tags,
            "ingredients": (self.ingredients or "")[:300] or None,
        }


@dataclass
class StoreLocation:
    id: str
    name: str
    chain: str
    address: str | None = None
    postal_code: str | None = None
    town: str | None = None
    latitude: float | None = None
    longitude: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "chain": self.chain,
            "address": self.address,
            "postal_code": self.postal_code,
            "town": self.town,
        }


class PriceProvider(Protocol):
    chain: str
    is_live: bool

    def search(self, query: str, store_id: str | None = None, limit: int = 8) -> list[Offer]: ...

    def load_details(self, offer: Offer, store_id: str | None = None) -> Offer: ...


class StoreUnavailable(Exception):
    """Butikens API svarade inte eller gav oväntat svar."""


class TTLCache:
    """Liten trådsäker cache med livslängd per post (räcker för en process)."""

    def __init__(self, ttl_seconds: int, max_items: int = 5000):
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any | None:
        with self._lock:
            hit = self._data.get(key)
            if not hit:
                return None
            expires, value = hit
            if expires < time.monotonic():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: Any, value: Any, ttl: int | None = None) -> None:
        with self._lock:
            if len(self._data) >= self.max_items:
                # släng äldsta tiondelen
                for old in sorted(self._data, key=lambda k: self._data[k][0])[: self.max_items // 10]:
                    self._data.pop(old, None)
            self._data[key] = (time.monotonic() + (ttl or self.ttl), value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
