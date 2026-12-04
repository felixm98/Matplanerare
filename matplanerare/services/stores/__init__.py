"""Val av prisleverantör per kedja, med reserv till offline-katalogen."""

from __future__ import annotations

import logging
from functools import lru_cache

from flask import current_app

from .axfood import CHAINS as AXFOOD_CHAINS
from .axfood import AxfoodProvider
from .base import Offer, StoreLocation, StoreUnavailable
from .catalog import CatalogProvider

log = logging.getLogger(__name__)

__all__ = [
    "Offer",
    "StoreLocation",
    "StoreUnavailable",
    "PriceSource",
    "get_price_source",
    "nearest_stores",
    "chain_key",
]


def chain_key(chain: str | None) -> str | None:
    """'Hemköp' -> 'hemkop' om kedjan har livepriser, annars None."""
    if not chain:
        return None
    normalized = chain.lower().replace("ö", "o").replace(" ", "")
    return normalized if normalized in AXFOOD_CHAINS else None


@lru_cache(maxsize=4)
def _axfood(key: str, timeout: float, user_agent: str, ttl: int) -> AxfoodProvider:
    return AxfoodProvider(key, timeout=timeout, user_agent=user_agent, cache_ttl=ttl)


class PriceSource:
    """Söker live hos kedjan om möjligt, annars i katalogen."""

    def __init__(self, chain: str | None, store_id: str | None = None):
        self.chain = chain or "Willys"
        self.store_id = store_id
        self.catalog = CatalogProvider(self.chain)
        self.live = None
        key = chain_key(self.chain)
        cfg = current_app.config
        if key and cfg.get("LIVE_PRICES_ENABLED"):
            self.live = _axfood(key, cfg["STORE_HTTP_TIMEOUT"], cfg["STORE_USER_AGENT"], cfg["STORE_CACHE_TTL_SECONDS"])
        self.live_failures = 0

    @property
    def is_live(self) -> bool:
        return self.live is not None

    def search(self, query: str, limit: int = 8) -> list[Offer]:
        if self.live is not None and self.live_failures < 3:
            try:
                offers = self.live.search(query, store_id=self.store_id, limit=limit)
                if offers:
                    return offers
            except StoreUnavailable as exc:
                self.live_failures += 1
                log.warning("Livepriser otillgängliga (%s), använder katalogen", exc)
        return self.catalog.search(query, limit=limit)

    def load_details(self, offer: Offer) -> Offer:
        if offer.source == "catalog" or self.live is None:
            return offer
        try:
            return self.live.load_details(offer, store_id=self.store_id)
        except StoreUnavailable as exc:
            log.warning("Kunde inte hämta produktdetaljer: %s", exc)
            return offer


def get_price_source(chain: str | None, store_id: str | None = None) -> PriceSource:
    return PriceSource(chain, store_id)


def _postal_int(code: str | None) -> int | None:
    digits = "".join(ch for ch in (code or "") if ch.isdigit())
    return int(digits) if len(digits) == 5 else None


def nearest_stores(chain: str, postal_code: str | None, limit: int = 10) -> list[StoreLocation]:
    """Butiker sorterade efter närhet i postnummer (svenska postnummer är geografiska)."""
    key = chain_key(chain)
    if not key or not current_app.config.get("LIVE_PRICES_ENABLED"):
        return []
    cfg = current_app.config
    provider = _axfood(key, cfg["STORE_HTTP_TIMEOUT"], cfg["STORE_USER_AGENT"], cfg["STORE_CACHE_TTL_SECONDS"])
    stores = provider.list_stores()
    target = _postal_int(postal_code)
    if target is None:
        return sorted(stores, key=lambda s: s.name)[:limit]
    return sorted(stores, key=lambda s: abs((_postal_int(s.postal_code) or 99999) - target))[:limit]
