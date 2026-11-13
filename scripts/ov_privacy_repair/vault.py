"""Private on-disk store for captured privacy values and repair logs.

Directory mode 0700, every file mode 0600. Lives outside the repo.
"""
import json
import os
from pathlib import Path

DEFAULT_ROOT = Path(os.path.expanduser("~/.openviking/privacy-repair-20261113"))


class Vault:
    def __init__(self, root=DEFAULT_ROOT):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)

    def path(self, name):
        return self.root / name

    def _open(self, name, flags):
        fd = os.open(self.path(name), flags, 0o600)
        os.chmod(self.path(name), 0o600)
        return fd

    def save_text(self, name, text):
        """Write text to name (may include one subdirectory, created 0700)."""
        sub = self.path(name).parent
        if sub != self.root:
            sub.mkdir(exist_ok=True)
            os.chmod(sub, 0o700)
        fd = self._open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        with os.fdopen(fd, "w") as f:
            f.write(text)

    def save_json(self, name, obj):
        fd = self._open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f, indent=1, sort_keys=True)

    def load_json(self, name):
        return json.loads(self.path(name).read_text())

    def append_log(self, name, record):
        fd = self._open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")

    def read_log(self, name):
        if not self.path(name).exists():
            return []
        return [json.loads(line) for line in self.path(name).read_text().splitlines() if line]
