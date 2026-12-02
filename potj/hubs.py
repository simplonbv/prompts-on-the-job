# SPDX-License-Identifier: EUPL-1.2
"""Prompts on the Job's hubs kept as code: the municipality list of a
deployment (simplonbv/potj-deploy) made into Kik-OS hubs, each with a schema
of its own (``KIK_TENANCY=schemas``). Used by ``manage.py potj_hubs_sync``.

Built on Kik-OS's own hub provisioning (``kik_os.project.hubs.provision``);
the list and how it is applied are this project's."""

import re

from kik_os import tenancy
from kik_os.project.hubs import RESERVED, provision

#: A hub slug from a list: lower case letters, digits and ``-``, not starting
#: with ``-``, as ``slugify`` leaves it (kik_oidc.hubs takes the same from the
#: ``organization`` claim).
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


class HubListError(ValueError):
    """The hub list cannot be used as it is; nothing was changed."""


def read_hub_list(text):
    """The hubs in a municipality list (YAML, ``municipalities:``) as
    ``[{'slug', 'name', 'active'}]``, checked: every slug valid and once.
    Keys this module does not use (the identity provider's) are ignored."""
    import yaml
    from django.utils.text import slugify

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise HubListError(f"not valid YAML: {exc}") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise HubListError('expected a mapping with "municipalities"')
    entries = data.get("municipalities") or []
    if not isinstance(entries, list):
        raise HubListError('"municipalities" must be a list')
    found, seen = [], {}
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise HubListError(f"entry {number} is not a mapping")
        slug = entry.get("slug")
        if (
            not isinstance(slug, str)
            or len(slug) > 100
            or not _SLUG.match(slug)
            or slug != slugify(slug)
            or slug in RESERVED
            # kik_oidc refuses this one at sign-in (its URLs are /oidc/...).
            or slug == "oidc"
        ):
            raise HubListError(f"entry {number}: {slug!r} is not a usable hub slug")
        schema = tenancy.Schemas.PREFIX + slug.replace("-", "_")
        if len(schema.encode()) > 63:
            raise HubListError(
                f"entry {number}: {slug!r} is too long for a schema name"
            )
        if slug in seen:
            raise HubListError(f"entry {number}: {slug!r} is listed twice")
        seen[slug] = number
        name = entry.get("name", slug)
        if not isinstance(name, str) or not name.strip() or len(name) > 255:
            raise HubListError(f'entry {number} ({slug}): "name" must be a short text')
        active = entry.get("active", True)
        if not isinstance(active, bool):
            raise HubListError(
                f'entry {number} ({slug}): "active" must be true or false'
            )
        found.append({"slug": slug, "name": name.strip(), "active": active})
    return found


def sync_hubs(entries, stdout=None):
    """Make the hubs match *entries* (``read_hub_list``): missing ones made,
    names and active state set, hubs not listed deactivated; then every
    listed hub's schema made when missing, and every hub schema there is
    migrated. Never drops a hub or a schema. Returns ``[(slug, schema)]`` of
    every hub whose schema exists."""
    from django.db import transaction
    from kik_os import people

    def say(line):
        if stdout is not None:
            stdout.write(line)

    model = people.hub_model()
    wanted = {entry["slug"]: entry for entry in entries}
    with transaction.atomic(using=tenancy.CENTRAL):
        for entry in entries:
            hub, made = model.objects.using(tenancy.CENTRAL).get_or_create(
                slug=entry["slug"],
                defaults={"name": entry["name"], "is_active": entry["active"]},
            )
            if made:
                say(f"Made the hub {hub.slug}.")
                continue
            values = {"name": entry["name"], "is_active": entry["active"]}
            changed = [
                field for field, value in values.items() if getattr(hub, field) != value
            ]
            for field in changed:
                setattr(hub, field, values[field])
            if changed:
                hub.save(update_fields=changed)
                say(f"Updated the hub {hub.slug} ({', '.join(changed)}).")
        gone = (
            model.objects.using(tenancy.CENTRAL)
            .exclude(slug__in=list(wanted))
            .filter(is_active=True)
        )
        for hub in gone:
            hub.is_active = False
            hub.save(update_fields=["is_active"])
            say(f"Deactivated the hub {hub.slug}: not in the list.")
    schemas = []
    for hub in model.objects.using(tenancy.CENTRAL).order_by("slug"):
        if hub.slug in wanted:
            alias = provision(hub)
        else:
            # Not listed: its schema (if it has one) is kept and migrated,
            # none is made.
            alias = tenancy.db_for(hub.slug)
            if alias is None:
                continue
            provision(hub)
        schemas.append((hub.slug, alias))
        say(f"The hub {hub.slug} is migrated (schema {alias}).")
    return schemas


def _identifier(name):
    """*name* quoted as a Postgres identifier."""
    return '"' + name.replace('"', '""') + '"'


def grant_usage(schemas, roles, stdout=None):
    """``GRANT USAGE ON SCHEMA`` each of *schemas* (and ``public``) to each
    of *roles*. Repeating it is harmless."""
    from django.db import connections

    with connections[tenancy.CENTRAL].cursor() as cursor:
        for schema in ["public", *schemas]:
            for role in roles:
                cursor.execute(
                    f"GRANT USAGE ON SCHEMA {_identifier(schema)} "
                    f"TO {_identifier(role)}"
                )
            if stdout is not None:
                stdout.write(f"Granted usage on {schema} to {', '.join(roles)}.")
