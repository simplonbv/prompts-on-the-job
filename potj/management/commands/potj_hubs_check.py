# SPDX-License-Identifier: EUPL-1.2
"""``manage.py potj_hubs_check``: check municipality lists without applying
them, for CI::

    manage.py potj_hubs_check municipalities.yaml [more.yaml ...]

Applies the checks ``potj_hubs_sync`` applies before it changes anything
(``potj.hubs.read_hub_list``). Needs no database and no ``KIK_TENANCY``.
Exits 1 when a list has a problem, naming every problem it found.
"""

import pathlib
from typing import ClassVar

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Check municipality lists (YAML) without applying them."
    requires_system_checks: ClassVar[list] = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument(
            "files",
            nargs="+",
            type=pathlib.Path,
            metavar="FILE",
            help="A municipality list (YAML).",
        )

    def handle(self, *args, **options):
        from potj import hubs

        failed = False
        for path in options["files"]:
            try:
                found = hubs.read_hub_list(path.read_text(encoding="utf-8"))
            except OSError as exc:
                self.stderr.write(f"{path}: cannot read: {exc.strerror or exc}")
                failed = True
            except hubs.HubListError as exc:
                self.stderr.write(f"{path}: {exc}")
                failed = True
            else:
                self.stdout.write(f"{path}: {len(found)} municipalities, all usable.")
        if failed:
            raise CommandError("A municipality list has problems.", returncode=1)
