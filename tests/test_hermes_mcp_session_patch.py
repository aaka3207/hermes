#!/usr/bin/env python3
"""Tests for docker/hermes-mcp/session_id_patch.py. Pure stdlib:

    python3 tests/test_hermes_mcp_session_patch.py

The fixture is upstream server.py at the pinned commit 6998b10, byte-identical
to the copy in the deployed bridge (sha256 5cfa3edc...).
"""
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "hermes_mcp_server_6998b10.py")
spec = importlib.util.spec_from_file_location(
    "session_id_patch", os.path.join(ROOT, "docker", "hermes-mcp", "session_id_patch.py"))
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)

failures = []


def check(name, ok):
    print("  %s %s" % ("PASS" if ok else "FAIL", name))
    if not ok:
        failures.append(name)


def quiet_apply(path):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return patch.apply(path)


with tempfile.TemporaryDirectory() as tmp:
    target = os.path.join(tmp, "server.py")
    shutil.copy(FIXTURE, target)

    check("applies to upstream 6998b10", quiet_apply(target) == 0)
    with open(target) as fh:
        patched = fh.read()
    check("result compiles", compile(patched, target, "exec") is not None)
    check("uuid imported", "\nimport uuid\n" in patched)
    check("generates mcp- id", 'session_id = "mcp-" + uuid.uuid4().hex[:16]' in patched)
    check("async return carries session_id", '"session_id": session_id}' in patched)
    check("description tells callers to reuse it", "Reuse it for every follow-up" in patched)

    check("rerun is a no-op", quiet_apply(target) == 0)
    with open(target) as fh:
        check("rerun leaves file unchanged", fh.read() == patched)

    drifted = os.path.join(tmp, "drifted.py")
    with open(FIXTURE) as fh:
        text = fh.read()
    with open(drifted, "w") as fh:
        fh.write(text.replace("if not async_mode:", "if async_mode is False:"))
    check("fails when an anchor drifts", quiet_apply(drifted) == 1)
    with open(drifted) as fh:
        check("drifted file left untouched", "import uuid" not in fh.read())

    check("fails on missing file", quiet_apply(os.path.join(tmp, "nope.py")) == 1)

print("%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)
