# SPDX-License-Identifier: EUPL-1.2
"""``manage.py potj_hubs_check``: check municipality lists without applying
them, for CI::

    manage.py potj_hubs_check municipalities.yaml [more.yaml ...]
    manage.py potj_hubs_check < municipalities.yaml

Without a file, or with ``-``, the list is read from standard input. Applies
the checks ``potj_hubs_sync`` applies before it changes anything
(``potj.hubs.read_hub_list``). Needs no database and no ``KIK_TENANCY``.
Exits 1 when a list has a problem, naming every problem it found.
"""

import sys
from typing import ClassVar

from django.core.management.base import BaseCommand, CommandError

STDIN = "-"


class Command(BaseCommand):
    help = "Check municipality lists (YAML) without applying them."
    requires_system_checks: ClassVar[list] = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument(
            "files",
            nargs="*",
            metavar="FILE",
            help="A municipality list (YAML); - or none: standard input.",
        )

    def handle(self, *args, **options):
        from potj import hubs

        failed = False
        for name in options["files"] or [STDIN]:
            label = "<stdin>" if name == STDIN else name
            try:
                if name == STDIN:
                    text = sys.stdin.read()
                else:
                    with open(name, encoding="utf-8") as file:
                        text = file.read()
                found = hubs.read_hub_list(text)
            except OSError as exc:
                self.stderr.write(f"{label}: cannot read: {exc.strerror or exc}")
                failed = True
            except hubs.HubListError as exc:
                self.stderr.write(f"{label}: {exc}")
                failed = True
            else:
                self.stdout.write(f"{label}: {len(found)} municipalities, all usable.")
        if failed:
            raise CommandError("A municipality list has problems.", returncode=1)
