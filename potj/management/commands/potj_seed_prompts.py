# SPDX-License-Identifier: EUPL-1.2
"""``manage.py potj_seed_prompts``: the sample prompts of
``potj/sample_prompts.yaml``. Compose runs it on every start.

Half of the prompts are shared with every municipality, half only with the hub
``KIK_HUB_SLUG``; ``KIK_ADMIN_EMAIL`` owns them. Run it after ``kik_setup``,
which makes both.

Only adds the prompts that are missing: one that was edited, or given another
visibility, is left as it is. A deleted one comes back on the next run.
"""

import os
import pathlib

import yaml
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

SAMPLES = pathlib.Path(__file__).resolve().parents[2] / "sample_prompts.yaml"


class Command(BaseCommand):
    help = "Add the missing sample prompts."

    def handle(self, *args, **options):
        from kik_os import tenancy
        from prompts.models import Prompt

        email = os.environ.get("KIK_ADMIN_EMAIL", "").strip()
        user = get_user_model().objects.filter(username__iexact=email).first()
        if user is None:
            raise CommandError(
                f"No user {email!r} (KIK_ADMIN_EMAIL) to own the prompts."
            )
        slug = os.environ.get("KIK_HUB_SLUG", "").strip()
        hub_db = tenancy.db_for(slug) if slug else None
        if hub_db is None:
            raise CommandError(f"No hub {slug!r} (KIK_HUB_SLUG) to put prompts in.")

        samples = yaml.safe_load(SAMPLES.read_text(encoding="utf-8"))
        # In both places: a change of visibility moves a prompt.
        present = {
            external_id
            for db in (tenancy.central_db(), hub_db)
            for external_id in Prompt.objects.using(db).values_list(
                "external_id", flat=True
            )
        }
        # Prompt.save puts a prompt in its home: the bound hub, or central.
        with tenancy.activate(None if tenancy.is_central(hub_db) else hub_db):
            for home, reach in (
                ("central", Prompt.REACH_ALL),
                ("hub", Prompt.REACH_HUB),
            ):
                missing = [s for s in samples[home] if s["id"] not in present]
                for sample in missing:
                    self._add(Prompt, sample, user, reach)
                self.stdout.write(f"{home}: {len(missing)} sample prompt(s) added.")

    def _add(self, model, sample, user, reach):
        from prompts import builder

        fields = {key: value for key, value in sample.items() if key != "id"}
        model(
            **fields,
            external_id=sample["id"],
            body=builder.assemble(fields),
            user=user,
            target=model.TARGET_GENERIC,
            status=model.STATUS_PUBLISHED,
            reach=reach,
            published_at=timezone.now(),
        ).save()
