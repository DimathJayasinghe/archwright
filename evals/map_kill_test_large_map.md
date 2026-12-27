# Architecture map: Healthchecks, from ping to alert

Scope: only the path from an incoming ping to the alert that reaches a user. The web dashboard,
sign-in, billing, periodic reports, and reminders are not in this map. Each part and connection
cites the code it comes from.

```text
 job or service                 mail
      | HTTP                      | SMTP
      v                           v
  ping view                 mail listener (smtpd)
        \                        /
         v                      v
              check state ----------> stored pings, large bodies in object storage
                  |
                  v
  database <--- flip rows <--- alert sender (finds overdue checks)
                                   |
                                   v
              worker threads --> channels --> integrations --> SMTP and other services
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Ping HTTP routes | accept `/ping/<code>` and `/ping/<ping key>/<slug>` | `hc/api/urls.py:75-78` |
| Ping view | reads the request and applies the check's filters | `hc/api/views.py:196-261` |
| Mail listener (`smtpd`) | a separate process that turns an email into a ping | `hc/api/management/commands/smtpd.py:49-102` |
| Check state | `Check.ping` updates the status and stores the ping | `hc/api/models.py:493-573` |
| Flip | one row per status change; it is also the queue of alerts to send | `hc/api/models.py:652-672` |
| Alert sender (`sendalerts`) | a separate process | `hc/api/management/commands/sendalerts.py:184-215` |
| Channel | one alert destination and its delivery record | `hc/api/models.py:1175-1210` |
| Email integration | builds the alert email | `hc/integrations/email/transport.py:64-112` |
| Email sending | SMTP | `hc/lib/emails.py:74-108` |
| Object storage | large ping bodies, when configured | `hc/lib/s3.py:103-112` |
| Database | SQLite by default, PostgreSQL or MySQL by setting | `hc/settings.py:208-260` |
| Start script | web server and background processes in one container | `docker/run.sh:17-27` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| HTTP client | Ping view | sends a ping over HTTP | `hc/api/urls.py:75-78` |
| Ping view | Check state | records every ping | `hc/api/views.py:255` |
| Mail listener | Check state | records an email as a ping, calling it in the same process | `hc/api/management/commands/smtpd.py:91-99` |
| Check state | Database | updates the check while holding a row lock | `hc/api/models.py:508-545` |
| Check state | Database | stores the ping | `hc/api/models.py:547-564` |
| Check state | Object storage | bodies over 100 bytes go here when a bucket is set | `hc/api/models.py:558-569` |
| Check state | Flip | a ping that changes the status writes a flip | `hc/api/models.py:536-539` |
| Alert sender | Database | in a loop, marks overdue checks down and writes a flip; pauses 2 seconds when there is nothing to do | `hc/api/management/commands/sendalerts.py:123-177, hc/api/management/commands/sendalerts.py:201-213` |
| Alert sender | Flip | claims a flip with a conditional update, so two senders do not both send it | `hc/api/management/commands/sendalerts.py:105-116` |
| Alert sender | Worker threads | each claimed flip runs in a thread pool | `hc/api/management/commands/sendalerts.py:119, hc/api/management/commands/sendalerts.py:194-195` |
| Worker | Channel | notifies each channel of the check, one after another | `hc/api/management/commands/sendalerts.py:35-43` |
| Channel | Database | writes a delivery record before sending and the result after | `hc/api/models.py:1179-1208` |
| Channel | Integration | loads the integration for its kind and calls it | `hc/api/models.py:1162-1173, hc/api/models.py:1196` |
| Email integration | Email sending | hands over the alert | `hc/integrations/email/transport.py:111` |
| Email sending | SMTP server | sends in the worker thread, with up to three tries | `hc/lib/emails.py:22-35, hc/lib/emails.py:105-108` |
| Start script | Alert sender | starts it with the web server | `docker/run.sh:18` |
| Start script | Mail listener | starts it only when `SMTPD_PORT` is set | `docker/run.sh:22-24` |
