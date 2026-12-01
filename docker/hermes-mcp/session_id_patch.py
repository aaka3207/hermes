#!/usr/bin/env python3
"""Give every hermes_ask call a session_id, and tell the caller what it is.

Upstream hermes-mcp forwards `session_id` only when the caller passes one.
Without it the gateway invents an `api-<random>` session that the bridge never
reports, so a follow-up call starts with no history, and the answer from an
async job that timed out can't be reached later.

This patch makes hermes_ask generate `mcp-<16 hex>` when no session_id is given:
  - sync calls append the id to the answer, but only when it was generated;
  - async calls return it next to job_id, and hermes_check already reports it
    because the job stores it.
The tool description is updated so callers know to reuse the id.

String-anchored on purpose: every anchor must match exactly once or the build
fails, so an upstream change can't make the patch silently stop applying.
Rerunning on a patched file is a no-op.
"""
import importlib.util
import os
import sys

MARKER = "# hermes-patch: session-id"

EDITS = [
    (
        "import threading\n",
        "import threading\nimport uuid\n",
    ),
    (
        "  session_id: Optional. Pass the same id across multiple calls in one chat\n"
        "    to let Hermes remember prior steps (e.g. draft -> refine -> save).\n",
        "  session_id: Optional. Pass the same id across multiple calls in one chat\n"
        "    to let Hermes remember prior steps (e.g. draft -> refine -> save).\n"
        "    If omitted, one is generated: sync answers end with a\n"
        "    `[hermes-mcp session_id: ...]` line and async calls return it next to\n"
        "    `job_id`. Reuse it for every follow-up in the same conversation.\n",
    ),
    (
        "    - `session_id` if the caller supplied one\n",
        "    - `session_id` (the caller's, or the one generated for the call)\n",
    ),
    (
        "        # HermesError propagates; FastMCP wraps any Exception in ToolError.\n"
        "        if not async_mode:\n"
        "            return client.ask(prompt, session_id=session_id, toolsets=toolsets)\n",
        "        # HermesError propagates; FastMCP wraps any Exception in ToolError.\n"
        "        generated = not session_id  " + MARKER + "\n"
        "        if generated:\n"
        "            session_id = \"mcp-\" + uuid.uuid4().hex[:16]\n"
        "        if not async_mode:\n"
        "            answer = client.ask(prompt, session_id=session_id, toolsets=toolsets)\n"
        "            if generated:\n"
        "                answer += (\n"
        "                    f\"\\n\\n[hermes-mcp session_id: {session_id} \"\n"
        "                    \"(pass it to continue this conversation)]\"\n"
        "                )\n"
        "            return answer\n",
    ),
    (
        "        return json.dumps({\"job_id\": job.job_id, \"status\": \"pending\"})\n",
        "        return json.dumps(\n"
        "            {\"job_id\": job.job_id, \"status\": \"pending\", \"session_id\": session_id}\n"
        "        )\n",
    ),
]


def fatal(message):
    print("FATAL: hermes-mcp session_id patch: %s" % message, file=sys.stderr)
    return 1


def default_target():
    spec = importlib.util.find_spec("hermes_mcp")
    if spec is None or not spec.submodule_search_locations:
        return None
    return os.path.join(list(spec.submodule_search_locations)[0], "server.py")


def apply(path):
    if not path or not os.path.exists(path):
        return fatal("server.py not found (%r)" % path)
    with open(path) as fh:
        source = fh.read()

    if MARKER in source:
        print("hermes-mcp session_id patch already applied:", path)
        return 0

    for old, new in EDITS:
        count = source.count(old)
        if count != 1:
            return fatal("anchor matched %d times, expected 1:\n%s" % (count, old))
        source = source.replace(old, new)

    try:
        compile(source, path, "exec")
    except SyntaxError as exc:
        return fatal("would produce invalid source: %s" % exc)
    with open(path, "w") as fh:
        fh.write(source)
    print("hermes-mcp session_id patch applied:", path)
    return 0


if __name__ == "__main__":
    sys.exit(apply(sys.argv[1] if len(sys.argv) > 1 else default_target()))
