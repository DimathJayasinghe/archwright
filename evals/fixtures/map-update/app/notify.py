from .db import query


def notify_contractor(contractor_id, reference):
    contractor = query("SELECT email FROM contractors WHERE id = %s", (contractor_id,))[0]
    query("INSERT INTO outbox (recipient, subject) VALUES (%s, %s)",
          (contractor["email"], f"Work order {reference}"))
