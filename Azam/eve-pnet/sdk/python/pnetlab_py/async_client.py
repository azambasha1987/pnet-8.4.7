from __future__ import annotations
import asyncio
from typing import Any

from .client import PNetLabClient


class AsyncPNetLabClient:
    """Async wrapper over PNetLabClient using thread offloading (zero mandatory deps)."""

    def __init__(self, address: str, token: str = "", **kwargs: Any) -> None:
        self._sync = PNetLabClient(address, token=token, **kwargs)

    async def openapi(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.openapi)

    async def list_tokens(self, *, all_users: bool = False):
        return await asyncio.to_thread(self._sync.list_tokens, all_users=all_users)

    async def run_cli(
        self,
        session_id: str,
        node_id: str,
        commands: list[str],
        *,
        vendor: str = "auto",
        driver: str | None = None,
        mode: str = "exec",
        parse: str = "none",
        async_mode: bool = False,
    ):
        return await asyncio.to_thread(
            self._sync.run_cli,
            session_id,
            node_id,
            commands,
            vendor=vendor,
            driver=driver,
            mode=mode,
            parse=parse,
            async_mode=async_mode,
        )

    async def size_lab(self, spec: str, fmt: str = "pnet-yaml", hosts=None):
        return await asyncio.to_thread(self._sync.size_lab, spec, fmt, hosts)

    async def list_wireless_links(self, session_id: str):
        return await asyncio.to_thread(self._sync.list_wireless_links, session_id)

    async def move_wireless_node(self, session_id: str, node_id: str, left: float, top: float):
        return await asyncio.to_thread(self._sync.move_wireless_node, session_id, node_id, left, top)
