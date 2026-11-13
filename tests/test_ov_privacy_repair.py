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

import json  # noqa: E402
import urllib.parse  # noqa: E402
import stat  # noqa: E402

import repair  # noqa: E402
from classify import secret_shaped  # noqa: E402
from tokens import find_refs, load_junk, restore_text  # noqa: E402
from vault import Vault  # noqa: E402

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


class FakeAPI:
    """Stands in for PrivacyAPI and OV. Records every mutating call."""

    def __init__(self, value="SENTINEL-VALUE-123", files=None, tags=None):
        self.value = value
        self.files = dict(files or {})
        self.tag_map = dict(tags or {})
        self.deleted = set()
        self.calls = []

    def field_value(self, ref):
        return None if ref in self.deleted else self.value

    def fields(self, target):
        return [f for (t, f) in load_junk(REPO / "scripts/ov_privacy_repair/junk_fields.txt")
                if t == target and (t, f) not in self.deleted]

    def delete_field(self, ref):
        self.calls.append(("delete_field", ref))
        self.deleted.add(ref)

    def grep(self, uri, pattern, node_limit=10000):
        hits = [u for u in self.files if u.startswith(uri) and pattern in self.files[u]]
        return {"matches": [{"uri": u, "line": 1, "content": "..."} for u in hits for _ in (0, 1)],
                "files_scanned": len(self.files)}

    def download(self, uri):
        return self.files[uri].encode()

    def tags(self, uri):
        return list(self.tag_map.get(uri, []))

    def write(self, uri, content, mode="replace", tags=None, tag_mode="replace", wait=False):
        self.calls.append(("write", uri, tags))
        self.last_wait = wait
        stored = uri.replace(" ", "_") if getattr(self, "rewrite_spaces", False) else uri
        self.files[stored] = content
        return {"uri": stored}


def test_vault_permissions(tmp_path):
    v = Vault(tmp_path / "vault")
    v.save_json("values.json", {"a": 1})
    assert stat.S_IMODE(os.stat(v.path("values.json")).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "vault").st_mode) == 0o700


def test_snapshot_never_prints_values(tmp_path, capsys):
    rc = repair.main(["snapshot", "--vault", str(tmp_path / "v")], api=FakeAPI())
    out = capsys.readouterr()
    assert rc == 0
    assert "SENTINEL-VALUE-123" not in out.out + out.err
    values = json.loads((tmp_path / "v" / "values.json").read_text())
    assert len(values) == 67 and set(values.values()) == {"SENTINEL-VALUE-123"}


def test_scan_aggregates_junk_only(tmp_path):
    files = {"viking://resources/a.md": f"x {T} {T} {C}", "viking://resources/b.md": f"u{U} 2026",
             "viking://resources/clean.md": "nothing", "viking://user/owner/memories/m.md": f"{T}"}
    rc = repair.main(["scan", "--vault", str(tmp_path), "--scope", "viking://resources",
                      "--label", "t"], api=FakeAPI(files=files))
    out = json.loads((tmp_path / "scan_t.json").read_text())
    assert rc == 0
    assert out["totals"] == {"20261026_132346_51d03e#xTTuSWRy": {"occ": 2, "files": 1},
                             "20261028_122904_44747d#0_Qw8vX_": {"occ": 1, "files": 1}}
    assert sorted(out["files"]) == ["viking://resources/a.md", "viking://resources/b.md"]


GS, PS = "20261026_132346_51d03e#xTTuSWRy", "20261028_122904_44747d#0_Qw8vX_"
CRED = "20261013_204404_9825527c#0fVOnDYb"


def seeded_vault(tmp_path, shaped=()):
    v = Vault(tmp_path)
    junk = load_junk(REPO / "scripts/ov_privacy_repair/junk_fields.txt")
    keys = [f"{t}#{f}" for t, f in junk]
    v.save_json("values.json", {k: "generated" if k == GS else "pdated_at:" if k == PS else "w"
                                for k in keys})
    v.save_json("snapshot_report.json", {k: {"group": junk[tuple(k.split("#"))], "len": 1,
                                             "present": True, "secret_shaped": k in shaped}
                                         for k in keys})
    return v


def test_delete_refuses_unlisted_and_secret_shaped(tmp_path):
    seeded_vault(tmp_path, shaped={PS})
    for ref in (CRED, PS):
        api = FakeAPI()
        rc = repair.main(["delete", "--vault", str(tmp_path), "--ref", ref, "--execute"], api=api)
        assert rc == 2 and not [c for c in api.calls if c[0] == "delete_field"]


def test_delete_dry_run_does_nothing(tmp_path):
    seeded_vault(tmp_path)
    api = FakeAPI()
    assert repair.main(["delete", "--vault", str(tmp_path), "--ref", GS], api=api) == 0
    assert api.calls == []


def test_delete_execute_logs_and_verifies(tmp_path):
    v = seeded_vault(tmp_path)
    api = FakeAPI()
    assert repair.main(["delete", "--vault", str(tmp_path), "--ref", GS, "--execute"], api=api) == 0
    assert api.calls == [("delete_field", G)]
    assert [r["ref"] for r in v.read_log("deleted.jsonl") if r["result"] == "deleted"] == [GS]


def test_restore_file_round_trips_tags():
    uri = "viking://resources/a.md"
    api = FakeAPI(files={uri: f"AI-{T} text"}, tags={uri: ["topic=adhd"]})
    r = repair.restore_file(api, uri, {G: "generated"})
    assert api.calls == [("write", uri, ["topic=adhd"])]
    assert api.files[uri] == "AI-generated text"
    assert r["status"] == "written" and r["replaced"] == 1 and r["tags_ok"] is True


def test_restore_file_skips_clean_file():
    uri = "viking://resources/a.md"
    api = FakeAPI(files={uri: f"only a credential {C}"})
    r = repair.restore_file(api, uri, {G: "generated"})
    assert r["status"] == "skipped" and api.calls == []


def test_restore_file_flags_bad_yaml():
    uri = "viking://resources/a.md"
    api = FakeAPI(files={uri: f"---\nkey: x{T}\n---\nbody\n"})
    assert repair.frontmatter_ok(api.files[uri]) is True
    r = repair.restore_file(api, uri, {G: ": ["})
    assert r["yaml_ok"] is False and r["status"] == "failed" and api.calls == []


def test_restore_file_checks_yaml_on_good_frontmatter():
    uri = "viking://resources/a.md"
    api = FakeAPI(files={uri: f"---\nstatus: saved\nu{U} 2026-11-06\n---\nbody\n"})
    r = repair.restore_file(api, uri, {P: "pdated_at:"})
    assert r["yaml_ok"] is True and r["status"] == "written"
    assert api.files[uri].startswith("---\nstatus: saved\nupdated_at: 2026-11-06\n")


def test_restore_scope_keeps_therapy_sessions_but_not_owner_sessions(tmp_path, capsys):
    v = seeded_vault(tmp_path)
    v.save_json("scan_baseline.json", {"files": {
        "viking://resources/areas/therapy/sessions/2026-10-30/transcript.md": {GS: 1},
        "viking://user/owner/sessions/s1/messages.md": {GS: 1}}})
    repair.main(["restore", "--vault", str(tmp_path), "--scope", "viking://resources",
                 "--scope", "viking://user"], api=FakeAPI())
    assert "1 files" in capsys.readouterr().out


class Raising404OV:
    def _req(self, method, path, params=None, body=None, raw=False):
        from ovclient import OVError
        raise OVError(f"{method} {path} -> 404: not found")


def test_privacy_api_treats_missing_target_as_gone():
    from privacy_api import PrivacyAPI
    api = PrivacyAPI(ov=Raising404OV())
    assert api.fields("20261028_122904_44747d") == []
    assert api.field_value(P) is None
    api.delete_field(P)  # already gone: must not raise


class SidecarFake(FakeAPI):
    def dirs(self, uri):
        return sorted({u.rsplit("/", 1)[0] for u in self.files
                       if u.startswith(uri + "/") and u.rsplit("/", 1)[0] != uri})

    def download(self, uri):
        if uri not in self.files:
            raise RuntimeError(f"GET /api/v1/content/download -> 404: File not found: {uri}")
        return self.files[uri].encode()

    def grep(self, uri, pattern, node_limit=10000):
        # the server's grep never scans directory sidecars
        res = super().grep(uri, pattern, node_limit)
        res["matches"] = [m for m in res["matches"] if not m["uri"].rsplit("/", 1)[1].startswith(".")]
        return res


def test_sidecars_finds_tokenized_abstracts(tmp_path):
    seeded_vault(tmp_path)
    files = {"viking://resources/.abstract.md": f"---\n{T}_by: x\n---\n",
             "viking://resources/areas/.overview.md": f"---\n{T}_by: x\n---\n",
             "viking://resources/areas/.abstract.md": "---\ngenerated_by: x\n---\n",
             "viking://resources/areas/x.md": "body"}
    rc = repair.main(["sidecars", "--vault", str(tmp_path), "--scope", "viking://resources",
                      "--label", "t"], api=SidecarFake(files=files))
    bad = json.loads((tmp_path / "sidecars_t.json").read_text())["bad"]
    assert rc == 1
    assert sorted(bad) == ["viking://resources/.abstract.md", "viking://resources/areas/.overview.md"]


class EnsureFake(SidecarFake):
    def __init__(self, files, busy_once=()):
        super().__init__(files=files)
        self.busy = set(busy_once)
        self.ensured = []

    def rm(self, uri):
        self.calls.append(("rm", uri))
        del self.files[uri]

    abstract_only = False

    def download(self, uri):
        if uri not in self.files:
            raise RuntimeError(f"GET /api/v1/content/download -> 404: File not found: {uri}")
        return self.files[uri].encode()

    def ensure_index(self, uri, fallback):
        if uri in self.busy:
            self.busy.discard(uri)
            raise RuntimeError("409 path_busy")
        self.ensured.append(uri)
        names = (".abstract.md",) if self.abstract_only else (".abstract.md", ".overview.md")
        for n in names:
            self.files[f"{uri}/{n}"] = "---\ngenerated_by: x\n---\nclean\n"


def test_fix_sidecars_deepest_first_saves_originals(tmp_path):
    v = seeded_vault(tmp_path)
    bad = {"viking://resources/areas/.abstract.md": {GS: 1},
           "viking://resources/areas/therapy/.overview.md": {GS: 1}}
    v.save_json("sidecars_baseline.json", {"checked": 4, "bad": bad})
    files = {u: f"---\n{T}_by: x\n---\nbody {u}\n" for u in bad}
    files["viking://resources/areas/therapy/.abstract.md"] = "---\ngenerated_by: x\n---\nok\n"
    api = EnsureFake(files, busy_once={"viking://resources/areas"})
    rc = repair.main(["fix-sidecars", "--vault", str(tmp_path), "--execute", "--retry-wait", "0"],
                     api=api)
    assert rc == 0
    assert api.ensured == ["viking://resources/areas/therapy", "viking://resources/areas"]
    assert ("rm", "viking://resources/areas/therapy/.abstract.md") not in api.calls
    saved = sorted(p.name for p in (tmp_path / "sidecar-orig").iterdir())
    assert len(saved) == 2
    assert "ov_privacy" not in api.files["viking://resources/areas/.abstract.md"]


def test_fix_sidecars_dry_run_touches_nothing(tmp_path):
    v = seeded_vault(tmp_path)
    v.save_json("sidecars_baseline.json", {"checked": 1, "bad": {
        "viking://resources/areas/.abstract.md": {GS: 1}}})
    api = EnsureFake({"viking://resources/areas/.abstract.md": f"{T}"})
    assert repair.main(["fix-sidecars", "--vault", str(tmp_path)], api=api) == 0
    assert api.calls == [] and api.ensured == []


def test_restore_file_does_not_wait_for_semantic_processing():
    uri = "viking://resources/a.md"
    api = FakeAPI(files={uri: f"AI-{T}"})
    repair.restore_file(api, uri, {G: "generated"})
    assert api.last_wait is False


def test_restore_file_writes_when_frontmatter_was_already_broken():
    uri = "viking://resources/a.md"
    api = FakeAPI(files={uri: f'---\nschedule: "0 16 * * 5" (friday)\nnote: {T}\n---\nbody\n'})
    r = repair.restore_file(api, uri, {G: "generated"})
    assert r["status"] == "written" and r["yaml_ok"] is False and r["yaml_preexisting_bad"] is True


def test_restore_file_fails_when_server_rewrites_the_path():
    uri = "viking://user/owner/memories/preferences/ameer akashe/x.md"
    api = FakeAPI(files={uri: f"AI-{T}"})
    api.rewrite_spaces = True
    r = repair.restore_file(api, uri, {G: "generated"})
    assert r["status"] == "failed" and "rewrote" in r["reason"]


def test_fix_sidecars_overview_not_yet_regenerated_is_pending_not_failed(tmp_path):
    # ensure_directory_index can rebuild only level 0; the server writes .overview.md later.
    v = seeded_vault(tmp_path)
    d = "viking://resources/lxe/phoneuse/tools"
    bad = {f"{d}/.abstract.md": {GS: 1}, f"{d}/.overview.md": {GS: 1}}
    v.save_json("sidecars_baseline.json", {"checked": 2, "bad": bad})
    api = EnsureFake({u: f"---\n{T}_by: x\n---\nbody\n" for u in bad})
    api.abstract_only = True
    rc = repair.main(["fix-sidecars", "--vault", str(tmp_path), "--execute", "--retry-wait", "0"],
                     api=api)
    rec = v.read_log("sidecars.jsonl")[-1]
    assert rc == 0
    assert rec["status"] == "ok" and rec["tokens_left"] == 0
    assert rec["pending"] == [".overview.md"]


class TreeOV:
    """fs/tree that honours level_limit, default 3, like the server."""

    def __init__(self, dirs):
        self.dir_uris = dirs

    def _req(self, method, path, params=None, body=None, raw=False):
        base = params["uri"].count("/")
        limit = int(params.get("level_limit", 3))
        return [{"uri": u, "isDir": True} for u in self.dir_uris
                if u.count("/") - base <= limit]


def test_privacy_api_dirs_lists_folders_below_the_default_depth():
    from privacy_api import PrivacyAPI
    deep = "viking://resources/lxe/phoneuse/bridge/main"  # depth 4 below resources
    api = PrivacyAPI(ov=TreeOV(["viking://resources/lxe", deep]))
    assert deep in api.dirs("viking://resources")


def _fix(tmp_path, api, scan="baseline"):
    return repair.main(["fix-sidecars", "--vault", str(tmp_path), "--from-scan", scan, "--execute",
                        "--retry-wait", "0"], api=api)


def test_fix_sidecars_rerun_keeps_the_saved_original(tmp_path):
    v = seeded_vault(tmp_path)
    d = "viking://resources/areas"
    v.save_json("sidecars_baseline.json", {"checked": 1, "bad": {f"{d}/.abstract.md": {GS: 1}}})
    api = EnsureFake({f"{d}/.abstract.md": f"---\n{T}_by: x\n---\norig\n"})
    _fix(tmp_path, api)
    (tmp_path / "sidecars.jsonl").unlink()  # force a second pass over the same dir
    _fix(tmp_path, api)
    saved = (tmp_path / "sidecar-orig" / urllib.parse.quote(f"{d}/.abstract.md", safe="")).read_text()
    assert "orig" in saved and T in saved


def test_fix_sidecars_rerun_after_rm_still_regenerates(tmp_path):
    # crash between rm and ensure: the sidecar is gone, and the rerun must still ensure the dir
    v = seeded_vault(tmp_path)
    d = "viking://resources/areas"
    v.save_json("sidecars_baseline.json", {"checked": 1, "bad": {f"{d}/.abstract.md": {GS: 1}}})
    api = EnsureFake({})
    assert _fix(tmp_path, api) == 0
    assert api.ensured == [d]


def test_fix_sidecars_skips_dirs_already_fixed(tmp_path):
    v = seeded_vault(tmp_path)
    d = "viking://resources/areas"
    v.save_json("sidecars_baseline.json", {"checked": 1, "bad": {f"{d}/.abstract.md": {GS: 1}}})
    v.append_log("sidecars.jsonl", {"dir": d, "status": "ok"})
    api = EnsureFake({f"{d}/.abstract.md": "---\ngenerated_by: x\n---\nclean\n"})
    assert _fix(tmp_path, api) == 0
    assert api.ensured == [] and not any(c[0] == "rm" for c in api.calls)


class FlakyDownload(SidecarFake):
    def download(self, uri):
        if uri.endswith("areas/.abstract.md"):
            raise RuntimeError("GET /api/v1/content/download -> 500: boom")
        return super().download(uri)


def test_sidecars_counts_a_server_error_as_a_failure_not_a_clean_dir(tmp_path):
    seeded_vault(tmp_path)
    files = {"viking://resources/areas/.abstract.md": "x", "viking://resources/areas/x.md": "b"}
    rc = repair.main(["sidecars", "--vault", str(tmp_path), "--scope", "viking://resources",
                      "--label", "t"], api=FlakyDownload(files=files))
    rep = json.loads((tmp_path / "sidecars_t.json").read_text())
    assert rc == 1
    assert rep["errors"] == ["viking://resources/areas/.abstract.md"]


def test_verify_fails_on_a_tokenized_sidecar(tmp_path):
    v = seeded_vault(tmp_path)
    v.append_log("deleted.jsonl", {"ref": GS, "result": "deleted"})
    files = {"viking://resources/areas/.abstract.md": f"---\n{T}_by: x\n---\n",
             "viking://resources/areas/x.md": "clean"}
    rc = repair.main(["verify", "--vault", str(tmp_path), "--scope", "viking://resources"],
                     api=SidecarFake(files=files))
    assert rc == 1


def test_sidecar_commands_skip_session_archives(tmp_path):
    v = seeded_vault(tmp_path)
    s = "viking://user/owner/sessions/abc"
    files = {f"{s}/.abstract.md": f"---\n{T}_by: x\n---\n", f"{s}/m.md": "b"}
    rc = repair.main(["sidecars", "--vault", str(tmp_path), "--scope", "viking://user/owner",
                      "--label", "t"], api=SidecarFake(files=files))
    assert rc == 0
    v.save_json("sidecars_baseline.json", {"checked": 1, "bad": {f"{s}/.abstract.md": {GS: 1}}})
    api = EnsureFake(dict(files))
    _fix(tmp_path, api)
    assert api.ensured == [] and not any(c[0] == "rm" for c in api.calls)
