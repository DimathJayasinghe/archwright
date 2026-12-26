from flask import Blueprint, abort, jsonify, request

from .auth import current_user
from .db import query
from .notify import notify_contractor

bp = Blueprint("workorders", __name__)


def next_reference(company_id):
    rows = query("SELECT COALESCE(MAX(reference), 1000) AS last FROM work_orders WHERE company_id = %s",
                 (company_id,))
    return rows[0]["last"] + 1


@bp.get("/work-orders")
def list_orders():
    user = current_user()
    orders = query("SELECT * FROM work_orders WHERE company_id = %s ORDER BY created_at DESC",
                   (user["company_id"],))
    for order in orders:
        order["comments"] = query("SELECT author_id, body FROM comments WHERE work_order_id = %s",
                                  (order["id"],))
    return jsonify(orders)


@bp.get("/work-orders/search")
def search_orders():
    user = current_user()
    term = request.args.get("q", "")
    return jsonify(query(
        f"SELECT id, reference, title FROM work_orders WHERE company_id = {user['company_id']} "
        f"AND title ILIKE '%%{term}%%'"))


@bp.route("/work-orders/<int:order_id>", methods=["GET", "PATCH"])
def one_order(order_id):
    current_user()
    if request.method == "PATCH":
        body = request.get_json()
        query("UPDATE work_orders SET status = %s, contractor_id = %s WHERE id = %s",
              (body.get("status"), body.get("contractor_id"), order_id))
    rows = query("SELECT * FROM work_orders WHERE id = %s", (order_id,))
    if not rows:
        abort(404)
    return jsonify(rows[0])


@bp.post("/work-orders")
def create_order():
    user = current_user()
    body = request.get_json()
    rows = query(
        "INSERT INTO work_orders (company_id, reference, title, unit, contractor_id, status) "
        "VALUES (%s, %s, %s, %s, %s, 'open') RETURNING id, reference",
        (user["company_id"], next_reference(user["company_id"]), body["title"], body["unit"],
         body.get("contractor_id")))
    if body.get("contractor_id"):
        notify_contractor(body["contractor_id"], rows[0]["reference"])
    return jsonify(rows[0]), 201
