import threading
import time

from .db import query
from .notify import notify_contractor


def escalate_overdue():
    orders = query("SELECT * FROM work_orders WHERE status = 'open'")
    for order in orders:
        age = query("SELECT now() - created_at > interval '48 hours' AS late FROM work_orders "
                    "WHERE id = %s", (order["id"],))
        if age[0]["late"] and order["contractor_id"]:
            notify_contractor(order["contractor_id"], order["reference"])


def start_escalation_loop():
    def loop():
        while True:
            escalate_overdue()
            time.sleep(300)

    threading.Thread(target=loop, daemon=True).start()
