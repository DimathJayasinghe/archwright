from flask import Flask

from . import attachments, auth, billing, webhooks, workorders
from .config import DEBUG


def create_app():
    app = Flask(__name__)
    app.debug = DEBUG
    for module in (auth, workorders, attachments, webhooks, billing):
        app.register_blueprint(module.bp)
    return app
