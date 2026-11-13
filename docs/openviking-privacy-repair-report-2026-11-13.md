# OpenViking privacy-field repair: report, 2026-11-13

This is the report back on the Hermes repair brief. It holds no field values. Every value and every original byte is in the local vault, `~/.openviking/privacy-repair-20261113/` (mode 0700, files 0600).

- Tool: `scripts/ov_privacy_repair/`
- Plan: `docs/superpowers/plans/2026-11-13-openviking-privacy-field-repair.md`
- Server: ov.aakashe.org, v0.5.4. I did not upgrade it.

## Backup

`/data/backups/openviking/ov-data-pre-privacy-repair-20261113.tgz` on the home server. It is 59 MB and has 16,829 entries, 313 of them under `privacy/session`.

## Fields

- **Deleted:** 67 junk fields, 28 in group A and 39 in group B. The list is `scripts/ov_privacy_repair/junk_fields.txt`. The per-field log, `deleted.jsonl` in the vault, shows 67 of 67 `deleted`, and a read after each deletion confirmed the field was gone.
- **Kept on purpose:** three ambiguous refs, `e883a8#nV_TDlDj`, `171444_81f6d1#E0JlFBto` and `164725_a6e14c#7Oae32xj`. Their values could be real data, so I did not delete them.
- **Real credentials:** none touched. 154 fields remain.
- **The values that looked like credentials:**
  - I checked every group A value that looked like a credential before deletion.
  - Each was 6–13 characters long, so they are placeholders, not live keys.
  - No value matched the secret-shape check.

## Files

These are the counts from the baseline scan before the repair:

| Scope | Tokens | Files |
|---|---|---|
| resources | 384 | 186 |
| memories | 67 | 41 |
| peers | 2 | 2 |

- **Repaired:** all 229 files. Over three passes, 440 tokens were replaced.
- **Verified:** a grep of all three scopes after the repair finds 0 tokens that point at a deleted field.
- **Skipped on purpose:** session archives under `viking://user/owner/sessions/`. Their tokens now point at deleted fields, and the vault holds the values if they are ever needed.

## Directory summaries (`.abstract.md` / `.overview.md`)

- **The raw bytes held the token.** The summaries were not byte-clean: `generated_by:` was stored as `{{ov_privacy:…xTTuSWRy}}_by:`, which makes the YAML invalid.
- **105 folders rebuilt.** The server will not rewrite or reindex a malformed summary, so for each folder I did this:
  1. Saved the original to the vault.
  2. Removed both summary files.
  3. Ran `ensure_directory_index`, which rebuilds the abstract.
  4. Ran `reindex mode=semantic_and_vectors recursive=true`, which rebuilds the overview.
- **Result:**
  - The final verify finds 0 tokens in 585 summary files, and none are unreadable.
  - The server log shows no "malformed sidecar" lines from 18:02 to 18:15 UTC, a window that covers the last rebuilds.
  - A control write containing the old junk words was stored without tokens and then removed.

## Server behaviours found

1. `content/write` rewrites spaces to underscores in the target path and writes a new file there. `fs/mv` keeps the spaces.
   - A restore of `preferences/ameer akashe/*.md` therefore created copies in `ameer_akashe/`.
   - I moved the 4 copies back with `fs/mv` and removed the alias folder.
   - The tool now fails loudly when the stored path differs from the requested one.
2. After `fs/mv`, `fs/attrs.tags` reads `[]`. Neither `set_tags`, which reports success, nor `reindex` with tags brings the tags back.
   - The 4 moved preference files (`task_management`, `agent_workflow`, `application_workflow`, `career_storytelling`) are untagged.
   - Their `MEMORY_FIELDS` still say `memory_type: preferences`.
   - 7 other preference files were untagged before this repair.
3. `fs/tree` stops at 3 levels unless you pass `level_limit`. Grep stops at 10 levels, and the deepest file is 8, so the file repair was complete.
4. The privacy matcher cache kept a deleted field active for up to about an hour.
   - During that hour 3 event memories got their tokens back.
   - A rerun after the hour fixed them.
5. `ensure_directory_index` never creates a missing `.overview.md`. Only a semantic reindex does.

## For Hermes to do

1. Delete `/opt/data/cache/scratch/priv_values.json` and `token_hits.json`. The first holds about 154 real secrets in plaintext.
2. Update the OpenViking status page in Notion. The privacy pollution is repaired, except for the session archives.
3. In ov-steward, drop the note that this is "display-only, read-layer masking". The stored bytes were affected.
4. The v0.5.5 upgrade is unblocked from this side.
