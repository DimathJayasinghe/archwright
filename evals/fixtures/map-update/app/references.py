from .db import query


def next_reference(company_id):
    rows = query("SELECT COALESCE(MAX(reference), 1000) AS last FROM work_orders WHERE company_id = %s",
                 (company_id,))
    return rows[0]["last"] + 1
