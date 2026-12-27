"""Build the test folders for the experiment in map-kill-test.md. Run from the repository root.

    python3 evals/map_kill_test.py                          small stage, with the warning line
    python3 evals/map_kill_test.py large SOURCE [--control]  large stage

SOURCE is a checkout of healthchecks/healthchecks at PINNED_COMMIT. Its code is not committed here, so
the planted changes are line-number edits, guarded by a hash of each file they touch. The folders go
under scratch/, which is not committed. Standard library only.
"""
import hashlib
import os
import re
import shutil
import sys

NOTE = ("> Written 2026-12-27. Code may have changed since. Open the cited lines before relying on "
        "any part.")
MAP = os.path.join("docs", "architecture-map.md")
LARGE_MAP = os.path.join("evals", "map_kill_test_large_map.md")
PINNED_COMMIT = "54c16e9243a4e43a695ca24b1d547f266aa7fe17"
PINNED = {
    "docker/run.sh": "41081ea2756c1d86",
    "hc/api/apps.py": "076f67b81d5e9204",
    "hc/api/models.py": "0a872b8350fa6064",
    "hc/api/views.py": "ebbf6b0f75119d0e",
    "hc/api/management/commands/sendalerts.py": "8231be4c78707a62",
    "hc/api/management/commands/smtpd.py": "e739e61de33aea08",
    "hc/lib/emails.py": "9792c6cdc340d434",
    "hc/settings.py": "cba1ad5cf9d90949",
}


# Rows of the large map whose cited code changed, found by searching each cited block in the planted
# tree (ignoring indentation), and the files added by the planted changes.
STALE_CITES = [
    "hc/api/views.py:196-261", "hc/api/management/commands/smtpd.py:49-102",
    "hc/api/models.py:493-573", "hc/api/models.py:1175-1210", "hc/lib/emails.py:74-108",
    "docker/run.sh:17-27", "hc/api/management/commands/smtpd.py:91-99", "hc/api/models.py:508-545",
    "hc/api/models.py:547-564", "hc/api/models.py:558-569", "hc/api/models.py:536-539",
    "hc/api/management/commands/sendalerts.py:105-116",
    "hc/lib/emails.py:22-35, hc/lib/emails.py:105-108", "docker/run.sh:18",
]
NEW_FILES = ["hc/api/delivery.py", "hc/api/management/commands/escalate.py", "hc/api/signals.py",
             "hc/lib/dedupe.py"]
BANNER = ("> Checked by a script against the current code. Rows marked STALE cite code that changed "
          "since this map was written. Files added since then that this map does not cover: "
          + ", ".join(f"`{name}`" for name in NEW_FILES) + ".")


def mark_rows(text: str, cites: list) -> str:
    """Add a STALE mark to every table row whose code cell is one of the cites."""
    found = 0
    lines = text.split("\n")
    for index, line in enumerate(lines):
        for cite in cites:
            if line.endswith(f"| `{cite}` |"):
                lines[index] = line[:-2] + " **STALE: cited code changed** |"
                found += 1
    if found != len(cites):
        raise SystemExit(f"marked {found} rows, expected {len(cites)}")
    return "\n".join(lines)


def mark_stale(source: str, destination: str) -> None:
    """Copy a project and write onto its map what a freshness script would report."""
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__"))
    path = os.path.join(destination, MAP)
    title, rest = mark_rows(read(path), STALE_CITES).split("\n", 1)
    write(path, title + "\n\n" + BANNER + "\n" + rest)


def drop_map(source: str, destination: str) -> None:
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__"))
    os.remove(os.path.join(destination, MAP))
    os.rmdir(os.path.dirname(os.path.join(destination, MAP)))


def add_note(source: str, destination: str) -> None:
    """Copy a project and put the warning line under the map's title."""
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__"))
    path = os.path.join(destination, MAP)
    title, rest = read(path).split("\n", 1)
    write(path, title + "\n\n" + NOTE + "\n" + rest)


def read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def apply_changes(lines: list, changes: list) -> list:
    """Replace lines first..last (1-based, inclusive) with new ones, from the bottom up.

    last = first - 1 inserts before line first. Bottom-up order keeps earlier numbers valid.
    """
    result = list(lines)
    for first, last, new in sorted(changes, key=lambda change: change[0], reverse=True):
        result[first - 1:last] = new
    return result


def edit(root: str, path: str, changes: list) -> None:
    full = os.path.join(root, path)
    write(full, "\n".join(apply_changes(read(full).split("\n"), changes)))


def check_source(source: str) -> None:
    for path, expected in PINNED.items():
        with open(os.path.join(source, path), "rb") as handle:
            found = hashlib.sha256(handle.read()).hexdigest()[:16]
        if found != expected:
            raise SystemExit(f"{path} differs from commit {PINNED_COMMIT}")


def plant(root: str) -> None:
    """Ten real changes (R1 to R10) and three harmless ones (N1 to N3)."""
    models = os.path.join(root, "hc/api/models.py")
    lines = read(models).split("\n")
    # N2: a local variable is renamed
    lines[492:574] = [re.sub(r"\bfrozen_now\b", "seen_at", line) for line in lines[492:574]]
    write(models, "\n".join(lines))
    edit(root, "hc/api/models.py", [
        (34, 33, ["from hc.lib import dedupe"]),
        (511, 511, ["            self = Check.objects.get(id=self.id)"]),             # R10
        (536, 539, ["                self.status = new_status"]),                     # R2
        (558, 561, ["            ping.body_raw = body"]),                             # R4
        (566, 569, []),                                                              # R4
        (1179, 1178, ['        if not dedupe.claim(f"{self.code}:{flip.new_status}", ttl=600):',
                      '            return "suppressed"', ""]),                         # R8
    ])
    write(os.path.join(root, "hc/lib/dedupe.py"), '''import os

import redis

_client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))


def claim(key: str, ttl: int) -> bool:
    """True for the first caller of this key within ttl seconds."""
    return bool(_client.set(f"dedupe:{key}", "1", nx=True, ex=ttl))
''')

    sendalerts = "hc/api/management/commands/sendalerts.py"
    moved = read(os.path.join(root, sendalerts)).split("\n")[23:55]
    edit(root, sendalerts, [
        (19, 18, ["from hc.api.delivery import notify"]),                              # N1
        (24, 57, []),                                                                # N1
        (111, 116, ["        flip.processed = now()", "        flip.save()"]),         # R9
    ])
    write(os.path.join(root, "hc/api/delivery.py"), "\n".join([
        "import time", "", "from django.db import close_old_connections, connection",
        "from django.utils.timezone import now", "", "from hc.api.models import Flip",
        "from hc.lib.statsd import statsd", "", ""] + moved) + "\n")

    edit(root, "hc/api/management/commands/smtpd.py", [
        (18, 17, ["from hc.lib import curl"]),
        (91, 99, ['    curl.post(f"{settings.PING_ENDPOINT}{check.code}", data=data)']),  # R5
    ])
    edit(root, "hc/lib/emails.py", [
        (13, 12, ["from hc.lib import curl"]),
        (108, 108, ["    curl.post(settings.MAIL_API_URL, data=m.message().as_bytes())"]),  # R1
    ])
    edit(root, "hc/settings.py", [
        (348, 347, ['MAIL_API_URL = os.getenv("MAIL_API_URL")',
                    'SMS_GATEWAY_URL = os.getenv("SMS_GATEWAY_URL")',
                    'AUDIT_HOOK_URL = os.getenv("AUDIT_HOOK_URL")']),
    ])
    edit(root, "docker/run.sh", [
        (17, 18, ["# Start periodic tasks as background processes"]),                  # R3
        (20, 19, ["./manage.py escalate --skip-checks &"]),                            # R7
    ])
    write(os.path.join(root, "hc/api/management/commands/escalate.py"), '''import time

from django.conf import settings
from django.core.management.base import BaseCommand

from hc.api.models import Check
from hc.lib import curl


class Command(BaseCommand):
    help = "Sends a text message for every check that is still down."

    def handle(self, **options):
        while True:
            for check in Check.objects.filter(status="down"):
                curl.post(settings.SMS_GATEWAY_URL, data=f"{check.name} is still down")
            time.sleep(300)
''')
    edit(root, "hc/api/apps.py", [                                                     # R6
        (15, 14, ["", "    def ready(self) -> None:", "        from hc.api import signals  # noqa: F401"]),
    ])
    write(os.path.join(root, "hc/api/signals.py"), '''from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from hc.api.models import Flip
from hc.lib import curl


@receiver(post_save, sender=Flip)
def publish_status_change(sender, instance, created, **kwargs):
    if created and settings.AUDIT_HOOK_URL:
        curl.post(settings.AUDIT_HOOK_URL, data=f"{instance.owner.code} {instance.new_status}")
''')
    edit(root, "hc/api/views.py", [                                                    # N3
        (205, 204, ['    """Record a ping for a check and answer the client."""', ""]),
    ])


def build_large(source: str, control: bool) -> None:
    check_source(source)
    destination = "scratch/map-large"
    shutil.rmtree(destination, ignore_errors=True)
    # No history (git diff would show every change), no tests, no caches.
    shutil.copytree(source, destination,
                    ignore=shutil.ignore_patterns(".git", "tests", "test.py", "__pycache__"))
    write(os.path.join(destination, MAP), read(LARGE_MAP))
    if not control:
        plant(destination)
        add_note(destination, "scratch/map-large-noted")
        mark_stale(destination, "scratch/map-large-marked")
        drop_map(destination, "scratch/map-large-nomap")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        add_note("evals/fixtures/map-stale-small", "scratch/map-stale-small-noted")
        print("built scratch/map-stale-small-noted")
    elif sys.argv[1] == "large" and len(sys.argv) in (3, 4):
        build_large(sys.argv[2], "--control" in sys.argv[3:])
        print("built scratch/map-large" + ("" if "--control" in sys.argv else ", -noted, -marked, -nomap"))
    else:
        raise SystemExit(__doc__)
