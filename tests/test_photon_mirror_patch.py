#!/usr/bin/env python3
"""Tests for docker/photon-mirror-patch.py. Pure stdlib:

    python3 tests/test_photon_mirror_patch.py

The _MIRROR_FILES line and the imports are verbatim from hermes-agent v0.22.5.
"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "photon_mirror_patch", os.path.join(ROOT, "docker", "photon-mirror-patch.py"))
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)

UPSTREAM_TUPLE = ('_MIRROR_FILES = ("index.mjs", "package.json", "package-lock.json", '
                  '"patch-spectrum-mixed-attachments.mjs")\n')
UPSTREAM_INDEX = ('import "./patch-spectrum-mixed-attachments.mjs";\n'
                  'import { a } from "./patch-spectrum-mixed-attachments.mjs";\n'
                  'import { b } from "./send-format.mjs";\n'
                  'import { c } from "./stream-staleness.mjs";\n')
FIXED_TUPLE = ('_MIRROR_FILES = ("index.mjs", "patch-spectrum-mixed-attachments.mjs", '
               '"send-format.mjs", "stream-staleness.mjs")\n')

failures = []


def check(name, ok):
    print("  %s %s" % ("PASS" if ok else "FAIL", name))
    if not ok:
        failures.append(name)


def run(paths_text=UPSTREAM_TUPLE, index_text=UPSTREAM_INDEX):
    """Returns (rc on first apply, rc on second apply, resulting source)."""
    with tempfile.TemporaryDirectory() as base:
        os.mkdir(os.path.join(base, "sidecar"))
        paths_file = os.path.join(base, "sidecar_paths.py")
        with open(paths_file, "w") as fh:
            fh.write(paths_text)
        with open(os.path.join(base, "sidecar", "index.mjs"), "w") as fh:
            fh.write(index_text)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            first = patch.apply(base)
            with open(paths_file) as fh:
                after_first = fh.read()
            second = patch.apply(base)
        with open(paths_file) as fh:
            after_second = fh.read()
    return first, second, after_first, after_second


# Control: the upstream fixture really has the bug this patch exists for.
check("control: upstream tuple lacks send-format.mjs", "send-format.mjs" not in UPSTREAM_TUPLE)

rc, rc2, after, again = run()
check("upstream shape is patched", rc == 0 and "send-format.mjs" in after and "stream-staleness.mjs" in after)
check("second run is a no-op", rc2 == 0 and after == again)

rc, _, after, _ = run(paths_text=FIXED_TUPLE)
check("upstream fix passes untouched", rc == 0 and after == FIXED_TUPLE)

check("missing tuple fails", run(paths_text="OTHER = 1\n")[0] == 1)
check("empty tuple fails", run(paths_text="_MIRROR_FILES = ()\n")[0] == 1)
check("no parsable imports fails", run(index_text="// nothing here\n")[0] == 1)
check("module that won't import fails", run(paths_text="import nonexistent_xyz\n" + UPSTREAM_TUPLE)[0] == 1)

with contextlib.redirect_stderr(io.StringIO()):
    check("missing files fail", patch.apply("/nonexistent-photon") == 1)

print("")
if failures:
    sys.exit("FAILED: %s" % failures)
print("all photon mirror patch tests passed")
