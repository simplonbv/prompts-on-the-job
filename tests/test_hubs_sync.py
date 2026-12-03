# SPDX-License-Identifier: EUPL-1.2
"""The hubs from the municipality list (manage.py potj_hubs_sync).
Run: uv run python -m unittest discover tests

The list is read without a database. What needs the installation runs it in
a process of its own (``potj.settings``). potj_hubs_sync itself needs Postgres: set
KIK_TEST_DATABASE_HOST (and _PORT, _USER, _PASSWORD; a role that may create
databases and roles) and it runs against a database of its own."""

import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HAS_PROJECT = all(
    importlib.util.find_spec(m) is not None
    for m in ("django", "yaml", "channels", "psycopg")
)
HAS_POSTGRES = HAS_PROJECT and bool(os.environ.get("KIK_TEST_DATABASE_HOST"))

LIST = textwrap.dedent("""
    municipalities:
      - slug: leiden
        name: Gemeente Leiden
        active: true
        emailDomains: [leiden.nl]
        idp: {type: oidc, issuer: https://login.example/x, clientId: abc}
      - slug: den-haag
        name: Gemeente Den Haag
      - slug: utrecht
        name: Gemeente Utrecht
        active: false
""")


@unittest.skipUnless(
    importlib.util.find_spec("yaml") and importlib.util.find_spec("django"),
    "PyYAML or Django is not installed",
)
class ReadHubListTest(unittest.TestCase):
    def read(self, text):
        from potj import hubs

        return hubs.read_hub_list(textwrap.dedent(text))

    def hub(self, slug, name, active=True):
        from potj import hubs

        return hubs.HubConfig(slug=slug, name=name, active=active)

    def fails(self, text, words):
        from potj import hubs

        with self.assertRaises(hubs.HubListError) as caught:
            self.read(text)
        self.assertIn(words, str(caught.exception))

    def test_entries_with_defaults_unknown_keys_ignored(self):
        self.assertEqual(
            self.read(LIST),
            [
                self.hub("leiden", "Gemeente Leiden"),
                self.hub("den-haag", "Gemeente Den Haag"),
                self.hub("utrecht", "Gemeente Utrecht", active=False),
            ],
        )

    def test_empty_list_is_no_hubs(self):
        self.assertEqual(self.read(""), [])
        self.assertEqual(self.read("municipalities: []"), [])

    def test_name_defaults_to_slug(self):
        self.assertEqual(
            self.read("municipalities: [{slug: zeist}]"),
            [self.hub("zeist", "zeist")],
        )

    def test_bad_slugs(self):
        for slug in (
            "Leiden",
            "den_haag",
            "-x",
            "x-",
            "a--b",
            "apps",
            "healthz",
            "livez",
            "oidc",
            "",
            "x" * 101,
            "12 3",
        ):
            with self.subTest(slug=slug):
                self.fails(
                    f'municipalities: [{{slug: "{slug}"}}]', "not a usable hub slug"
                )
        self.fails("municipalities: [{name: x}]", '"slug" must be a text')

    def test_schema_name_length(self):
        self.fails(
            f"municipalities: [{{slug: {'a' * 60}}}]", "too long for a schema name"
        )

    def test_twice(self):
        self.fails("municipalities: [{slug: a}, {slug: a}]", "listed twice")

    def test_shapes(self):
        self.fails("[1, 2]", "expected a mapping")
        self.fails("municipalities: {slug: a}", "must be a list")
        self.fails("municipalities: [a]", "not a mapping")
        self.fails('municipalities: [{slug: a, active: "no"}]', '"active" must be')
        self.fails('municipalities: [{slug: a, name: ""}]', '"name" must be')
        self.fails("municipalities: [{slug: a, name: 3}]", '"name" must be')
        self.fails("municipalities: [{slug: a", "not valid YAML")

    def test_parse_then_check(self):
        from potj import hubs

        parsed = hubs.parse_hub_list(
            "municipalities: [{slug: A}, {slug: a}, {slug: a}]"
        )
        self.assertEqual([hub.slug for hub in parsed], ["A", "a", "a"])
        with self.assertRaises(hubs.HubListError) as caught:
            hubs.check_hub_list(parsed)
        # Every problem, not only the first.
        self.assertIn("entry 1: 'A' is not a usable hub slug", str(caught.exception))
        self.assertIn("entry 3: 'a' is listed twice", str(caught.exception))
        self.assertEqual(self.hub("den-haag", "x").schema, "org_den_haag")


def _run(args, env=None, data_dir=None, input_code=None):
    """``python -m django *args`` (or ``python -c input_code``) as an
    installation would run it."""
    full = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("KIK_") and k != "DJANGO_SETTINGS_MODULE"
    }
    full.update(
        DJANGO_SETTINGS_MODULE="potj.settings",
        KIK_DEBUG="1",
        KIK_DATA_DIR=str(data_dir),
        PYTHONPATH=str(ROOT),
    )
    full.update(env or {})
    command = (
        [sys.executable, "-c", input_code]
        if input_code
        else [sys.executable, "-m", "django", *args]
    )
    # The caller checks the return code.
    return subprocess.run(
        command, env=full, capture_output=True, text=True, timeout=300, check=False
    )


@unittest.skipUnless(HAS_PROJECT, "the project dependencies are not installed")
class NeedsSchemasTest(unittest.TestCase):
    def test_potj_hubs_sync_needs_schemas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "list.yaml"
            path.write_text(LIST)
            done = _run(
                ["potj_hubs_sync", "--file", str(path)],
                data_dir=tmp,
                env={"KIK_TENANCY": "single"},
            )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("KIK_TENANCY=schemas", done.stderr)


@unittest.skipUnless(HAS_PROJECT, "the project dependencies are not installed")
class HubsCheckTest(unittest.TestCase):
    """potj_hubs_check: no database, no KIK_TENANCY."""

    def test_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = pathlib.Path(tmp) / "good.yaml"
            good.write_text(LIST)
            bad = pathlib.Path(tmp) / "bad.yaml"
            bad.write_text("municipalities: [{slug: a}, {slug: a}]")
            done = _run(["potj_hubs_check", str(good)], data_dir=tmp)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("3 municipalities, all usable", done.stdout)
            done = _run(["potj_hubs_check", str(good), str(bad)], data_dir=tmp)
        self.assertEqual(done.returncode, 1)
        self.assertIn("'a' is listed twice", done.stderr)


@unittest.skipUnless(HAS_POSTGRES, "set KIK_TEST_DATABASE_HOST to run against Postgres")
class HubsSyncPostgresTest(unittest.TestCase):
    """potj_hubs_sync in a database of its own, with two roles to grant to."""

    def setUp(self):
        import psycopg

        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.name = "kik_sync_" + uuid.uuid4().hex[:10]
        self.roles = [self.name + "_app", self.name + " mcp"]
        self.server = {
            "host": os.environ["KIK_TEST_DATABASE_HOST"],
            "port": os.environ.get("KIK_TEST_DATABASE_PORT", "5432"),
            "user": os.environ.get("KIK_TEST_DATABASE_USER", "postgres"),
            "password": os.environ.get("KIK_TEST_DATABASE_PASSWORD", ""),
        }
        with psycopg.connect(dbname="postgres", autocommit=True, **self.server) as conn:
            conn.execute(f'CREATE DATABASE "{self.name}"')
            for role in self.roles:
                conn.execute(f'CREATE ROLE "{role}"')
        self.env = {
            "KIK_TENANCY": "schemas",
            "KIK_DATABASE_NAME": self.name,
            "KIK_DATABASE_HOST": self.server["host"],
            "KIK_DATABASE_PORT": str(self.server["port"]),
            "KIK_DATABASE_USER": self.server["user"],
            "KIK_DATABASE_PASSWORD": self.server["password"],
        }
        self.manage("migrate", "-v0")

    def tearDown(self):
        import psycopg

        with psycopg.connect(dbname="postgres", autocommit=True, **self.server) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)')
            for role in self.roles:
                conn.execute(f'DROP ROLE IF EXISTS "{role}"')
        self.tmp.cleanup()

    def manage(self, *args):
        done = _run(args, env=self.env, data_dir=self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def sync(self, text, *extra):
        (self.dir / "list.yaml").write_text(textwrap.dedent(text))
        return self.manage(
            "potj_hubs_sync", "--file", str(self.dir / "list.yaml"), *extra
        )

    def query(self, sql, params=None):
        import psycopg

        with psycopg.connect(dbname=self.name, **self.server) as conn:
            return conn.execute(sql, params).fetchall()

    def hubs(self):
        return self.query(
            "SELECT slug, name, is_active FROM kik_people_hub ORDER BY slug"
        )

    def hub_schemas(self):
        return {
            schema
            for (schema,) in self.query(
                "SELECT DISTINCT table_schema FROM information_schema.tables "
                "WHERE table_schema LIKE 'org\\_%' AND table_name = 'comments_comment'"
            )
        }

    def test_sync(self):
        out = self.sync(LIST, "--grant-usage-to", ",".join(self.roles))
        self.assertIn("Made the hub leiden.", out)
        self.assertEqual(
            self.hubs(),
            [
                ("den-haag", "Gemeente Den Haag", True),
                ("leiden", "Gemeente Leiden", True),
                ("utrecht", "Gemeente Utrecht", False),
            ],
        )
        # Every listed hub's schema, migrated - the inactive one's too.
        self.assertEqual(
            self.hub_schemas(), {"org_den_haag", "org_leiden", "org_utrecht"}
        )
        for schema in ("public", "org_den_haag", "org_leiden", "org_utrecht"):
            for role in self.roles:
                self.assertEqual(
                    self.query(
                        "SELECT has_schema_privilege(%s, %s, 'USAGE')", [role, schema]
                    ),
                    [(True,)],
                    (schema, role),
                )

        # Again: nothing changes.
        before = self.query("SELECT id, slug FROM kik_people_hub ORDER BY id")
        out = self.sync(LIST)
        self.assertNotIn("Made the hub", out)
        self.assertNotIn("Updated", out)
        self.assertEqual(
            self.query("SELECT id, slug FROM kik_people_hub ORDER BY id"), before
        )

        # Renamed, switched on, one left out: deactivated, its schema kept.
        out = self.sync("""
            municipalities:
              - {slug: leiden, name: Leiden}
              - {slug: utrecht, name: Gemeente Utrecht, active: true}
        """)
        self.assertIn("Deactivated the hub den-haag", out)
        self.assertEqual(
            self.hubs(),
            [
                ("den-haag", "Gemeente Den Haag", False),
                ("leiden", "Leiden", True),
                ("utrecht", "Gemeente Utrecht", True),
            ],
        )
        self.assertEqual(
            self.hub_schemas(), {"org_den_haag", "org_leiden", "org_utrecht"}
        )

    def test_a_bad_list_changes_nothing(self):
        (self.dir / "list.yaml").write_text("municipalities: [{slug: a}, {slug: A}]")
        done = _run(
            ["potj_hubs_sync", "--file", str(self.dir / "list.yaml")],
            env=self.env,
            data_dir=self.dir,
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("'A' is not a usable hub slug", done.stderr)
        self.assertEqual(self.hubs(), [])


if __name__ == "__main__":
    unittest.main()
