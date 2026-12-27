"""One HTTPS worker per company. No Basic authentication or development routes."""

import hashlib
import json
import os
import secrets
import time
from datetime import timedelta

from authlib.integrations.flask_client import OAuth
from flask import Flask, abort, jsonify, redirect, request, session

import app
import feed
import storage
from access import COMPANY, DIRECTORY, ROLES

ORIGIN = "https://localhost:8443"


def config():
    path = DIRECTORY / "oidc.json"
    if (
        not COMPANY
        or not os.getenv("FLOW_FEED")
        or not storage.enabled(app.DB)
        or path.is_symlink()
        or path.stat().st_mode & 0o077
    ):
        raise ValueError("A private managed company profile is required")
    cfg = json.loads(path.read_text())
    if (
        cfg["company"] != COMPANY
        or not cfg["issuer"].startswith("https://")
        or not set(cfg["roles"].values()) <= set(ROLES)
    ):
        raise ValueError("Invalid issuer, company or roles")
    return cfg


def create():
    cfg = config()
    app.DB = DIRECTORY / "odoo.db"
    app.refresh_workspace("odoo")
    web = Flask(__name__, static_folder=None)
    web.config.update(
        SECRET_KEY=secrets.token_hex(32),
        SESSION_COOKIE_NAME="__Host-flow",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=65536,
    )
    client = OAuth(web).register(
        "identity",
        client_id=cfg["client_id"],
        client_secret=cfg["client_secret"],
        server_metadata_url=cfg["issuer"] + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email", "code_challenge_method": "S256"},
    )
    sessions = {}

    @web.before_request
    def guard():
        if request.host_url.rstrip("/") != ORIGIN or (
            request.method == "POST" and request.headers.get("Origin") != ORIGIN
        ):
            abort(403)

    @web.after_request
    def protect(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "same-origin",
            }
        )
        return response

    @web.get("/callback")
    def callback():
        try:
            token = client.authorize_access_token(leeway=10)
            claims = token["userinfo"]
            if (
                claims["iss"] != cfg["issuer"]
                or claims.get("email_verified") is not True
                or not claims["sub"]
                or claims["email"] not in config()["roles"]
            ):
                abort(403)
            actor = (
                "oidc-"
                + hashlib.sha256(
                    (claims["iss"] + "\0" + claims["sub"]).encode()
                ).hexdigest()
            )
            expiry = min(time.time() + 900, claims["exp"])
        except Exception:
            session.clear()
            abort(403)
        session.clear()
        session.permanent = True
        for key, entry in list(sessions.items()):
            if entry[2] <= time.time():
                sessions.pop(key, None)
        session["sid"] = secrets.token_urlsafe(32)
        sessions[session["sid"]] = (actor, claims["email"], expiry)
        return redirect("/")

    @web.post("/logout")
    def logout():
        sessions.pop(session.get("sid"), None)
        session.clear()
        return 'FinanceFlow session closed. Close the identity provider session separately. <a href="/">Sign in</a>'

    @web.get("/")
    @web.route("/cases", methods=["GET", "POST"])
    @web.route("/cases/odoo", methods=["GET", "POST"])
    @web.post("/agent/odoo")
    def dashboard():
        identity = sessions.get(session.get("sid"))
        if not identity or identity[2] <= time.time():
            if request.path != "/":
                abort(401)
            session.clear()
            return client.authorize_redirect(ORIGIN + "/callback")
        actor, email, _ = identity
        current = config()
        role = current["roles"].get(email)
        if (
            not role
            or current["issuer"] != cfg["issuer"]
            or role != cfg["roles"].get(email)
        ):
            sessions.pop(session.get("sid"), None)
            abort(403)
        if request.path == "/":
            return (app.ROOT / "index.html").read_bytes()
        post = request.method == "POST"
        data = request.get_json() if post else {}
        if post and (
            not isinstance(data, dict)
            or not isinstance(data.get("action"), str)
            or data["action"] not in ROLES[role]
        ):
            abort(403)
        try:
            if post:
                feed.load()
            if request.path == "/agent/odoo":
                if not app.slots.acquire(False):
                    return jsonify(error="Busy"), 429
                try:
                    return jsonify(app.agent_request("odoo", data, actor))
                finally:
                    app.slots.release()
            with app.lock:
                if data.get("action") in ("submit", "approve"):
                    app.refresh_workspace("odoo")
                result = app.payload("odoo", data, actor, role)
                return jsonify(dict(result, managed=True, account=email))
        except app.assistant.PlanError:
            return jsonify(error="Check the investigation scope and try again."), 409
        except (ValueError, TypeError, KeyError, OSError):
            return jsonify(error="Check the feed and refresh the invoice."), 409

    return web
