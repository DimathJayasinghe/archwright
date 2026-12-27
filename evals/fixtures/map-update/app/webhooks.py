import requests
from flask import Blueprint, request

from .config import CHAT_HOOK_URL
from .db import query
from .references import next_reference

bp = Blueprint("webhooks", __name__)


@bp.post("/inbound-email")
def inbound_email():
    message = request.get_json()
    company = query("SELECT id FROM companies WHERE inbox = %s", (message["to"],))
    if not company:
        return "", 204
    company_id = company[0]["id"]
    query("INSERT INTO work_orders (company_id, reference, title, unit, status) "
          "VALUES (%s, %s, %s, %s, 'open')",
          (company_id, next_reference(company_id), message["subject"][:200], message["from"]))
    requests.post(CHAT_HOOK_URL, json={"text": f"New repair request for company {company_id}"}, timeout=5)
    return "", 204
