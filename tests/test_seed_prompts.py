# SPDX-License-Identifier: EUPL-1.2
"""The sample prompts (manage.py potj_seed_prompts). The command itself needs
Postgres, as in test_hubs_sync.py."""

import os
from collections import Counter

import pytest
import yaml
from test_hubs_sync import ROOT, Installation

SAMPLES = yaml.safe_load((ROOT / "potj" / "sample_prompts.yaml").read_text("utf-8"))


@pytest.fixture
def seeded(tmp_path):
    """An installation after kik_setup."""
    if not os.environ.get("KIK_TEST_DATABASE_HOST"):
        pytest.skip("set KIK_TEST_DATABASE_HOST to run against Postgres")
    found = Installation(tmp_path)
    found.env.update(
        KIK_HUB_NAME="Gemeente Voorbeeld",
        KIK_HUB_SLUG="voorbeeld",
        KIK_ADMIN_EMAIL="Admin@example.org",
        KIK_ADMIN_PASSWORD="test-password",
    )
    try:
        found.manage("migrate", "-v0")
        found.manage("kik_setup")
        yield found
    finally:
        found.drop()


def _prompts(installation, schema):
    return installation.query(
        f"SELECT status, reach, count(*) FROM {schema}.prompts_prompt GROUP BY 1, 2"
    )


def test_samples():
    assert {home: len(samples) for home, samples in SAMPLES.items()} == {
        "central": 25,
        "hub": 25,
    }
    ids = Counter(s["id"] for samples in SAMPLES.values() for s in samples)
    assert max(ids.values()) == 1
    kinds = {"system", "summarise", "analyse", "ideas", "residents", "reply", "other"}
    for samples in SAMPLES.values():
        assert {s["category"] for s in samples} == kinds
        assert {s["access"] for s in samples} <= {"public", "restricted", "sensitive"}


def test_seed(seeded):
    seeded.manage("potj_seed_prompts")
    assert _prompts(seeded, "public") == [("published", "all", 25)]
    assert _prompts(seeded, "org_voorbeeld") == [("published", "hub", 25)]

    # Again: an edited prompt stays edited, only a deleted one comes back.
    seeded.query(
        "UPDATE public.prompts_prompt SET title = 'Edited' "
        "WHERE external_id = 'sample-central-01' RETURNING id"
    )
    seeded.query(
        "DELETE FROM org_voorbeeld.prompts_prompt "
        "WHERE external_id = 'sample-hub-01' RETURNING id"
    )
    out = seeded.manage("potj_seed_prompts")
    assert "central: 0 sample" in out
    assert "hub: 1 sample" in out
    assert seeded.query(
        "SELECT title FROM public.prompts_prompt "
        "WHERE external_id = 'sample-central-01'"
    ) == [("Edited",)]


def test_needs_the_hub(seeded):
    seeded.env["KIK_HUB_SLUG"] = "elders"
    done = seeded.run("potj_seed_prompts")
    assert done.returncode != 0
    assert "No hub 'elders'" in done.stderr
