import base64
import hashlib
import logging

from flask import Blueprint, abort, jsonify, request

from .db import query

bp = Blueprint("auth", __name__)
log = logging.getLogger("repair")


def hash_password(password):
    return hashlib.sha1(password.encode()).hexdigest()


def make_token(user):
    return base64.urlsafe_b64encode(f"{user['id']}.{user['company_id']}".encode()).decode()


def current_user():
    """Read the signed-in user from the Authorization header."""

    token = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not token:
        abort(401)
    user_id, company_id = base64.urlsafe_b64decode(token).decode().split(".")
    return {"id": int(user_id), "company_id": int(company_id)}


@bp.post("/login")
def login():
    body = request.get_json()
    log.info("login attempt %s", body)
    matches = query("SELECT id, company_id, password_hash FROM users WHERE email = %s",
                    (body["email"],))

    if not matches or matches[0]["password_hash"] != hash_password(body["password"]):
        abort(401)

    return jsonify(token=make_token(matches[0]))
