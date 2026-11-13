#!/usr/bin/env python3
"""Repair OpenViking content polluted by junk session-privacy fields.

    python3 scripts/ov_privacy_repair/repair.py snapshot
    python3 scripts/ov_privacy_repair/repair.py scan --scope viking://resources --label baseline

See docs/superpowers/plans/2026-11-13-openviking-privacy-field-repair.md.
Field values are written only to the vault (~/.openviking/privacy-repair-20261113, 0600)
and never printed.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from classify import secret_shaped  # noqa: E402
from tokens import load_junk, ref_str  # noqa: E402
from vault import DEFAULT_ROOT, Vault  # noqa: E402

JUNK_FILE = HERE / "junk_fields.txt"


def cmd_snapshot(args, api, vault):
    junk = load_junk(JUNK_FILE)
    values, report, bad = {}, {}, []
    for ref, group in junk.items():
        value = api.field_value(ref)
        present = value is not None
        shaped = present and secret_shaped(value)
        report[ref_str(ref)] = {"group": group, "len": len(value) if present else None,
                                "present": present, "secret_shaped": shaped}
        if present:
            values[ref_str(ref)] = value
        if not present or shaped:
            bad.append(ref_str(ref))
    vault.save_json("values.json", values)
    vault.save_json("snapshot_report.json", report)
    for ref, r in report.items():
        print(f"{r['group']}  {ref:<48} len={r['len']}  present={r['present']}  "
              f"secret_shaped={r['secret_shaped']}")
    print(f"{len(values)}/{len(junk)} captured")
    if bad:
        print("REFUSED (absent or secret-shaped): " + ", ".join(bad), file=sys.stderr)
        return 2
    return 0


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--vault", default=str(DEFAULT_ROOT))
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshot", parents=[common])
    return p


def main(argv=None, api=None):
    args = build_parser().parse_args(argv)
    if api is None:
        from privacy_api import PrivacyAPI
        api = PrivacyAPI()
    vault = Vault(args.vault)
    return {"snapshot": cmd_snapshot}[args.cmd](args, api, vault)


if __name__ == "__main__":
    sys.exit(main())
