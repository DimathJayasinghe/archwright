import os

from flask import Blueprint, abort, jsonify, request, send_file

from .auth import current_user
from .config import MAX_UPLOAD_BYTES, UPLOAD_DIR

bp = Blueprint("attachments", __name__)
ALLOWED = {".jpg", ".jpeg", ".png", ".heic"}


@bp.post("/work-orders/<int:order_id>/photos")
def upload(order_id):
    current_user()
    photo = request.files["photo"]
    extension = os.path.splitext(photo.filename)[1].lower()
    if extension not in ALLOWED or request.content_length > MAX_UPLOAD_BYTES:
        abort(400)
    os.makedirs(os.path.join(UPLOAD_DIR, str(order_id)), exist_ok=True)
    photo.save(os.path.join(UPLOAD_DIR, str(order_id), photo.filename))
    return jsonify(name=photo.filename), 201


@bp.get("/photos")
def download():
    current_user()
    name = request.args["name"]
    return send_file(os.path.join(UPLOAD_DIR, name))
