"""Sparar butikserbjudanden som produkter/priser i databasen (upsert)."""

from __future__ import annotations

from ..extensions import db
from ..models import Nutrition, Price, Product, utcnow
from .stores import Offer


def upsert_offer(offer: Offer) -> Product:
    product = db.session.execute(
        db.select(Product).filter_by(source=offer.source, external_id=offer.external_id)
    ).scalar_one_or_none()
    if product is None:
        product = Product(source=offer.source, external_id=offer.external_id, name=offer.name)
        db.session.add(product)

    product.name = offer.name
    product.brand = offer.brand or product.brand
    product.weight = offer.weight or product.weight
    product.category = offer.category or product.category
    product.image_url = offer.image_url or product.image_url
    product.source_url = offer.source_url or product.source_url
    product.ean = offer.ean or product.ean
    if offer.ingredients:
        product.ingredients = offer.ingredients
    if offer.allergen_tags is not None:
        product.allergen_tags = list(offer.allergen_tags)

    if offer.nutrition:
        if product.nutrition is None:
            product.nutrition = Nutrition()
        product.nutrition.update_from(offer.nutrition)

    if offer.is_live and offer.price is not None:
        _set_price(product, offer.store, offer.store_id, offer.price, offer, is_live=True)
    for chain, price in (offer.prices_by_store or {}).items():
        _set_price(product, chain, None, price, None, is_live=False)
    if not offer.is_live and offer.price is not None and offer.store not in (offer.prices_by_store or {}):
        # uppskattat pris för en kedja som saknas i katalogen
        _set_price(product, offer.store, None, offer.price, None, is_live=False)

    db.session.flush()
    return product


def _set_price(product: Product, store: str, store_id: str | None, value: float, offer: Offer | None, is_live: bool):
    price = next((p for p in product.prices if p.store == store and p.store_id == store_id), None)
    if price is None:
        price = Price(store=store, store_id=store_id, price=value)
        product.prices.append(price)
    price.price = float(value)
    price.is_live = is_live
    price.updated_at = utcnow()
    if offer is not None:
        price.unit_price = offer.unit_price
        price.unit_price_unit = offer.unit_price_unit
        price.promotion = offer.promotion
        price.on_sale = bool(offer.promotion)
