"""Aplicación Flask: API JSON (/api) y vistas Jinja de prueba."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_cors import CORS

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

from routes.api import bp_api  # noqa: E402
from routes.vistas import bp_vistas  # noqa: E402


def create_app(config: dict | None = None) -> Flask:
    """Crea la aplicación con blueprints, CORS, sesión y manejo de errores."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "steamrec-clave-de-desarrollo"),
        CSRF_ENABLED=os.getenv("CSRF_ENABLED", "1") == "1",
    )
    if config:
        app.config.update(config)

    app.json.sort_keys = False

    origenes = [
        origen.strip()
        for origen in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
        if origen.strip()
    ]
    CORS(app, resources={r"/api/*": {"origins": origenes}})

    app.register_blueprint(bp_api)
    app.register_blueprint(bp_vistas)

    @app.errorhandler(404)
    def _no_encontrado(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Recurso no encontrado."}), 404
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def _error_interno(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Error interno del servidor."}), 500
        return render_template("500.html"), 500

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "1") == "1",
    )
