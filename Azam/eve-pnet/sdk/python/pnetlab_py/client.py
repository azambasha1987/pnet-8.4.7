from __future__ import annotations
import datetime
import email.utils
import json
import math
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .errors import (
    AuthenticationError,
    ETagMismatchError,
    PNetLabError,
    RateLimitError,
    ScopeDeniedError,
)
from .models import JobStatus, SizingResult, TokenInfo, WirelessLink, WirelessModel


def _parse_retry_after(val: str | None) -> int:
    if not val:
        return 1
    s = val.strip()
    if not s:
        return 1
    try:
        return max(0, int(s))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            delta = math.ceil((dt - datetime.datetime.now(datetime.timezone.utc)).total_seconds())
            return max(0, int(delta))
    except Exception:
        pass
    return 1


def _read_http_error(exc: urllib.error.HTTPError) -> tuple[dict[str, str], str, str, str]:
    try:
        resp_hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        err_raw = exc.read().decode("utf-8", errors="replace")
    finally:
        exc.close()
    err_code, err_msg, req_id = "", err_raw, resp_hdrs.get("x-request-id", "")
    try:
        j = json.loads(err_raw)
        e = j.get("error") if isinstance(j, dict) else None
        if isinstance(e, dict):
            err_code = str(e.get("code", ""))
            err_msg = str(e.get("message", err_raw))
            req_id = str(e.get("request_id", req_id))
    except Exception:
        pass
    return resp_hdrs, err_code, err_msg, req_id


def _map_http_error(
    exc: urllib.error.HTTPError,
    resp_hdrs: dict[str, str],
    err_code: str,
    err_msg: str,
    req_id: str,
) -> PNetLabError:
    if exc.code == 429:
        retry_after = _parse_retry_after(resp_hdrs.get("retry-after"))
        return RateLimitError(err_msg, retry_after=retry_after, request_id=req_id)
    if exc.code == 401:
        return AuthenticationError(err_msg, 401, err_code, req_id)
    if exc.code == 403:
        return ScopeDeniedError(err_msg, 403, err_code, req_id)
    if exc.code == 412:
        return ETagMismatchError(err_msg, 412, err_code, req_id)
    return PNetLabError(err_msg, exc.code, err_code, req_id)


class PNetLabClient:
    """Typed zero-dependency sync client for PNetLab Unified REST API v2.

    Supports Bearer pnl_pat_* scoped tokens, Idempotency-Key retries,
    ETag/If-Match optimistic concurrency, Retry-After 429 backoff, and
    custom CA bundles.
    """

    def __init__(
        self,
        address: str,
        token: str = "",
        *,
        verify: bool | str = True,
        timeout_s: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        self.address = address.rstrip("/")
        self.token = token
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._ssl_ctx: ssl.SSLContext | None = None
        if self.address.lower().startswith("https://"):
            if verify is False:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                self._ssl_ctx = ctx
            elif isinstance(verify, str):
                self._ssl_ctx = ssl.create_default_context(cafile=verify)

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        headers: dict[str, str] | None = None,
        raw_text: str | None = None,
        expect_json: bool = True,
    ) -> tuple[Any, dict[str, str]]:
        url = f"{self.address}{path}"
        hdrs = {"Accept": "application/json" if expect_json else "*/*"}
        if self.token:
            hdrs["Authorization"] = f"Bearer {self.token}"
        if headers:
            hdrs.update(headers)
        data: bytes | None = None
        if raw_text is not None:
            data = raw_text.encode("utf-8")
            hdrs.setdefault("Content-Type", "application/x-yaml")
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")

        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s, context=self._ssl_ctx) as resp:
                    resp_hdrs = {k.lower(): v for k, v in resp.headers.items()}
                    raw = resp.read()
                    if not raw:
                        return None, resp_hdrs
                    txt = raw.decode("utf-8", errors="replace")
                    if not expect_json:
                        return txt, resp_hdrs
                    parsed = json.loads(txt)
                    return parsed.get("data", parsed), resp_hdrs
            except urllib.error.HTTPError as exc:
                resp_hdrs, err_code, err_msg, req_id = _read_http_error(exc)
                if exc.code == 429 and attempt < self.max_retries:
                    retry_after = _parse_retry_after(resp_hdrs.get("retry-after"))
                    time.sleep(min(retry_after, 10))
                    continue
                raise _map_http_error(exc, resp_hdrs, err_code, err_msg, req_id) from exc
        raise PNetLabError("request exhausted retries")

    # --- Meta & Tokens v2 ---
    def openapi(self) -> dict[str, Any]:
        data, _ = self._request("GET", "/api/v2/openapi.json")
        return data

    def list_tokens(self, *, all_users: bool = False) -> list[TokenInfo]:
        q = "?all=1" if all_users else ""
        data, _ = self._request("GET", f"/api/v2/tokens{q}")
        return [TokenInfo.from_dict(x) for x in (data or [])]

    def create_token(
        self,
        name: str,
        *,
        preset: str = "",
        scopes: list[str] | None = None,
        expires_days: int = 30,
        lab_allowlist: list[str] | None = None,
        allowed_cidrs: list[str] | None = None,
        rpm_limit: int = 120,
        idempotency_key: str = "",
    ) -> tuple[TokenInfo, str]:
        payload: dict[str, Any] = {"name": name, "expires_days": expires_days, "rpm_limit": rpm_limit}
        if preset:
            payload["preset"] = preset
        if scopes:
            payload["scopes"] = scopes
        if lab_allowlist:
            payload["lab_allowlist"] = lab_allowlist
        if allowed_cidrs:
            payload["allowed_cidrs"] = allowed_cidrs
        hdrs = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        data, _ = self._request("POST", "/api/v2/tokens", body=payload, headers=hdrs)
        return TokenInfo.from_dict(data["item"]), str(data["token"])

    def rotate_token(self, token_id: str, grace_hours: int = 24) -> tuple[TokenInfo, str]:
        data, _ = self._request("POST", f"/api/v2/tokens/{urllib.parse.quote(token_id)}/rotate", body={"grace_hours": grace_hours})
        return TokenInfo.from_dict(data["item"]), str(data["token"])

    def revoke_token(self, token_id: str) -> None:
        self._request("DELETE", f"/api/v2/tokens/{urllib.parse.quote(token_id)}")

    # --- Labs, Sizing, Staging & Testbed ---
    def size_lab(self, spec: str, fmt: str = "pnet-yaml", hosts: list[dict[str, Any]] | None = None) -> SizingResult:
        data, _ = self._request("POST", "/api/v2/labs/size", body={"spec": spec, "format": fmt, "hosts": hosts or []})
        host_fit = data.get("host_fit") or []
        fits = bool(data.get("fits", all(h.get("fits_ksm", True) for h in host_fit) if host_fit else True))
        return SizingResult(
            raw_ram_mb=int(data.get("nominal_ram_mb") or data.get("raw_ram_mb") or 0),
            ksm_estimated_ram_mb=int(data.get("estimated_rss_mb") or data.get("ksm_estimated_ram_mb") or 0),
            total_vcpu=int(data.get("nominal_vcpu") or data.get("total_vcpu") or 0),
            fits=fits,
            raw=data,
        )

    def import_lab(self, spec: str, fmt: str = "pnet-yaml") -> dict[str, Any]:
        data, _ = self._request("POST", f"/api/v2/labs/import?format={urllib.parse.quote(fmt)}", raw_text=spec)
        return data

    def export_lab(self, lab_id: str, fmt: str = "pnet-yaml") -> str:
        data, _ = self._request("GET", f"/api/v2/labs/{urllib.parse.quote(lab_id)}/export?format={urllib.parse.quote(fmt)}", expect_json=False)
        return str(data or "")

    def get_staging(self, lab_id: str) -> tuple[dict[str, Any], str]:
        data, hdrs = self._request("GET", f"/api/v2/labs/{urllib.parse.quote(lab_id)}/staging")
        return data, hdrs.get("etag", "")

    def put_staging(self, lab_id: str, cfg: dict[str, Any], *, if_match: str = "") -> dict[str, Any]:
        hdrs = {"If-Match": if_match} if if_match else None
        data, _ = self._request("PUT", f"/api/v2/labs/{urllib.parse.quote(lab_id)}/staging", body=cfg, headers=hdrs)
        return data

    def get_testbed(self, session_id: str, fmt: str = "pyats") -> str:
        data, _ = self._request("GET", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/testbed?format={urllib.parse.quote(fmt)}", expect_json=False)
        return str(data or "")

    # --- CLI & Jobs ---
    def run_cli(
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
    ) -> JobStatus:
        path = f"/api/v2/sessions/{urllib.parse.quote(session_id)}/nodes/{urllib.parse.quote(node_id)}/cli"
        payload = {
            "commands": commands,
            "driver": driver if driver else vendor,
            "mode": mode,
            "parse": parse,
            "async": async_mode,
        }
        data, _ = self._request("POST", path, body=payload)
        return JobStatus.from_dict(data or {})

    def list_jobs(self, *, session_id: str = "", status: str = "", limit: int = 50) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if session_id:
            params["session_id"] = session_id
        if status:
            params["status"] = status
        q = urllib.parse.urlencode(params)
        data, _ = self._request("GET", f"/api/v2/jobs?{q}")
        return list(data or [])

    def get_job(self, job_id: str) -> JobStatus:
        data, _ = self._request("GET", f"/api/v2/jobs/{urllib.parse.quote(job_id)}")
        return JobStatus.from_dict(data or {})

    def cancel_job(self, job_id: str) -> None:
        self._request("DELETE", f"/api/v2/jobs/{urllib.parse.quote(job_id)}")

    # --- Token Policy, Exchange, Test & Audit ---
    def exchange_token(
        self,
        scopes: list[str],
        *,
        ttl_seconds: int = 900,
        name: str = "",
        lab_allowlist: list[str] | None = None,
        allowed_cidrs: list[str] | None = None,
    ) -> tuple[TokenInfo, str]:
        body: dict[str, Any] = {"scopes": scopes, "ttl_seconds": ttl_seconds}
        if name:
            body["name"] = name
        if lab_allowlist:
            body["lab_allowlist"] = lab_allowlist
        if allowed_cidrs:
            body["allowed_cidrs"] = allowed_cidrs
        data, _ = self._request("POST", "/api/v2/tokens/exchange", body=body)
        return TokenInfo.from_dict(data["item"]), str(data["token"])

    def test_token(
        self,
        token_id: str,
        method: str,
        path: str,
        *,
        lab_path: str = "",
        ip: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"method": method, "path": path}
        if lab_path:
            body["lab_path"] = lab_path
        if ip:
            body["ip"] = ip
        data, _ = self._request("POST", f"/api/v2/tokens/{urllib.parse.quote(token_id)}/test", body=body)
        return data or {}

    def get_token_audit(self, token_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        data, _ = self._request("GET", f"/api/v2/tokens/{urllib.parse.quote(token_id)}/audit?limit={limit}")
        return list(data or [])

    # --- Console Logs, Day-0 Bootstrap, NetEm, PCAP, L3 & Webhooks ---
    def get_console_log(self, session_id: str, node_id: str, *, tail: int = 0, since: int = 0) -> str:
        q = urllib.parse.urlencode({"tail": tail, "since": since})
        data, _ = self._request("GET", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/nodes/{urllib.parse.quote(node_id)}/console/log?{q}")
        return str((data or {}).get("log", ""))

    def bootstrap_session(self, session_id: str, nodes: list[dict[str, Any]], *, idempotency_key: str = "") -> dict[str, Any]:
        hdrs = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        data, _ = self._request("POST", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/bootstrap", body={"nodes": nodes}, headers=hdrs)
        return data or {}

    def get_link_condition(self, session_id: str, link_id: str) -> dict[str, Any]:
        data, _ = self._request("GET", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/condition")
        return data or {}

    def set_link_condition(self, session_id: str, link_id: str, condition: dict[str, Any]) -> dict[str, Any]:
        data, _ = self._request("PUT", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/condition", body=condition)
        return data or {}

    def toggle_link_condition(self, session_id: str, link_id: str, enabled: bool) -> dict[str, Any]:
        data, _ = self._request("PATCH", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/condition", body={"enabled": enabled})
        return data or {}

    def start_capture(self, session_id: str, link_id: str, *, iface: str = "", bpf: str = "", max_packets: int = 500, max_time_s: int = 300) -> dict[str, Any]:
        body: dict[str, Any] = {"bpf": bpf, "max_packets": max_packets, "max_time_s": max_time_s}
        if iface:
            body["iface"] = iface
        data, _ = self._request("POST", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/capture/start", body=body)
        return data or {}

    def stop_capture(self, session_id: str, link_id: str) -> dict[str, Any]:
        data, _ = self._request("POST", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/capture/stop")
        return data or {}

    def capture_status(self, session_id: str, link_id: str) -> dict[str, Any]:
        data, _ = self._request("GET", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/capture/status")
        return data or {}

    def list_wireless_pcaps(self) -> list[dict[str, Any]]:
        data, _ = self._request("GET", "/api/v2/wireless/pcap")
        return list(data or [])

    def download_pcap(self, session_id: str, link_id: str) -> bytes:
        url = f"{self.address}/api/v2/sessions/{urllib.parse.quote(session_id)}/links/{urllib.parse.quote(link_id)}/capture/pcap"
        hdrs = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        req = urllib.request.Request(url, headers=hdrs, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s, context=self._ssl_ctx) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            resp_hdrs, err_code, err_msg, req_id = _read_http_error(exc)
            raise _map_http_error(exc, resp_hdrs, err_code, err_msg, req_id) from exc
        except urllib.error.URLError as exc:
            raise PNetLabError(f"request failed: {exc.reason}") from exc

    def list_l3(self, session_id: str) -> list[dict[str, Any]]:
        data, _ = self._request("GET", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/layer3_addresses")
        return list(data or [])

    def clear_l3(self, session_id: str, *, node_id: str = "") -> None:
        q = f"?node_id={urllib.parse.quote(node_id)}" if node_id else ""
        self._request("DELETE", f"/api/v2/sessions/{urllib.parse.quote(session_id)}/layer3_addresses{q}")

    def list_webhooks(self) -> list[dict[str, Any]]:
        data, _ = self._request("GET", "/api/v2/webhooks")
        return list(data or [])

    def create_webhook(self, url: str, secret: str, events: list[str] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"url": url, "secret": secret, "events": events or ["*"]}
        data, _ = self._request("POST", "/api/v2/webhooks", body=body)
        return data or {}

    def delete_webhook(self, webhook_id: str) -> None:
        self._request("DELETE", f"/api/v2/webhooks/{urllib.parse.quote(webhook_id)}")

    # --- Wireless 2.0 ---
    def get_wireless_events(self, session_id: str) -> list[dict[str, Any]]:
        data, _ = self._request("GET", f"/api/v2/wireless/events/{urllib.parse.quote(session_id)}")
        return list(data or [])

    def get_wireless_heatmap(self, session_id: str, *, width: float = 1000, height: float = 600, step: float = 40) -> list[dict[str, Any]]:
        q = urllib.parse.urlencode({"width": width, "height": height, "step": step})
        data, _ = self._request("GET", f"/api/v2/wireless/heatmap/{urllib.parse.quote(session_id)}?{q}")
        return list(data or [])

    def list_wireless_l3(self, session_id: str) -> list[dict[str, Any]]:
        data, _ = self._request("GET", f"/api/v2/wireless/l3/{urllib.parse.quote(session_id)}")
        return list(data or [])

    def get_wireless_truth(self, session_id: str, *, node_id: str = "") -> list[dict[str, Any]]:
        q = f"?node_id={urllib.parse.quote(node_id)}" if node_id else ""
        data, _ = self._request("GET", f"/api/v2/wireless/truth/{urllib.parse.quote(session_id)}{q}")
        return list(data or [])

    def post_wireless_truth(
        self,
        session_id: str,
        node_id: str,
        *,
        role: str = "sta",
        authorized: bool = False,
        wpa_state: str = "",
        ssid: str = "",
        bssid: str = "",
        poll: bool = False,
        ifc: str = "wlan0",
        target: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "node_id": node_id,
            "role": role,
            "authorized": authorized,
            "poll": poll,
            "ifc": ifc,
        }
        if wpa_state:
            body["wpa_state"] = wpa_state
        if ssid:
            body["ssid"] = ssid
        if bssid:
            body["bssid"] = bssid
        if target:
            body["target"] = target
        data, _ = self._request("POST", f"/api/v2/wireless/truth/{urllib.parse.quote(session_id)}", body=body)
        return data or {}

    def get_wireless_truth_poller(self, session_id: str) -> list[dict[str, Any]]:
        data, _ = self._request("GET", f"/api/v2/wireless/truth/{urllib.parse.quote(session_id)}/poller")
        return list(data or [])

    def set_wireless_truth_poller(
        self,
        session_id: str,
        node_id: str,
        *,
        role: str = "sta",
        ifc: str = "wlan0",
        target: str = "",
        interval_s: int = 30,
        enabled: bool = True,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "node_id": node_id,
            "role": role,
            "ifc": ifc,
            "interval_s": interval_s,
            "enabled": enabled,
        }
        if target:
            body["target"] = target
        data, _ = self._request("PUT", f"/api/v2/wireless/truth/{urllib.parse.quote(session_id)}/poller", body=body)
        return data or {}

    def list_wireless_scenarios(self, session_id: str) -> list[dict[str, Any]]:
        data, _ = self._request("GET", f"/api/v2/wireless/scenarios/{urllib.parse.quote(session_id)}")
        return list(data or [])
    def get_wireless_model(self, session_id: str) -> WirelessModel:
        data, _ = self._request("GET", f"/api/v2/wireless/path-loss-model/{urllib.parse.quote(session_id)}")
        return WirelessModel.from_dict(data or {})

    def set_wireless_model(self, session_id: str, model: dict[str, Any]) -> WirelessModel:
        data, _ = self._request("PUT", f"/api/v2/wireless/path-loss-model/{urllib.parse.quote(session_id)}", body=model)
        return WirelessModel.from_dict(data or {})

    def list_wireless_links(self, session_id: str) -> list[WirelessLink]:
        data, _ = self._request("GET", f"/api/v2/wireless/links/{urllib.parse.quote(session_id)}")
        return [
            WirelessLink(
                ap_id=str(x.get("ap_id", "")),
                sta_id=str(x.get("sta_id", "")),
                rssi_dl_dbm=float(x.get("rssi_dl_dbm") or 0.0),
                snr_db=float(x.get("snr_db") or 0.0),
                auth_state=str(x.get("auth_state", "")),
                truth_verified=bool(x.get("truth_verified", False)),
                divergence_flag=bool(x.get("divergence_flag", False)),
            )
            for x in (data or [])
        ]

    def move_wireless_node(self, session_id: str, node_id: str, left: float, top: float) -> dict[str, Any]:
        path = f"/api/v2/wireless/nodes/{urllib.parse.quote(session_id)}/{urllib.parse.quote(node_id)}/position"
        data, _ = self._request("POST", path, body={"left": left, "top": top})
        return data or {}

    def record_wireless_scenario(self, session_id: str, name: str) -> dict[str, Any]:
        data, _ = self._request("POST", f"/api/v2/wireless/scenarios/{urllib.parse.quote(session_id)}/record", body={"name": name})
        return data or {}

    def stop_wireless_scenario(self, session_id: str) -> dict[str, Any]:
        data, _ = self._request("POST", f"/api/v2/wireless/scenarios/{urllib.parse.quote(session_id)}/stop")
        return data or {}

    def replay_wireless_scenario(self, session_id: str, scenario_id: str, speed: float = 1.0) -> dict[str, Any]:
        data, _ = self._request(
            "POST",
            f"/api/v2/wireless/scenarios/{urllib.parse.quote(session_id)}/replay",
            body={"scenario_id": scenario_id, "speed": speed},
        )
        return data or {}
