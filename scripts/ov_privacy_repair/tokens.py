"""Find and restore OpenViking session-privacy placeholder tokens.

A token looks like
    {{ov_privacy:owner:viking://~/privacy/session/<target>#/values/<field>}}
and a ref is the pair (target, field).
"""
import re
from collections import Counter
from pathlib import Path

TOKEN_RE = re.compile(
    r"\{\{ov_privacy:owner:viking://~/privacy/session/(?P<target>[^#}]+)#/values/(?P<field>[^}]+)\}\}"
)


def ref_str(ref):
    return f"{ref[0]}#{ref[1]}"


def parse_ref(text):
    target, _, field = text.strip().partition("#")
    if not target or not field:
        raise ValueError(f"bad ref: {text!r}")
    return (target, field)


def find_refs(text):
    return Counter((m["target"], m["field"]) for m in TOKEN_RE.finditer(text))


def restore_text(text, values):
    """Replace tokens whose ref is in `values` with the exact value. Returns (text, count)."""
    count = 0

    def sub(m):
        nonlocal count
        ref = (m["target"], m["field"])
        if ref not in values:
            return m.group(0)
        count += 1
        return values[ref]

    return TOKEN_RE.sub(sub, text), count


def load_junk(path):
    """Read `group<TAB>target#field` lines into {ref: group}."""
    junk = {}
    for line in Path(path).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        group, ref = line.split("\t")
        junk[parse_ref(ref)] = group
    return junk
