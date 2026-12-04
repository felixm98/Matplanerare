"""Matplaneraren – planera mat efter näringsbehov och skapa inköpslistor."""

from __future__ import annotations

import logging
import os
import secrets
from datetime import timedelta
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException

from .config import Config


def create_app(config_object: type[Config] | None = None) -> Flask:
    load_dotenv()
    app = Flask(__name__)
    app.config.from_object(config_object or Config)
    app.permanent_session_lifetime = timedelta(seconds=app.config["PERMANENT_SESSION_LIFETIME"])

    logging.basicConfig(
        level=app.config.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if app.debug and "SESSION_COOKIE_SECURE" not in os.environ:
        app.config["SESSION_COOKIE_SECURE"] = False  # lokal utveckling över http

    if not app.config.get("SECRET_KEY"):
        if app.debug or app.testing:
            app.config["SECRET_KEY"] = secrets.token_hex(32)
            app.logger.warning("SECRET_KEY saknas – använder en tillfällig nyckel (sessioner överlever inte omstart).")
        else:
            raise RuntimeError("SECRET_KEY måste sättas som miljövariabel i produktion.")

    from . import (
        models,  # noqa: F401 – registrera modeller
        security,
    )
    from .extensions import csrf, db, limiter, migrate

    db.init_app(app)
    migrate.init_app(app, db, directory=str(Path(__file__).resolve().parent.parent / "migrations"))
    csrf.init_app(app)
    limiter.init_app(app)
    security.init_app(app)

    from .blueprints.api import bp as api_bp
    from .blueprints.pages import bp as pages_bp

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)

    @app.get("/healthz")
    def healthz():
        db.session.execute(db.text("SELECT 1"))
        return {"status": "ok"}

    _register_errors(app)
    _register_cli(app)
    return app


def _wants_json() -> bool:
    return request.path.startswith("/api/")


def _register_errors(app: Flask) -> None:
    messages = {
        400: "Felaktig förfrågan.",
        404: "Hittades inte.",
        405: "Metoden stöds inte.",
        413: "För stor förfrågan.",
        429: "För många förfrågningar – vänta en stund och försök igen.",
    }

    @app.errorhandler(CSRFError)
    def _csrf(exc):
        if _wants_json():
            return jsonify({"error": "Sessionen har gått ut. Ladda om sidan och försök igen."}), 400
        return render_template("error.html", code=400, message="Sessionen har gått ut. Ladda om sidan."), 400

    @app.errorhandler(HTTPException)
    def _http(exc: HTTPException):
        msg = messages.get(exc.code or 500, exc.description)
        if _wants_json():
            return jsonify({"error": msg}), exc.code
        return render_template("error.html", code=exc.code, message=msg), exc.code

    @app.errorhandler(Exception)
    def _unhandled(exc: Exception):
        from .extensions import db

        db.session.rollback()
        app.logger.exception("Oväntat fel på %s", request.path)
        msg = "Ett oväntat fel inträffade. Försök igen."
        if _wants_json():
            return jsonify({"error": msg}), 500
        return render_template("error.html", code=500, message=msg), 500


def _register_cli(app: Flask) -> None:
    @app.cli.command("cleanup")
    @click.option("--days", default=365, show_default=True, help="Ta bort data för sessioner inaktiva så här länge.")
    def cleanup(days: int) -> None:
        """Rensa gamla anonyma sessioner, deras listor/planer och gamla jobb."""
        from .extensions import db
        from .models import GenerationJob, NutritionPlan, ShoppingList, UserSession, utcnow

        cutoff = utcnow() - timedelta(days=days)
        stale = [
            s.session_id
            for s in db.session.execute(db.select(UserSession).where(UserSession.last_active < cutoff)).scalars()
        ]
        removed = 0
        for model in (ShoppingList, NutritionPlan):
            for row in db.session.execute(db.select(model).where(model.session_id.in_(stale))).scalars():
                db.session.delete(row)
                removed += 1
        db.session.execute(db.delete(UserSession).where(UserSession.session_id.in_(stale)))
        db.session.execute(db.delete(GenerationJob).where(GenerationJob.created_at < utcnow() - timedelta(days=7)))
        db.session.commit()
        click.echo(f"Tog bort {len(stale)} sessioner och {removed} listor/planer.")
