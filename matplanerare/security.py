"""Anonym användaridentitet och åtkomstkontroll.

Varje besökare får ett slumpat id i den signerade Flask-sessionen (kan inte
förfalskas utan SECRET_KEY). Allt användarinnehåll filtreras på detta id –
helpers nedan ger 404 för andras data så att id:n inte går att gissa sig till.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from flask import Flask, abort, g, request, session

from .extensions import db
from .models import NutritionPlan, ShoppingItem, ShoppingList, UserSession, utcnow

LEGACY_COOKIE = "matplanerare_session"


def _valid_uuid(value: str | None) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def init_app(app: Flask) -> None:
    @app.before_request
    def _identify() -> None:
        if request.endpoint == "static":
            return
        sid = session.get("uid")
        if not _valid_uuid(sid):
            # Ta över id från gamla osignerade cookien om den finns i databasen,
            # så att befintliga användare behåller sina listor efter uppgraderingen.
            legacy = request.cookies.get(LEGACY_COOKIE)
            if (
                _valid_uuid(legacy)
                and db.session.execute(db.select(UserSession.id).filter_by(session_id=legacy)).first()
            ):
                sid = legacy
            else:
                sid = str(uuid.uuid4())
            session["uid"] = sid
            session.permanent = True
        g.session_id = sid

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        if request.cookies.get(LEGACY_COOKIE):
            response.delete_cookie(LEGACY_COOKIE)
        return response


def current_sid() -> str:
    return g.session_id


def user_settings(create: bool = False) -> UserSession | None:
    row = db.session.execute(db.select(UserSession).filter_by(session_id=current_sid())).scalar_one_or_none()
    if row is None and create:
        row = UserSession(session_id=current_sid())
        db.session.add(row)
    if row is not None and (row.last_active is None or utcnow() - row.last_active > timedelta(hours=1)):
        row.last_active = utcnow()
    return row


def touch_session() -> None:
    """Se till att sessionen finns i databasen (för städning av inaktiva)."""
    user_settings(create=True)


def owned_plan(plan_id: int) -> NutritionPlan:
    plan = db.session.execute(
        db.select(NutritionPlan).filter_by(id=plan_id, session_id=current_sid())
    ).scalar_one_or_none()
    if plan is None:
        abort(404)
    return plan


def owned_list(list_id: int) -> ShoppingList:
    lst = db.session.execute(
        db.select(ShoppingList).filter_by(id=list_id, session_id=current_sid())
    ).scalar_one_or_none()
    if lst is None:
        abort(404)
    return lst


def owned_item(item_id: int) -> ShoppingItem:
    item = db.session.execute(
        db.select(ShoppingItem)
        .join(ShoppingList, ShoppingItem.list_id == ShoppingList.id)
        .where(ShoppingItem.id == item_id, ShoppingList.session_id == current_sid())
    ).scalar_one_or_none()
    if item is None:
        abort(404)
    return item
