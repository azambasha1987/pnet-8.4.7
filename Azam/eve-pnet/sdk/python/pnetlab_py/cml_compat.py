"""Opt-in virl2_client compatibility shim so existing CML v2.11 scripts migrate in 1 import."""
from __future__ import annotations
from typing import Any

from .client import PNetLabClient


class _CompatLab:
    def __init__(self, client: PNetLabClient, lab_id: str) -> None:
        self._c = client
        self.id = lab_id

    def export(self) -> str:
        return self._c.export_lab(self.id, fmt="cml-yaml")

    def get_pyats_testbed(self) -> str:
        return self._c.get_testbed(self.id, fmt="pyats")

    def wireless_links(self):
        return self._c.list_wireless_links(self.id)

    def move_node(self, node_id: str, x: float, y: float):
        return self._c.move_wireless_node(self.id, node_id, x, y)


class ClientLibrary:
    """Drop-in subset of virl2_client.ClientLibrary backed by PNetLab REST API v2."""

    def __init__(self, url: str, token: str = "", ssl_verify: bool | str = True) -> None:
        self._client = PNetLabClient(url, token=token, verify=ssl_verify)

    def import_lab(self, topology: str) -> _CompatLab:
        data = self._client.import_lab(topology, fmt="cml-yaml")
        return _CompatLab(self._client, str(data.get("id", "1")))

    def size_lab(self, topology: str) -> dict[str, Any]:
        return self._client.size_lab(topology, fmt="cml-yaml").raw
