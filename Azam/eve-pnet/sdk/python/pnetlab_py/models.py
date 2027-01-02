from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class TokenInfo:
    id: str
    name: str
    prefix: str
    status: str = "active"
    scopes: list[str] = field(default_factory=list)
    expires_at: int = 0
    rpm_limit: int = 120

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TokenInfo":
        return cls(
            id=str(d.get("id", "")),
            name=str(d.get("name", "")),
            prefix=str(d.get("prefix", "")),
            status=str(d.get("status", "active")),
            scopes=list(d.get("scopes") or []),
            expires_at=int(d.get("expires_at") or 0),
            rpm_limit=int(d.get("rpm_limit") or 120),
        )


@dataclass(slots=True)
class JobStatus:
    id: str
    state: str
    output: str = ""
    parsed: Any = None
    error: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "JobStatus":
        results = d.get("results")
        output_val = d.get("output")
        if output_val is None:
            if isinstance(results, list):
                raw_lines = [
                    str(r.get("raw"))
                    for r in results
                    if isinstance(r, dict) and r.get("raw") not in (None, "")
                ]
                output = "\n".join(raw_lines)
            else:
                output = ""
        else:
            output = str(output_val)

        parsed = d.get("parsed")
        if parsed is None and isinstance(results, list):
            parsed_items = [
                r["parsed"]
                for r in results
                if isinstance(r, dict) and r.get("parsed") is not None
            ]
            if len(parsed_items) == 1:
                parsed = parsed_items[0]
            elif parsed_items:
                parsed = parsed_items

        error = str(d.get("error") or "")
        if not error and isinstance(results, list):
            for r in results:
                if isinstance(r, dict) and r.get("error"):
                    error = str(r["error"])
                    break

        state = str(d.get("status") or d.get("state") or "queued")
        return cls(
            id=str(d.get("id", "")),
            state=state,
            output=output,
            parsed=parsed,
            error=error,
        )


@dataclass(slots=True)
class WirelessModel:
    band: str = "5"
    channel_width_mhz: int = 20
    path_loss_exp_n: float = 2.8
    tx_dbm_ap: float = 20.0
    noise_floor_dbm: float = -95.0
    psc_only: bool = False
    dfs_enabled: bool = True
    obstacles: list[dict[str, Any]] = field(default_factory=list)
    per_node_overrides: dict[str, Any] = field(default_factory=dict)
    version: int = 1

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "WirelessModel":
        return cls(
            band=str(d.get("band", "5")),
            channel_width_mhz=int(d.get("channel_width_mhz") or 20),
            path_loss_exp_n=float(d.get("path_loss_exp_n") or 2.8),
            tx_dbm_ap=float(d.get("tx_dbm_ap") or 20.0),
            noise_floor_dbm=float(d.get("noise_floor_dbm") or -95.0),
            psc_only=bool(d.get("psc_only", False)),
            dfs_enabled=bool(d.get("dfs_enabled", True)),
            obstacles=list(d.get("obstacles") or []),
            per_node_overrides=dict(d.get("per_node_overrides") or {}),
            version=int(d.get("version") or 1),
        )


@dataclass(slots=True)
class WirelessLink:
    ap_id: str
    sta_id: str
    rssi_dl_dbm: float = 0.0
    snr_db: float = 0.0
    auth_state: str = ""
    truth_verified: bool = False
    divergence_flag: bool = False


@dataclass(slots=True)
class SizingResult:
    raw_ram_mb: int
    ksm_estimated_ram_mb: int
    total_vcpu: int
    fits: bool
    raw: dict[str, Any] = field(default_factory=dict)
