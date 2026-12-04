"""Livepriser, produktbilder och näringsvärden från Willys och Hemköp (Axfood).

Använder samma JSON-gränssnitt som butikernas egna webbplatser. Det är inte ett
dokumenterat publikt API: det kan ändras utan förvarning och användningen bör
stämmas av mot Axfoods villkor innan kommersiell drift. Därför:
- svar cachas (standard 6 h) och antalet samtidiga anrop är begränsat,
- vi identifierar oss med en ärlig User-Agent,
- allt faller tillbaka till offline-katalogen om något går fel.

Priser är butiksspecifika hos Hemköp (franchise) och i viss mån hos Willys.
Vald butik aktiveras i en egen HTTP-session (cookie) innan sökning.
"""

from __future__ import annotations

import logging
import threading
from urllib.parse import quote

import requests

from ..allergens import detect_tags
from ..units import parse_pack_grams
from .base import Offer, StoreLocation, StoreUnavailable, TTLCache

log = logging.getLogger(__name__)

CHAINS = {
    "willys": {"name": "Willys", "base": "https://www.willys.se"},
    "hemkop": {"name": "Hemköp", "base": "https://www.hemkop.se"},
}

# Axfoods nutrientTypeCode -> (vår nyckel, enhet vi lagrar i)
_NUTRIENTS = {
    "fett": ("fat", "g"),
    "varav mättat fett": ("saturated_fat", "g"),
    "kolhydrat": ("carbs", "g"),
    "varav sockerarter": ("sugar", "g"),
    "protein": ("protein", "g"),
    "salt": ("salt", "g"),
    "fiber": ("fiber", "g"),
    "kostfiber": ("fiber", "g"),
    "vitamin a": ("vitamin_a", "µg"),
    "vitamin c": ("vitamin_c", "mg"),
    "vitamin d": ("vitamin_d", "µg"),
    "vitamin e": ("vitamin_e", "mg"),
    "vitamin b12": ("vitamin_b12", "µg"),
    "kalcium": ("calcium", "mg"),
    "järn": ("iron", "mg"),
    "magnesium": ("magnesium", "mg"),
    "kalium": ("potassium", "mg"),
    "zink": ("zinc", "mg"),
}
_UNIT_FACTOR = {  # (från, till) -> faktor
    ("gram", "g"): 1,
    ("milligram", "g"): 0.001,
    ("mikrogram", "g"): 1e-6,
    ("gram", "mg"): 1000,
    ("milligram", "mg"): 1,
    ("mikrogram", "mg"): 0.001,
    ("gram", "µg"): 1e6,
    ("milligram", "µg"): 1000,
    ("mikrogram", "µg"): 1,
}


def _num(value) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ".").replace("<", "").replace(">", "").strip())
    except ValueError:
        return None


def parse_nutrition(detail: dict) -> dict[str, float] | None:
    headers = detail.get("nutrientHeaders") or []
    header = next(
        (h for h in headers if str(h.get("nutrientBasisQuantity")) == "100"),
        headers[0] if headers else None,
    )
    if not header:
        return None
    out: dict[str, float] = {}
    kj = None
    for n in header.get("nutrientDetails") or []:
        code = (n.get("nutrientTypeCode") or "").strip().lower()
        value = _num(n.get("quantityContained"))
        unit = (n.get("measurementUnitCode") or "").lower()
        if value is None:
            continue
        if code == "energi":
            if unit == "kilokalori":
                out["calories"] = value
            elif unit == "kilojoule":
                kj = value
            continue
        if code in _NUTRIENTS:
            key, target_unit = _NUTRIENTS[code]
            factor = _UNIT_FACTOR.get((unit, target_unit))
            if factor is not None and key not in out:
                out[key] = round(value * factor, 4)
    if "calories" not in out and kj is not None:
        out["calories"] = round(kj / 4.184, 1)
    return _sanity_check(out) or None


def _sanity_check(n: dict[str, float]) -> dict[str, float]:
    """Leverantörsdata innehåller ibland kJ i kcal-fältet. Rimlighetskontrollera mot makron."""
    kcal = n.get("calories")
    if kcal is None:
        return n
    macros = [n.get("protein"), n.get("carbs"), n.get("fat")]
    if all(m is not None for m in macros):
        from_macros = 4 * macros[0] + 4 * macros[1] + 9 * macros[2] + 2 * (n.get("fiber") or 0)
        if from_macros > 20 and abs(kcal - from_macros) / from_macros > 0.4:
            n["calories"] = round(from_macros, 1)
    elif kcal > 950:  # över rent fett – måste vara kJ
        n["calories"] = round(kcal / 4.184, 1)
    return n


def _promotion_text(result: dict) -> str | None:
    for promo in result.get("potentialPromotions") or []:
        for key in ("conditionLabelFormatted", "conditionLabel", "rewardLabel", "textLabel", "name"):
            if promo.get(key):
                return str(promo[key])[:200]
    if result.get("savingsAmount"):
        return f"Spara {result['savingsAmount']}"
    return None


class AxfoodProvider:
    is_live = True

    def __init__(
        self,
        chain_key: str,
        *,
        timeout: float = 10,
        user_agent: str = "Matplaneraren/2.0",
        cache_ttl: int = 6 * 3600,
        http: requests.Session | None = None,
    ):
        if chain_key not in CHAINS:
            raise ValueError(f"Okänd Axfood-kedja: {chain_key}")
        self.key = chain_key
        self.chain = CHAINS[chain_key]["name"]
        self.base = CHAINS[chain_key]["base"]
        self.timeout = timeout
        self.user_agent = user_agent
        self.cache = TTLCache(cache_ttl)
        self._default_http = http
        self._store_sessions: dict[str, requests.Session] = {}
        self._lock = threading.Lock()

    # ---- HTTP -------------------------------------------------------------
    def _new_session(self) -> requests.Session:
        s = requests.Session()
        s.headers.update({"User-Agent": self.user_agent, "Accept": "application/json"})
        return s

    def _http(self, store_id: str | None) -> requests.Session:
        if not store_id:
            if self._default_http is None:
                self._default_http = self._new_session()
            return self._default_http
        with self._lock:
            session = self._store_sessions.get(store_id)
            if session is None:
                session = self._new_session()
                self._activate_store(session, store_id)
                self._store_sessions[store_id] = session
            return session

    def _activate_store(self, session: requests.Session, store_id: str) -> None:
        try:
            token = session.get(f"{self.base}/axfood/rest/csrf-token", timeout=self.timeout).json()
            resp = session.post(
                f"{self.base}/axfood/rest/v2/store/activate",
                params={"storeId": store_id, "activelySelected": "true"},
                headers={"X-CSRF-Token": str(token)},
                timeout=self.timeout,
            )
            resp.raise_for_status()
        except (requests.RequestException, ValueError) as exc:
            # Utan aktiverad butik får vi kedjans standardpriser – bättre än inget
            log.warning("Kunde inte välja butik %s hos %s: %s", store_id, self.chain, exc)

    def _get_json(self, path: str, params: dict | None = None, store_id: str | None = None):
        try:
            resp = self._http(store_id).get(f"{self.base}{path}", params=params, timeout=self.timeout)
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise StoreUnavailable(f"{self.chain}: {exc}") from exc

    # ---- Publika metoder -----------------------------------------------------
    def search(self, query: str, store_id: str | None = None, limit: int = 8) -> list[Offer]:
        key = ("search", store_id, query.lower().strip(), limit)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        data = self._get_json("/search", {"q": query, "size": limit}, store_id)
        offers = [self._offer_from_result(r, store_id) for r in (data.get("results") or [])]
        offers = [o for o in offers if o.price is not None]
        self.cache.set(key, offers)
        return offers

    def load_details(self, offer: Offer, store_id: str | None = None) -> Offer:
        if offer.details_loaded:
            return offer
        key = ("detail", offer.external_id)
        detail = self.cache.get(key)
        if detail is None:
            detail = self._get_json(f"/axfood/rest/p/{quote(offer.external_id)}", store_id=store_id)
            self.cache.set(key, detail, ttl=7 * 24 * 3600)
        crumbs = detail.get("breadcrumbs") or detail.get("breadCrumbs") or []
        categories = [c.get("name") for c in crumbs if c.get("name") and not c.get("url", "").startswith("/produkt/")]
        product_url = next((c.get("url") for c in crumbs if str(c.get("url", "")).startswith("/produkt/")), None)
        offer.nutrition = parse_nutrition(detail)
        offer.ingredients = (detail.get("ingredients") or "").strip() or None
        offer.category = categories[-1] if categories else offer.category
        offer.ean = detail.get("ean")
        if product_url:
            offer.source_url = f"{self.base}{product_url}"
        offer.allergen_tags = detect_tags(offer.name, offer.ingredients, offer.labels, categories)
        offer.details_loaded = True
        return offer

    def list_stores(self) -> list[StoreLocation]:
        cached = self.cache.get("stores")
        if cached is not None:
            return cached
        data = self._get_json("/axfood/rest/store", {"online": "false"})
        stores = []
        for s in data or []:
            addr = s.get("address") or {}
            if not s.get("storeId") or not addr.get("postalCode"):
                continue
            geo = s.get("geoPoint") or {}
            stores.append(
                StoreLocation(
                    id=str(s["storeId"]),
                    name=s.get("name") or f"{self.chain} {s['storeId']}",
                    chain=self.chain,
                    address=addr.get("line1"),
                    postal_code=addr.get("postalCode"),
                    town=addr.get("town"),
                    latitude=geo.get("latitude"),
                    longitude=geo.get("longitude"),
                )
            )
        self.cache.set("stores", stores, ttl=24 * 3600)
        return stores

    # ---- Tolkning ------------------------------------------------------------
    def _offer_from_result(self, r: dict, store_id: str | None) -> Offer:
        weight = r.get("displayVolume") or None
        name = r.get("name") or ""
        pack_grams = parse_pack_grams(weight, name)
        price = _num(r.get("priceValue"))
        price_unit = (r.get("priceUnit") or "").lower()
        if price is not None and price_unit.endswith("/kg"):
            # Viktvara: priset är per kg, räkna om till pris för ungefärlig förpackning
            avg_kg = _num(r.get("averageWeight"))
            kg = avg_kg or ((pack_grams or 1000) / 1000)
            pack_grams = pack_grams or kg * 1000
            price = round(price * kg, 2)
        image = (r.get("image") or {}).get("url") or (r.get("thumbnail") or {}).get("url")
        return Offer(
            source=self.key,
            external_id=str(r.get("code")),
            name=name,
            brand=r.get("manufacturer") or None,
            weight=weight,
            pack_grams=pack_grams,
            price=price,
            store=self.chain,
            store_id=store_id,
            unit_price=_num(str(r.get("comparePrice") or "").replace("kr", "")),
            unit_price_unit=r.get("comparePriceUnit") or None,
            promotion=_promotion_text(r),
            image_url=image,
            source_url=f"{self.base}/sok?q={quote(name)}",
            labels=list(r.get("labels") or []),
            is_live=True,
            allergen_tags=None,
        )
