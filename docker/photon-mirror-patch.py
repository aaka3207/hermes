#!/usr/bin/env python3
"""Keep the Photon sidecar's _MIRROR_FILES in step with what index.mjs imports.

On read-only installs, sidecar_paths.py mirrors the sidecar source onto the data
volume, copying only the files in _MIRROR_FILES. Upstream keeps adding .mjs
modules without listing them, so the mirrored sidecar crashes at startup with
ERR_MODULE_NOT_FOUND.

This checks the invariant rather than matching text: every local ./*.mjs module
index.mjs imports must be mirrored. An earlier string-anchored version silently
stopped applying when upstream reformatted the tuple on 2026-09-14. This one
no-ops if upstream fixes the list, and fails the build if it can't verify it.
"""
import importlib.util
import os
import re
import sys

DEFAULT_BASE = "/opt/hermes/plugins/platforms/photon"
TUPLE_RE = re.compile(r"_MIRROR_FILES\s*=\s*\(([^)]*)\)", re.S)
IMPORT_RE = re.compile(r"""from\s*["']\./([A-Za-z0-9._-]+\.mjs)["']""")


def fatal(message):
    print("FATAL: photon mirror patch: %s" % message, file=sys.stderr)
    return 1


def apply(base=DEFAULT_BASE):
    paths_file = os.path.join(base, "sidecar_paths.py")
    index_file = os.path.join(base, "sidecar", "index.mjs")
    absent = [p for p in (paths_file, index_file) if not os.path.exists(p)]
    if absent:
        return fatal("required file(s) missing: %s" % absent)

    with open(paths_file) as fh:
        source = fh.read()
    match = TUPLE_RE.search(source)
    if not match:
        return fatal("_MIRROR_FILES tuple not found in %s" % paths_file)
    current = re.findall(r"""["']([^"']+)["']""", match.group(1))
    if not current:
        return fatal("_MIRROR_FILES parsed as empty in %s" % paths_file)

    with open(index_file) as fh:
        imports = sorted(set(IMPORT_RE.findall(fh.read())))
    if not imports:
        return fatal("no local .mjs imports parsed from %s (parser stale?)" % index_file)

    missing = [name for name in imports if name not in current]
    if missing:
        replacement = "_MIRROR_FILES = (%s)  # hermes-patch: derived from index.mjs imports" % (
            ", ".join('"%s"' % name for name in current + missing))
        patched = source[:match.start()] + replacement + source[match.end():]
        try:
            compile(patched, paths_file, "exec")
        except SyntaxError as exc:
            return fatal("would produce invalid source: %s" % exc)
        with open(paths_file, "w") as fh:
            fh.write(patched)
        print("patched photon _MIRROR_FILES: added %s" % missing)

    # Verify by importing the module and reading the real attribute.
    spec = importlib.util.spec_from_file_location("_photon_sidecar_paths_check", paths_file)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        return fatal("sidecar_paths.py no longer imports: %s" % exc)
    final = list(getattr(module, "_MIRROR_FILES", ()))
    still_missing = [name for name in imports if name not in final]
    if still_missing:
        return fatal("still missing %s (have %s)" % (still_missing, final))

    print("photon mirror OK, every index.mjs import is mirrored:", imports)
    return 0


if __name__ == "__main__":
    sys.exit(apply())
