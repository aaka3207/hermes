#!/usr/bin/env python3
"""Tests for scripts/ov_privacy_repair (privacy-field pollution repair).

    python3 -m pytest tests/test_ov_privacy_repair.py -q

Synthetic values only. No network: live calls go through fakes.
"""
import os
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts" / "ov_privacy_repair"))

from classify import secret_shaped  # noqa: E402
from tokens import find_refs, load_junk, restore_text  # noqa: E402

T = "{{ov_privacy:owner:viking://~/privacy/session/20261026_132346_51d03e#/values/xTTuSWRy}}"
U = "{{ov_privacy:owner:viking://~/privacy/session/20261028_122904_44747d#/values/0_Qw8vX_}}"
C = "{{ov_privacy:owner:viking://~/privacy/session/20261013_204404_9825527c#/values/0fVOnDYb}}"
G = ("20261026_132346_51d03e", "xTTuSWRy")
P = ("20261028_122904_44747d", "0_Qw8vX_")


def test_find_refs_counts():
    assert find_refs(f"AI-{T} and {T}, u{U} x") == Counter({G: 2, P: 1})


def test_restore_replaces_only_given_refs():
    out, n = restore_text(f"AI-{T} u{U} 2026", {G: "generated", P: "pdated_at:"})
    assert (out, n) == ("AI-generated updated_at: 2026", 2)


def test_restore_leaves_other_refs():
    out, n = restore_text(f"{T} key={C}", {G: "generated"})
    assert out == f"generated key={C}" and n == 1


def test_restore_preserves_exact_value_bytes():
    v = "+%Y-%m-%dT%H:%M:%SZ\n$\\1"
    assert restore_text(f"a{T}b", {G: v}) == (f"a{v}b", 1)


def test_secret_shaped_flags_live_keys():
    assert secret_shaped("ntn_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5bC7dE9f")
    assert secret_shaped("sk-" + "Zq8Lm2Np4Rt6Vx8Bz0Dc2Fe4Hg6Jk8Mn0Pq2Sr4Tu6")


def test_secret_shaped_passes_placeholders_and_words():
    for v in ["generated", "pdated_at:", "context", "ntn_your_token_here\n", "sk-...",
              "sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxx", "$CHEAP_MODEL_API_KEY", "your-key-here-response",
              "CF_DNS_API_TOKEN", "history-fixture-token", "test-key", "+%H:%M", "\\"]:
        assert not secret_shaped(v), v


def test_junk_list_shape():
    junk = load_junk(REPO / "scripts/ov_privacy_repair/junk_fields.txt")
    assert len(junk) == 67 and sum(g == "A" for g in junk.values()) == 28
    assert {("20261025_142726_e883a8", "nV_TDlDj"), ("20261025_171444_81f6d1", "E0JlFBto"),
            ("20261027_164725_a6e14c", "7Oae32xj")}.isdisjoint(junk)
