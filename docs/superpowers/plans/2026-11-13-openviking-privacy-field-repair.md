# OpenViking Privacy-Field Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the 67 junk session-privacy fields from the OpenViking server, then restore the plaintext they replaced in resources and memories. Real credentials stay untouched.

**Architecture:** A small Python tool in `scripts/ov_privacy_repair/` reuses `scripts/ov_import/ovclient.py`. It has five subcommands, and each one prints a dry run unless `--execute` is given:
- `snapshot` saves the junk values to a vault outside the repo, mode 0600.
- `scan` counts the tokens per field.
- `delete` removes the fields.
- `restore` rewrites the affected files.
- `verify` checks the result.

Values never go to stdout, logs or git. Only refs, lengths and verdicts are printed.

**Tech Stack:** Python 3 stdlib plus PyYAML 6.0.3 (already installed), pytest 9. OpenViking v0.5.4 HTTP API at `ov.aakashe.org`, using the owner key in `~/.openviking/ovcli.conf.owner`.

**Spec:**
- Hermes's brief `openviking-privacy-pollution-brief-20261113.md`. It lives on the Hermes side and is not in this repo.
- The corrections from this session, folded into Global Constraints below. Where they differ, the constraints win.

## Global Constraints

- Every subcommand that changes data is a dry run unless `--execute` is passed. The default prints what it would do.
- Field values never appear in stdout, stderr, exceptions, log files, commits or OpenViking. Output names fields as `target#field` with `len=N`.
- The vault lives at `~/.openviking/privacy-repair-20261113/`. It is a directory with mode 0700, and every file inside has mode 0600. Its `values.json` holds **only** the 67 refs in `junk_fields.txt`, never all 221 fields.
- Only refs listed in `scripts/ov_privacy_repair/junk_fields.txt` may be deleted or restored. Any ref whose value `secret_shaped()` flags is refused, even if it is listed.
- These three ambiguous refs are excluded and must not appear in `junk_fields.txt`: `20261025_142726_e883a8#nV_TDlDj`, `20261025_171444_81f6d1#E0JlFBto`, `20261027_164725_a6e14c#7Oae32xj`.
- Restore only replaces tokens whose field has **already been deleted**. Restoring a live field is pointless, because the write sanitizer would swap the value straight back.
- Restore scopes: `viking://resources` and `viking://user/owner/memories`, plus any other `viking://user/` file the scan finds outside `sessions/`. `viking://user/owner/sessions` is out of scope. The vault keeps its values, so it can be repaired later.
- Do not touch the `ameer akashe/` preferences pin, `ov.conf` or `custom-memory/`. Do not start the v0.5.5 upgrade during this plan.
- Use the owner profile (`~/.openviking/ovcli.conf.owner`). The CLI's default profile has the same key today, but scripts load `.owner` explicitly.
- Grep and scan only within a scope (`viking://resources`, `viking://user/...`). A bare `viking://` root returns zero matches and looks falsely clean.
- Every live step that changes data waits for the user's explicit go at the checkpoint marked **STOP**.
- Commits go directly to `main`, which is allowed in this repo.

## Review Focus

1. **Values containing newlines or regex metacharacters** (`ntn_…\n`, `+%Y-%m-%dT%H:%M:%SZ`, `$…`): restore must insert the exact bytes. Tested in Task 1 (`test_restore_preserves_exact_value_bytes`).
2. **A file holding tokens for both junk and real-credential fields:** only the junk tokens change, and the credential tokens stay byte-identical. Tested in Task 1 (`test_restore_leaves_other_refs`).
3. **A placeholder-looking value that is really a live key** (`ntn_` or `sk-` prefix with full length): refused before deletion. Tested in Task 1 (`test_secret_shaped_*`). The snapshot report in Task 2 shows the verdict per ref.
4. **Content write with `tag_mode: replace` and no tags may clear a file's tags:** restore reads the tags from `/api/v1/fs/attrs` before writing, passes them back explicitly, and compares them afterwards. Tested in Task 4 (`test_restore_file_round_trips_tags`).
5. **A crash part-way through restore:** reruns must be idempotent. A file with no deleted-ref tokens left is a no-op, and the log records it as `skipped`. Tested in Task 4 (`test_restore_file_skips_clean_file`).

---

## File Structure

- `scripts/ov_privacy_repair/tokens.py`: pure code. Token regex, `find_refs`, `restore_text`.
- `scripts/ov_privacy_repair/classify.py`: pure code. `secret_shaped(value)`.
- `scripts/ov_privacy_repair/vault.py`: the 0700/0600 vault, plus JSON and JSONL read/write.
- `scripts/ov_privacy_repair/privacy_api.py`: the owner-profile client. Privacy routes, attrs, fs delete.
- `scripts/ov_privacy_repair/repair.py`: CLI with the `snapshot | scan | delete | restore | verify` subcommands.
- `scripts/ov_privacy_repair/junk_fields.txt`: the 67 refs, one per line, as `group<TAB>target#field`. No values.
- `tests/test_ov_privacy_repair.py`: all unit tests, run with fakes (no network).

---

### Task 1: Token and classification core

**Files:**
- Create: `scripts/ov_privacy_repair/tokens.py`, `scripts/ov_privacy_repair/classify.py`, `scripts/ov_privacy_repair/junk_fields.txt`
- Test: `tests/test_ov_privacy_repair.py`

**Interfaces:**
- Produces:
  - `Ref = tuple[str, str]`, meaning `(target_key, field)`.
  - `TOKEN_RE: re.Pattern` matches `{{ov_privacy:owner:viking://~/privacy/session/<target>#/values/<field>}}`, with group `target` = `[^#}]+` and group `field` = `[^}]+`.
  - `find_refs(text: str) -> collections.Counter[Ref]`
  - `restore_text(text: str, values: dict[Ref, str]) -> tuple[str, int]`, which returns the new text and the number of tokens replaced.
  - `secret_shaped(value: str) -> bool`
  - `load_junk(path) -> dict[Ref, str]`, which maps each ref to its group `"A"` or `"B"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_ov_privacy_repair.py`. Add `sys.path.insert(0, <repo>/scripts/ov_privacy_repair)` as in `tests/test_ov_import_build.py`.

```python
T = "{{ov_privacy:owner:viking://~/privacy/session/20261026_132346_51d03e#/values/xTTuSWRy}}"
U = "{{ov_privacy:owner:viking://~/privacy/session/20261028_122904_44747d#/values/0_Qw8vX_}}"
C = "{{ov_privacy:owner:viking://~/privacy/session/20261013_204404_9825527c#/values/0fVOnDYb}}"
G = ("20261026_132346_51d03e", "xTTuSWRy"); P = ("20261028_122904_44747d", "0_Qw8vX_")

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
```

- [ ] **Step 2: Run the tests and check they fail.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q`. Expected: an ImportError on `tokens`.

- [ ] **Step 3: Implement `tokens.py` and `classify.py`.**
  - `restore_text` uses `TOKEN_RE.sub` with a function. Never do string-format substitution on the value.
  - `secret_shaped` returns False if the stripped value contains any of these placeholder markers (case-insensitive): `xxx`, `your`, `here`, `example`, `...`, `fixture`, `test`, `<`, `$`, `dummy`, `placeholder`.
  - Otherwise it returns True when either of these holds:
    - the value starts with `ntn_`, `secret_`, `sk-`, `sk_`, `ghp_`, `github_pat_`, `xox`, `AKIA` or `eyJ`, and has ≥24 characters after the prefix;
    - the value has ≥32 characters, all in `[A-Za-z0-9_\-+/=]`, and includes at least one uppercase letter, one lowercase letter and one digit.
  - In every other case it returns False.

- [ ] **Step 4: Write `junk_fields.txt`.** Write 67 lines, each `group<TAB>target#field`. These are Hermes's refs with the short target suffixes expanded to the full keys from `privacy_tree`.
  - **Group A (28):**
    - `20261031_132543_323524#ocZDziWU`
    - `20261025_142726_e883a8#GFYyMFxn`
    - `20261027_094225_83cd40#0W_mO2tw`
    - `20261026_132346_51d03e#xTTuSWRy`
    - `20261028_122904_44747d#0_Qw8vX_`
    - `20261026_083741_d180ba#YWg44ivR`
    - `20261101_115810_740b5f#o3hPStoq`
    - `20261030_084330_d86b0c#8VO0a1tq`
    - `20261030_084330_d86b0c#EcLCxZ1K`
    - `20261024_135550_048231#EBjsFup0`
    - `20261027_130505_1c0675#8uqtPsCw`
    - `20261025_142726_e883a8#rl5BeCvH`
    - `20261027_121247_6c4ce4#v81h6PkE`
    - `20261027_094225_83cd40#Hf6iEWP0`
    - `20261027_094225_83cd40#9g716Obi`
    - `20261027_121247_6c4ce4#jMsCX_XQ`
    - `20261103_120214_c8006b#NQ2YZtoR`
    - `20261030_084330_d86b0c#ytjLRezD`
    - `20261026_131946_fc4d2a#rcjmSRgI`
    - `20261028_132113_139a65#VkCte3qH`
    - `20261030_084330_d86b0c#fOoktvJa`
    - `20261031_132543_323524#YLg4vu0F`
    - `20261026_091601_a3560f#71qiJrQ2`
    - `20261026_131946_fc4d2a#Y5d2epKX`
    - `20261028_132113_139a65#Wo2FPA-p`
    - `20261030_084330_d86b0c#YpWUMAg1`
    - `20261030_084330_d86b0c#bqcnCykl`
    - `20261031_132543_323524#5d3yD0_L`
  - **Group B (39):**
    - `20261027_094225_83cd40`: `5X2z8boW`, `aanXNkm4`, `jjRSXhjl`
    - `20261101_150232_add3e5`: `XJnb2LDi`, `RvGycu7f`, `_auTKb-0`, `lAR0q0fe`, `DOPk4WJE`, `nO7rKPlB`, `7pT4zG32`, `O3IZMmKt`, `r1_LNnFh`, `yel2XxV9`, `APTkA95r`
    - `20261026_083741_d180ba`: `FQ99XPsu`, `GcnFkbwZ`
    - `20261030_084330_d86b0c`: `CA4Ra3I3`, `TZK5JtQr`, `FTxpW_U-`, `_osn4xG-`, `8IqkRjiK`
    - `20261101_115810_740b5f`: `UiAcRlcz`
    - `20261101_121017_5a9418`: `y-6gXxdo`, `dDsJq55x`
    - `20261025_094557_3821f1`: `5nYz4AyP`, `7t0K66uO`
    - `20261027_083353_045eeb`: `kWeg8sbr`
    - `20261101_140842_a9456d`: `gBN1fZYY`
    - `20261028_111907_e7b904`: `owjtTpda`
    - `20261028_132113_139a65`: `ZN7c3vcm`
    - `20261027_193245_8dae99`: `C_7ADGyB`
    - `20261028_085128_54dc11`: `Geg_eW_z`
    - `20261030_123027_8fee10`: `CfMoObvZ`
    - `20261101_170724_694b18`: `8i381Gfz`
    - `20261031_132543_323524`: `KN5HOKgR`, `QlwZxoNl`
    - `20261025_142726_e883a8`: `R6_Yzdh4`
    - `20261027_121247_6c4ce4`: `Stj4uRaX`
    - `claude-code-bridge-test-20261103`: `564Vwysh`

- [ ] **Step 5: Run the tests and check they pass.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q`. Expected: 7 passed.

- [ ] **Step 6: Commit** with message `feat(ov-privacy-repair): token restore and secret-shape classifier`.

---

### Task 2: Vault, privacy client and `snapshot` (live, read-only)

**Files:**
- Create: `scripts/ov_privacy_repair/vault.py`, `scripts/ov_privacy_repair/privacy_api.py`, `scripts/ov_privacy_repair/repair.py`
- Test: `tests/test_ov_privacy_repair.py`

**Interfaces:**
- Consumes: `load_junk`, `secret_shaped` from Task 1, and `OV` from `scripts/ov_import/ovclient.py`.
- Produces:
  - `Vault(root: Path = ~/.openviking/privacy-repair-20261113)`, with methods:
    - `.save_json(name, obj)` and `.load_json(name) -> obj`
    - `.append_log(name, record: dict)`
    - `.path(name) -> Path`
    - Every file it creates has mode 0600, and the directory has mode 0700.
  - `PrivacyAPI(ov: OV)`, with methods:
    - `.field_value(ref) -> str | None`, via `GET /api/v1/privacy-configs/session/{target}/field?field=&reveal=true`. Returns None on 404.
    - `.fields(target) -> list[str]`, via `GET …/{target}/fields`
    - `.delete_field(ref)`, via `DELETE …/{target}/field?field=`
    - `.tags(uri) -> list[str]`, via `GET /api/v1/fs/attrs` and then `["attrs"]["tags"]`
    - `.rm(uri)`, via `DELETE /api/v1/fs?uri=`
  - `owner_ov() -> OV` builds the client from `~/.openviking/ovcli.conf.owner`.
  - `repair.py snapshot` writes `values.json` (ref string → value) and `snapshot_report.json`, where each ref string maps to `{group, len, secret_shaped, present}`. It prints the report table with no values.

- [ ] **Step 1: Write the failing tests.**
  - `test_vault_permissions`: using a `tmp_path` vault, `save_json` produces a file with `stat.S_IMODE == 0o600` in a directory with mode 0o700.
  - `test_snapshot_never_prints_values`: use a fake `PrivacyAPI` that returns `"SENTINEL-VALUE-123"` for every ref. Run `snapshot` through `main(["snapshot", "--vault", tmp])` with `capsys`. Assert that `"SENTINEL-VALUE-123"` appears in neither the captured stdout nor stderr, and that `values.json` holds it.

- [ ] **Step 2: Run the tests and check they fail.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q -k "vault or snapshot"`. Expected: an ImportError.

- [ ] **Step 3: Implement the three modules.**
  - `repair.main(argv, api=None)` takes an injectable `api` for tests.
  - The `snapshot` command has no `--execute`, because it only reads.
  - If any listed ref returns `present=False` or `secret_shaped=True`, `snapshot` exits with code 2 and prints those refs.

- [ ] **Step 4: Run the tests and check they pass.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q`. Expected: 9 passed.

- [ ] **Step 5: Live snapshot.** Run `python3 scripts/ov_privacy_repair/repair.py snapshot`. Expected: 67 rows, all `present=True` and `secret_shaped=False`, exit 0. Then `stat -f %Lp ~/.openviking/privacy-repair-20261113/values.json` should print `600`.

- [ ] **Step 6: Commit** with message `feat(ov-privacy-repair): vault and read-only snapshot`.

**STOP:** show the user the snapshot table (ref, group, len, verdict) and get a go before Task 3.

---

### Task 3: Server backup (user-run) and `scan` baseline

**Files:**
- Modify: `scripts/ov_privacy_repair/repair.py` (add `scan`)
- Test: `tests/test_ov_privacy_repair.py`

**Interfaces:**
- Consumes: `find_refs` (Task 1), and `Vault`, `owner_ov` (Task 2). From `ovclient.OV`: `grep(uri, pattern, node_limit=…)` and `download(uri)`.
- Produces: `repair.py scan --scope URI [--scope URI…]`, which writes `scan_<label>.json` with:
  - `{"files": {uri: {ref_str: count}}, "totals": {ref_str: {"occ": n, "files": m}}}`
  - The file list comes from `grep(scope, "ov_privacy", node_limit=10000)`.
  - Counts come from `find_refs` run over the raw `download` bytes, and only junk refs are kept.
  - The command prints the totals per scope.

- [ ] **Step 1: The user takes a server backup.** Coolify has no backup for service volumes, and this session has no SSH, so the user runs these on the home server:

```bash
docker volume ls --format '{{.Name}}' | grep -i ov-data
docker run --rm -v <that-volume>:/d:ro -v /data/backups/openviking:/b alpine \
  tar czf /b/ov-data-pre-privacy-repair-20261113.tgz -C /d .
ls -lh /data/backups/openviking/ov-data-pre-privacy-repair-20261113.tgz
```

  Expected: a non-empty tarball. The volume holds content, vector index and privacy store alike, so it is the rollback for the whole plan. Note the tarball size in the log.

- [ ] **Step 2: Write the failing test.** `test_scan_aggregates_junk_only`: use a fake OV whose `grep` returns two URIs and whose `download` returns synthetic bytes holding junk token `G` ×2, junk token `P` ×1 and credential token `C` ×1. Assert that `totals == {"2026…51d03e#xTTuSWRy": {"occ": 2, "files": 1}, "2026…44747d#0_Qw8vX_": {"occ": 1, "files": 1}}` and that `C` is absent.

- [ ] **Step 3: Run the test and check it fails.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q -k scan`. Expected: the test fails because the `scan` subcommand is missing.

- [ ] **Step 4: Implement `scan`.** The grep result format is the line-oriented one shown in this session. Extract URIs as lines that start with `viking://` and keep only that prefix, deduplicated.

- [ ] **Step 5: Run the tests and check they pass.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q`. Expected: 10 passed.

- [ ] **Step 6: Live baseline.** Run `python3 scripts/ov_privacy_repair/repair.py scan --scope viking://resources --scope viking://user/owner/memories --label baseline`. Expected totals near Hermes's figures: resources ≈400 occurrences in 191 files, memories ≈71 in 43. A difference of more than 10% must be explained before continuing.

- [ ] **Step 7: Commit** with message `feat(ov-privacy-repair): scoped token scan`.

---

### Task 4: `delete` and `restore`

**Files:**
- Modify: `scripts/ov_privacy_repair/repair.py` (add `delete`, `restore`, `verify`)
- Test: `tests/test_ov_privacy_repair.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `repair.py delete --ref REF [--ref REF…] | --group A|B [--execute]`
    - It refuses any ref that is not in `junk_fields.txt` or has `secret_shaped=True` in `snapshot_report.json`.
    - For each ref it calls `delete_field`, checks that `field_value(ref)` is now None and that `fields(target)` no longer lists it, then appends `{ref, ts, result}` to `deleted.jsonl`.
  - `restore_file(api, ov, uri, values) -> dict` returns `{uri, status: "written"|"skipped"|"failed", replaced: n, tags_ok: bool, yaml_ok: bool|None}`. In order, it:
    1. downloads the raw text;
    2. runs `restore_text` with only the refs listed in `deleted.jsonl`;
    3. if `n == 0`, returns `skipped`;
    4. reads `tags(uri)` before the write;
    5. writes with `ov.write(uri, text, mode="replace", tags=<before>, tag_mode="replace", wait=True)`;
    6. downloads again and asserts that no deleted ref remains;
    7. compares tags;
    8. when the file starts with `---\n`, parses the frontmatter with `yaml.safe_load`.
  - `repair.py restore --scope URI… | --uri URI… [--execute]` uses the scan file list and appends each result to `restore.jsonl`.
  - `repair.py verify --scope URI…` reruns `scan` with the label `after` and lists any deleted refs that still have tokens. It exits with code 1 if any remain.

- [ ] **Step 1: Write the failing tests.**
  - `test_delete_refuses_unlisted_and_secret_shaped`: with a fake API, run `delete --ref <a credential ref> --execute` and `delete --ref <listed ref marked secret_shaped> --execute`. Assert exit code 2 and that `delete_field` is never called.
  - `test_delete_dry_run_does_nothing`: running without `--execute` must not call `delete_field`.
  - `test_restore_file_round_trips_tags`: the fake starts with tags `["topic=adhd"]`. After `restore_file`, the fake's `write` must have received `tags=["topic=adhd"]`, and `tags_ok` must be True.
  - `test_restore_file_skips_clean_file`: content with no deleted-ref tokens returns `status == "skipped"` and `write` is not called.
  - `test_restore_file_flags_bad_yaml`: restored frontmatter `---\nupdated_at: [\n---\n` returns `yaml_ok is False` and `status == "failed"`.

- [ ] **Step 2: Run the tests and check they fail.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q -k "delete or restore"`. Expected: 5 failures.

- [ ] **Step 3: Implement `delete`, `restore_file`, `restore` and `verify`.** Process files one at a time. A `failed` file is logged and processing continues. The command exits with code 1 if any file failed.

- [ ] **Step 4: Run the tests and check they pass.** Run `python3 -m pytest tests/test_ov_privacy_repair.py -q`. Expected: 15 passed.

- [ ] **Step 5: Commit** with message `feat(ov-privacy-repair): gated delete, restore, verify`.

---

### Task 5: Pilot — two fields, one file, one control write (live)

**Files:** none new. This task operates live and adds `pilot.md` to the vault for its notes.

**STOP:** get the user's go before Step 1.

- [ ] **Step 1: Delete the two pilot fields.** Run `repair.py delete --ref 20261026_132346_51d03e#xTTuSWRy --ref 20261028_122904_44747d#0_Qw8vX_ --execute`. Expected: both refs log `deleted`, and `fields()` no longer lists them.

- [ ] **Step 2: Check the sidecar, with no rewrite.**
  1. Wait 70 seconds for the matcher cache to refresh.
  2. Read `viking://resources/areas/.abstract.md` through the OpenViking MCP `read` tool. Expected: line 2 is `generated_by:`.
  3. Trigger a listing of `viking://` with `ov.ls("viking://")`.
  4. Pull 50 lines of Coolify logs for service `waw5ghezsp84k9ytyqcnsqi1`, container `openviking`. Expected: no `Malformed directory abstract` line timestamped after the ls call.

  If the sidecar still fails, stop the task and tell the user. That would mean the sidecars do hold tokens on disk, and Task 7 then has to rebuild them.

- [ ] **Step 3: Restore one file.** Run `repair.py restore --uri viking://resources/library/bookmarks/2026-11-06-furniture-buying-white-label-dupes-finds-by-ryn.md --execute`. Expected:
  - `status=written`, `replaced≥1`, `tags_ok=True`, `yaml_ok=True`;
  - the raw download shows `updated_at: 2026-11-06`.

- [ ] **Step 4: Control write.**
  1. Write `viking://resources/archive/test/privacy-repair-control.md` containing the lines `generated`, `updated_at: 2026-11-13` and `context tokens holding expired api_key API_KEY`.
  2. Download it raw. Expected: `generated` and `updated_at:` come back as plain text. `context`, `tokens` and the rest still come back as tokens, because those fields are not yet deleted. That proves the matcher picked up the deletion.
  3. Remove the file with `api.rm(...)`.

- [ ] **Step 5: Report to the user.** Include the deletion log, the sidecar result, the before/after bytes of the restored file's line 4, and the control-write result.

**STOP:** get the user's go before Task 6.

---

### Task 6: Full deletion and restore (live)

**Files:** none. This task operates live.

- [ ] **Step 1: Delete the rest of Group A.** Run `repair.py delete --group A --execute`. The two pilot refs are skipped because they are already in `deleted.jsonl`. Expected: 26 new `deleted` entries.

- [ ] **Step 2: Delete Group B.** Run `repair.py delete --group B --execute`. Expected: 39 `deleted` entries, 67 in total.

- [ ] **Step 3: Dry-run the restore.** Wait 70 seconds, then run `repair.py restore --scope viking://resources --scope viking://user/owner/memories` with no `--execute`. Expected: the file count matches the baseline scan, and no file is listed under `sessions/`.

- [ ] **Step 4: Run the restore for real.** Run the same command with `--execute`. Expected: no `failed` entries. Any failure is investigated before Task 7. Do not retry blindly.

- [ ] **Step 5: Restore the stragglers.** Restore any `viking://user/` files the baseline scan found outside `owner/memories` and `owner/sessions`, by passing each URI with `--uri`.

---

### Task 7: Indexes, verification, records

**Files:**
- Modify: `/Users/ameerakashe/.claude/projects/-Users-ameerakashe-Documents-repos-hermes/memory/openviking-v0-5-4-live-v0-5-5-pending-2026-11-13.md`

- [ ] **Step 1: Verify.** Run `repair.py verify --scope viking://resources --scope viking://user/owner/memories`. Expected: exit 0, with zero deleted-ref tokens remaining.

- [ ] **Step 2: Rebuild the indexes.** Run `POST /api/v1/content/reindex {"uri": "viking://resources", "mode": "semantic_and_vectors", "recursive": true, "force": true, "wait": false}`, then the same for `viking://user/owner/memories`. Use `ensure_directory_index` with a one-line `fallback_abstract` only on a directory that Task 5 Step 2 found still failing.

- [ ] **Step 3: Check the logs.** Wait for the reindex tasks to finish (`ov.task(id)` returns `completed`). Then pull 300 lines of Coolify logs. Expected: zero `Malformed directory abstract` and zero `Ignoring malformed sidecar` lines after the reindex.

- [ ] **Step 4: Repeat the control write from Task 5 Step 4.** Expected: every Group A word comes back as plaintext. Remove the file afterwards.

- [ ] **Step 5: Records and cleanup.**
  1. Update the memory file with what was deleted and restored, the scan totals before and after, and the backup path. Mark the session archives as still to repair, with their values kept in the vault.
  2. Give the user a message for Hermes: the repair is done, delete `/opt/data/cache/scratch/priv_values.json` and `token_hits.json`, update the Notion status page, and stop logging the "display-only" note in ov-steward.
  3. Ask the user whether to delete the vault now or keep it until the session-archive decision is made.

---

## Rollback

- **A wrong deletion:** `POST /api/v1/privacy-configs/session/{target}/activate {"version": <previous>}`. This brings back every field of that target, junk included.
- **Damaged content:** use the tarball from Task 3 Step 1. Stop the service, restore the volume, then start it again. That needs the user's approval and host access.
- **One bad restored file:** the vault holds the junk values, so the file can be rewritten from its pre-restore download. `restore_file` logs the URI before writing, so the scope can be rerun or the file restored by hand from the tarball.
