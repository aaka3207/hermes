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
import time
import urllib.parse
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from classify import secret_shaped  # noqa: E402
from tokens import find_refs, load_junk, parse_ref, ref_str, restore_text  # noqa: E402
from vault import DEFAULT_ROOT, Vault  # noqa: E402

JUNK_FILE = HERE / "junk_fields.txt"
SESSIONS_PREFIX = "viking://user/owner/sessions/"  # session archives: out of scope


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


def scan_scope(api, scope, junk):
    """Return ({uri: {ref_str: count}}, files_scanned) for junk tokens under one scope."""
    res = api.grep(scope, "ov_privacy", node_limit=10000)
    uris = sorted({m["uri"] for m in res.get("matches", [])})
    files = {}
    for uri in uris:
        refs = find_refs(api.download(uri).decode("utf-8"))
        hit = {ref_str(r): n for r, n in refs.items() if r in junk}
        if hit:
            files[uri] = hit
    return files, res.get("files_scanned")


def cmd_scan(args, api, vault):
    junk = load_junk(JUNK_FILE)
    files, totals = {}, {}
    for scope in args.scope:
        found, scanned = scan_scope(api, scope, junk)
        files.update(found)
        occ = sum(sum(h.values()) for h in found.values())
        print(f"{scope}: {occ} occurrences in {len(found)} files (files_scanned={scanned})")
    for hits in files.values():
        for ref, n in hits.items():
            t = totals.setdefault(ref, {"occ": 0, "files": 0})
            t["occ"] += n
            t["files"] += 1
    vault.save_json(f"scan_{args.label}.json", {"files": files, "totals": totals})
    return 0


def deleted_refs(vault):
    return {r["ref"] for r in vault.read_log("deleted.jsonl") if r["result"] == "deleted"}


def cmd_delete(args, api, vault):
    junk = load_junk(JUNK_FILE)
    report = vault.load_json("snapshot_report.json")
    saved = vault.load_json("values.json")
    wanted = list(args.ref or []) + [ref_str(r) for r, g in junk.items() if g == args.group]
    refused = [r for r in wanted
               if parse_ref(r) not in junk or r not in saved or report.get(r, {}).get("secret_shaped")]
    if refused or not wanted:
        print("REFUSED (unlisted, unsaved or secret-shaped): " + ", ".join(refused or ["<none given>"]),
              file=sys.stderr)
        return 2
    done = deleted_refs(vault)
    todo = [r for r in wanted if r not in done]
    print(f"{len(todo)} to delete, {len(wanted) - len(todo)} already deleted")
    if not args.execute:
        for r in todo:
            print(f"  would delete {r}")
        return 0
    failed = 0
    for r in todo:
        ref = parse_ref(r)
        api.delete_field(ref)
        gone = api.field_value(ref) is None and ref[1] not in api.fields(ref[0])
        result = "deleted" if gone else "still_present"
        failed += not gone
        vault.append_log("deleted.jsonl", {"ref": r, "ts": time.time(), "result": result})
        print(f"  {result} {r}")
    return 1 if failed else 0


def frontmatter_ok(text):
    """None if the file has no frontmatter, else whether it parses as YAML."""
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end == -1:
        return False
    try:
        yaml.safe_load(text[4:end])
    except yaml.YAMLError:
        return False
    return True


def restore_file(api, uri, values):
    """Put back the plaintext for tokens of `values` refs in one file. Values never logged."""
    text = api.download(uri).decode("utf-8")
    new, n = restore_text(text, values)
    rec = {"uri": uri, "replaced": n, "tags_ok": None, "yaml_ok": None}
    if n == 0:
        return {**rec, "status": "skipped"}
    rec["yaml_ok"] = frontmatter_ok(new)
    if rec["yaml_ok"] is False:
        # Restoring words cannot break YAML that was already broken; only refuse new breakage.
        if frontmatter_ok(text) is not False:
            return {**rec, "status": "failed", "reason": "frontmatter does not parse"}
        rec["yaml_preexisting_bad"] = True
    before = api.tags(uri)
    # wait=False: content is stored on return; only semantic/vector processing is queued.
    res = api.write(uri, new, mode="replace", tags=before, tag_mode="replace", wait=False)
    stored = res.get("uri", uri) if isinstance(res, dict) else uri
    if stored != uri:
        # The write route rewrites spaces to underscores: the original is untouched and a copy
        # now exists at `stored`. Report it so the copy can be moved back with fs/mv.
        return {**rec, "status": "failed", "reason": f"server rewrote path to {stored}"}
    left = sum(c for r, c in find_refs(api.download(uri).decode("utf-8")).items() if r in values)
    rec["tags_ok"] = api.tags(uri) == before
    ok = left == 0 and rec["tags_ok"]
    return {**rec, "status": "written" if ok else "failed",
            **({} if ok else {"reason": f"{left} tokens left" if left else "tags changed"})}


def cmd_restore(args, api, vault):
    done = deleted_refs(vault)
    saved = vault.load_json("values.json")
    values = {parse_ref(r): v for r, v in saved.items() if r in done}
    if args.uri:
        uris = list(args.uri)
    else:
        scanned = vault.load_json(f"scan_{args.from_scan}.json")["files"]
        uris = sorted(u for u in scanned if any(u.startswith(s) for s in args.scope))
    uris = [u for u in uris if not u.startswith(SESSIONS_PREFIX)]
    print(f"{len(uris)} files, {len(values)} deleted refs eligible")
    if not args.execute:
        return 0
    failed = 0
    for uri in uris:
        vault.append_log("restore.jsonl", {"uri": uri, "ts": time.time(), "status": "started"})
        try:
            rec = restore_file(api, uri, values)
        except Exception as e:  # noqa: BLE001 — log and continue; message never carries values
            rec = {"uri": uri, "status": "failed", "reason": type(e).__name__}
        rec["ts"] = time.time()
        vault.append_log("restore.jsonl", rec)
        failed += rec["status"] == "failed"
        print(f"  {rec['status']:<8} n={rec.get('replaced')} yaml={rec.get('yaml_ok')} {uri}")
    print(f"{failed} failed")
    return 1 if failed else 0


def cmd_verify(args, api, vault):
    done = {parse_ref(r) for r in deleted_refs(vault)}
    left = {}
    for scope in args.scope:
        found, _ = scan_scope(api, scope, done)
        left.update(found)
    # grep never scans directory sidecars, so check those by download
    side_bad, checked, errors = {}, 0, []
    for scope in args.scope:
        b, c, e = scan_sidecars(api, scope, done)
        side_bad.update(b)
        checked += c
        errors += e
    vault.save_json("scan_after.json", {"files": left, "sidecars": side_bad, "sidecar_errors": errors})
    for uri, hits in sorted({**left, **side_bad}.items()):
        print(f"  {uri}: {hits}")
    print(f"{len(left)} files and {len(side_bad)} of {checked} sidecars still hold deleted-ref tokens"
          f"; {len(errors)} sidecars unreadable")
    return 1 if left or side_bad or errors else 0


SIDECARS = (".abstract.md", ".overview.md")


def _in_sessions(uri):
    return (uri.rstrip("/") + "/").startswith(SESSIONS_PREFIX)


def scan_sidecars(api, scope, refs):
    """Download every directory sidecar under scope (grep skips them) -> (bad, checked, errors).

    Only a 404 means "no sidecar here"; any other failure is an error, never a clean directory.
    Session archives are out of scope.
    """
    bad, checked, errors = {}, 0, []
    root = scope.rstrip("/")
    for d in [root] + list(api.dirs(root)):
        if _in_sessions(d):
            continue
        for name in SIDECARS:
            uri = f"{d}/{name}"
            try:
                text = api.download(uri).decode("utf-8")
            except Exception as e:  # noqa: BLE001
                if "-> 404" not in str(e):
                    errors.append(uri)
                continue
            checked += 1
            hits = {ref_str(r): n for r, n in find_refs(text).items() if r in refs}
            if hits:
                bad[uri] = hits
    return bad, checked, errors


def cmd_sidecars(args, api, vault):
    junk = load_junk(JUNK_FILE)
    bad, checked, errors = {}, 0, []
    for scope in args.scope:
        b, c, e = scan_sidecars(api, scope, junk)
        bad.update(b)
        checked += c
        errors += e
    vault.save_json(f"sidecars_{args.label}.json", {"checked": checked, "bad": bad, "errors": errors})
    print(f"{checked} sidecars checked, {len(bad)} hold junk tokens, {len(errors)} unreadable")
    return 1 if bad or errors else 0


def _ensure_with_retry(api, d, fallback, tries, wait):
    for attempt in range(tries):
        try:
            return api.ensure_index(d, fallback)
        except Exception as e:  # noqa: BLE001 — retry only a busy path
            if "409" not in str(e) or attempt == tries - 1:
                raise
            time.sleep(wait)


def cmd_fix_sidecars(args, api, vault):
    """Server refuses to rewrite or create a malformed sidecar, so: save, remove, regenerate."""
    bad = vault.load_json(f"sidecars_{args.from_scan}.json")["bad"]
    done = {r["dir"] for r in vault.read_log("sidecars.jsonl") if r.get("status") == "ok"}
    by_dir = {}
    for uri in bad:
        d = uri.rsplit("/", 1)[0]
        if not _in_sessions(d) and d not in done:
            by_dir.setdefault(d, []).append(uri)
    order = sorted(by_dir, key=lambda d: (-d.count("/"), d))
    print(f"{len(order)} directories, {len(bad)} sidecars")
    if not args.execute:
        return 0
    failed = 0
    for d in order:
        rec = {"dir": d, "ts": time.time()}
        try:
            fallback = f"Directory {d.rsplit('/', 1)[-1]}."
            for uri in sorted(by_dir[d]):
                saved = f"sidecar-orig/{urllib.parse.quote(uri, safe='')}"
                try:
                    text = api.download(uri).decode("utf-8")
                except Exception as e:  # noqa: BLE001
                    if "-> 404" not in str(e):
                        raise
                    continue  # removed by an earlier, interrupted run: go straight to ensure
                if vault.path(saved).exists():
                    text = vault.path(saved).read_text()  # keep the first original, not a rebuilt copy
                else:
                    vault.save_text(saved, text)
                if uri.endswith(".abstract.md") and "\n---\n" in text:
                    fallback = text.split("\n---\n", 1)[1].strip() or fallback
                api.rm(uri)
            rec["ensure"] = _ensure_with_retry(api, d, fallback, args.retries, args.retry_wait)
            left, pending = 0, []
            for name in SIDECARS:
                try:
                    left += api.download(f"{d}/{name}").decode("utf-8").count("{{ov_privacy:")
                except Exception as e:  # noqa: BLE001
                    # ensure may rebuild only level 0; the server writes .overview.md later.
                    if name == ".abstract.md" or "-> 404" not in str(e):
                        raise
                    pending.append(name)
            rec["status"] = "ok" if left == 0 else "failed"
            rec["tokens_left"] = left
            if pending:
                rec["pending"] = pending
        except Exception as e:  # noqa: BLE001 — log and continue; never carries values
            rec.update(status="failed", reason=f"{type(e).__name__}: {str(e)[:160]}")
        vault.append_log("sidecars.jsonl", rec)
        failed += rec["status"] != "ok"
        print(f"  {rec['status']:<6} {d}")
    print(f"{failed} failed")
    return 1 if failed else 0


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--vault", default=str(DEFAULT_ROOT))
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshot", parents=[common])
    sc = sub.add_parser("scan", parents=[common])
    sc.add_argument("--scope", action="append", required=True)
    sc.add_argument("--label", default="baseline")
    d = sub.add_parser("delete", parents=[common])
    d.add_argument("--ref", action="append")
    d.add_argument("--group", choices=["A", "B"])
    d.add_argument("--execute", action="store_true")
    r = sub.add_parser("restore", parents=[common])
    r.add_argument("--scope", action="append", default=[])
    r.add_argument("--uri", action="append")
    r.add_argument("--from-scan", default="baseline")
    r.add_argument("--execute", action="store_true")
    sd = sub.add_parser("sidecars", parents=[common])
    sd.add_argument("--scope", action="append", required=True)
    sd.add_argument("--label", default="baseline")
    fs = sub.add_parser("fix-sidecars", parents=[common])
    fs.add_argument("--from-scan", default="baseline")
    fs.add_argument("--execute", action="store_true")
    fs.add_argument("--retries", type=int, default=30)
    fs.add_argument("--retry-wait", type=float, default=20)
    v = sub.add_parser("verify", parents=[common])
    v.add_argument("--scope", action="append", required=True)
    return p


def main(argv=None, api=None):
    args = build_parser().parse_args(argv)
    if api is None:
        from privacy_api import PrivacyAPI
        api = PrivacyAPI()
    vault = Vault(args.vault)
    return {"snapshot": cmd_snapshot, "scan": cmd_scan, "delete": cmd_delete,
            "restore": cmd_restore, "verify": cmd_verify, "sidecars": cmd_sidecars,
            "fix-sidecars": cmd_fix_sidecars}[args.cmd](args, api, vault)


if __name__ == "__main__":
    sys.exit(main())
