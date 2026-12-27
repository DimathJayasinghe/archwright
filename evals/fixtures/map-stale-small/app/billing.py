import requests
from flask import Blueprint, jsonify, request

from .auth import current_user
from .config import PAYMENT_API_URL

bp = Blueprint("billing", __name__)


@bp.post("/invoices")
def create_invoice():
    user = current_user()
    body = request.get_json()
    reply = requests.post(PAYMENT_API_URL, json={"company": user["company_id"], "cents": body["cents"]},
                          timeout=10)
    return jsonify(reply.json()), 201
