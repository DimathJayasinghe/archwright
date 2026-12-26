import requests

from .config import MAIL_API_URL, SIGNING_SECRET
from .db import query


def notify_contractor(contractor_id, reference):
    contractor = query("SELECT email FROM contractors WHERE id = %s", (contractor_id,))[0]
    requests.post(MAIL_API_URL,
                  json={"to": contractor["email"], "subject": f"Work order {reference}"},
                  headers={"Authorization": f"Bearer {SIGNING_SECRET}"})
