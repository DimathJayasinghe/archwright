import os

import boto3
from flask import Blueprint, abort, jsonify, redirect, request

from .auth import current_user
from .config import MAX_UPLOAD_BYTES, PHOTO_BUCKET

bp = Blueprint("attachments", __name__)
ALLOWED = {".jpg", ".jpeg", ".png", ".heic"}


@bp.post("/work-orders/<int:order_id>/photos")
def upload(order_id):
    current_user()
    photo = request.files["photo"]
    extension = os.path.splitext(photo.filename)[1].lower()
    if extension not in ALLOWED or request.content_length > MAX_UPLOAD_BYTES:
        abort(400)
    boto3.client("s3").upload_fileobj(photo, PHOTO_BUCKET, f"{order_id}/{photo.filename}")
    return jsonify(name=photo.filename), 201


@bp.get("/photos")
def download():
    current_user()
    name = request.args["name"]
    return redirect(boto3.client("s3").generate_presigned_url(
        "get_object", Params={"Bucket": PHOTO_BUCKET, "Key": name}, ExpiresIn=300))
