"""Shape test: does a captured privacy value look like a live credential?

Used only as a refusal gate before deletion. It never prints the value.
"""
import re

PLACEHOLDER_MARKERS = ("xxx", "your", "here", "example", "...", "fixture", "test", "<", "$",
                       "dummy", "placeholder")
KEY_PREFIXES = ("ntn_", "secret_", "sk-", "sk_", "ghp_", "github_pat_", "xox", "AKIA", "eyJ")
OPAQUE = re.compile(r"[A-Za-z0-9_\-+/=]+")


def secret_shaped(value):
    v = value.strip()
    low = v.lower()
    if any(m in low for m in PLACEHOLDER_MARKERS):
        return False
    for prefix in KEY_PREFIXES:
        if v.startswith(prefix) and len(v) - len(prefix) >= 24:
            return True
    return (len(v) >= 32 and OPAQUE.fullmatch(v) is not None
            and any(c.isupper() for c in v) and any(c.islower() for c in v)
            and any(c.isdigit() for c in v))
