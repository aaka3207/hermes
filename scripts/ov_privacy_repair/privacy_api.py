"""OpenViking owner-profile client: privacy fields, file attrs, fs delete.

Wraps scripts/ov_import/ovclient.OV and delegates content calls to it, so one
object serves the whole repair. Never logs keys or field values.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ov_import"))
from ovclient import OV, OVError  # noqa: E402

OWNER_CONF = Path(os.path.expanduser("~/.openviking/ovcli.conf.owner"))


def owner_ov():
    conf = json.loads(OWNER_CONF.read_text())
    return OV(url=conf["url"], api_key=conf["api_key"])


class PrivacyAPI:
    def __init__(self, ov=None):
        self.ov = ov or owner_ov()

    def _field_path(self, ref):
        return f"/api/v1/privacy-configs/session/{ref[0]}/field"

    def field_value(self, ref):
        try:
            res = self.ov._req("GET", self._field_path(ref), {"field": ref[1], "reveal": "true"})
        except OVError as e:
            if "-> 404" in str(e):
                return None
            raise OVError(f"field_value {ref[0]}#{ref[1]} failed") from None
        return res.get("value") if isinstance(res, dict) else None

    def fields(self, target):
        """Field names of one target; [] once the target is gone (deleting its last field removes it)."""
        try:
            res = self.ov._req("GET", f"/api/v1/privacy-configs/session/{target}/fields")
        except OVError as e:
            if "-> 404" in str(e):
                return []
            raise
        items = res.get("fields", res) if isinstance(res, dict) else res
        return [i["field"] if isinstance(i, dict) else i for i in items]

    def delete_field(self, ref):
        """Delete one field; a 404 means it is already gone."""
        try:
            self.ov._req("DELETE", self._field_path(ref), {"field": ref[1]})
        except OVError as e:
            if "-> 404" not in str(e):
                raise

    def tags(self, uri):
        return list(self.ov._req("GET", "/api/v1/fs/attrs", {"uri": uri})["attrs"]["tags"])

    def rm(self, uri):
        self.ov._req("DELETE", "/api/v1/fs", {"uri": uri})

    def dirs(self, uri):
        """Every directory below uri (not uri itself). fs/tree stops at 3 levels unless told otherwise."""
        res = self.ov._req("GET", "/api/v1/fs/tree", {"uri": uri, "directories_only": "true",
                                                      "node_limit": 100000, "level_limit": 100})
        return [n["uri"] for n in res if n.get("isDir")]

    def ensure_index(self, uri, fallback):
        """Regenerate a directory's sidecars. Raises OVError (409 when the path is busy)."""
        return self.ov._req("POST", "/api/v1/content/ensure_directory_index",
                            body={"uri": uri, "fallback_abstract": fallback, "wait": True})

    # delegated content calls
    def grep(self, uri, pattern, node_limit=10000):
        return self.ov.grep(uri, pattern, node_limit=node_limit)

    def download(self, uri):
        return self.ov.download(uri)

    def write(self, uri, content, mode="replace", tags=None, tag_mode="replace", wait=False):
        return self.ov.write(uri, content, mode=mode, tags=tags, tag_mode=tag_mode, wait=wait)
