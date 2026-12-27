# Architecture map: repair-desk

Tenants of property management companies report repairs by email or through the API. Each company
tracks its work orders, assigns contractors, and stores photos. One Flask app, one PostgreSQL database.

```text
 API client                        Inbound mail sender
     |                                     |
     | HTTP + bearer token                 | HTTP POST, no sign-in check
     v                                     v
+----------------------- one container ------------------------+
|                                                              |
|  gunicorn, 4 workers, each running the Flask app             |
|                                                              |
|  [Auth]  [Work orders]  [Attachments]  [Inbound email]       |
|                                                              |
|  [Escalation loop: background thread started with the app]   |
|                                                              |
|      | SQL                | files               | HTTPS      |
|      v                    v                     |            |
|  [PostgreSQL]        [Upload folder]            |            |
|                                                 |            |
+-------------------------------------------------|------------+
                                                  v
                                       Mail API -> contractor
```

Work orders and the escalation loop call the mail API; only attachments use the upload folder.

## Parts

| Part | What it does | Code |
| - | - | - |
| Container image | installs PostgreSQL and the app together; starts the database, then gunicorn with 4 workers | `Dockerfile:1-7` |
| App factory | builds the Flask app, registers the four route modules, starts the escalation loop | `app/__init__.py:8-14` |
| Configuration | reads the debug flag and database address from the environment, with defaults; the signing secret, upload folder, size limit, and mail address are fixed in code | `app/config.py:3-8` |
| Database access | opens a new connection for every query; there is no pool | `app/db.py:7-14` |
| Login | checks the email and an unsalted SHA-1 password hash, then returns a token; logs the whole request body | `app/auth.py:13-14, 29-36` |
| Token | base64 of user id and company id, not signed; read back as sent | `app/auth.py:17-26` |
| Work order list | returns the caller's company's orders, with one extra query per order for its comments | `app/workorders.py:16-24` |
| Work order search | finds the company's orders by title; the search term is placed directly in the SQL text | `app/workorders.py:27-33` |
| Work order read and update | reads or changes an order by id; needs a token but does not compare the company | `app/workorders.py:36-46` |
| Work order creation | adds an open order with the company's next reference number | `app/workorders.py:49-60` |
| Reference numbers | highest reference of the company plus one, computed by a separate query before the insert | `app/workorders.py:10-13` |
| Photo upload | checks extension and size, then saves under the order's folder with the client's file name; writes no database row | `app/attachments.py:9, 12-21` |
| Photo download | returns the file at the path the caller names, for any token | `app/attachments.py:24-28` |
| Inbound email | public endpoint that turns a message to a company's inbox into an open order; the sender address is stored as the unit | `app/webhooks.py:9-19` |
| Escalation loop | every 5 minutes, emails the contractor of each open order older than 48 hours; does not record that it did | `app/escalation.py:8-14, 17-23` |
| Contractor notifier | looks up the contractor's address and sends the email | `app/notify.py:7-11` |
| Tenancy tables | companies, and the users and contractors that belong to them | `schema.sql:1-5` |
| Work order tables | work orders per company, and their comments; reference has no unique constraint | `schema.sql:6-11` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| App factory | Route modules | registers auth, work orders, attachments, and inbound email | `app/__init__.py:11-12` |
| App factory | Escalation loop | starts it each time the app is created | `app/__init__.py:13` |
| Database access | PostgreSQL | connects with the configured address | `app/db.py:7-8` |
| Login | Database access | reads the user by email | `app/auth.py:33` |
| Work order list | Token | takes the company to filter by from the token | `app/workorders.py:18-20` |
| Work order search | Token | takes the company to filter by from the token | `app/workorders.py:29-33` |
| Work order read and update | Token | requires a token and discards the identity | `app/workorders.py:37-38` |
| Work order creation | Contractor notifier | sends the email inside the request when a contractor is given | `app/workorders.py:58-59` |
| Work order read and update | Database access | changes status and contractor; sends no notification | `app/workorders.py:39-43` |
| Inbound email | Reference numbers | takes the next reference, then inserts the order | `app/webhooks.py:16-18` |
| Photo upload | Upload folder | writes the file to local disk | `app/attachments.py:19-20` |
| Photo download | Upload folder | reads the file from local disk | `app/attachments.py:27-28` |
| Escalation loop | Database access | reads all open orders, then checks the age of each with its own query | `app/escalation.py:9-12` |
| Escalation loop | Contractor notifier | notifies for each late order that has a contractor | `app/escalation.py:13-14` |
| Contractor notifier | Mail API | posts recipient and subject, with the signing secret as bearer token and no timeout | `app/notify.py:9-11` |

## Not verified

- Each of the 4 gunicorn workers creates its own app, so 4 escalation loops run and a late order's
  contractor gets about 4 emails every 5 minutes (inferred; not run).
- The database and photos live inside the container unless a volume is mounted. The run command in the
  README mounts none, so replacing the container would lose both (inferred).
- Nothing in the repository creates the database or its user, or applies the schema; this is done by
  hand or elsewhere (inferred).
- No code here writes comments, users, companies, or contractors; they are added some other way
  (inferred).
- Which service posts to the inbound email endpoint, and whether a proxy with TLS or access rules sits in
  front of the app, is unknown.
