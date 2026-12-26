from flask import Flask

from . import attachments, auth, webhooks, workorders
from .config import DEBUG
from .escalation import start_escalation_loop


def create_app():
    app = Flask(__name__)
    app.debug = DEBUG
    for module in (auth, workorders, attachments, webhooks):
        app.register_blueprint(module.bp)
    start_escalation_loop()
    return app
