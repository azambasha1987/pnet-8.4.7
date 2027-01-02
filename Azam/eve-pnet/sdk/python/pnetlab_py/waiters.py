from __future__ import annotations
import time
from typing import Callable, TypeVar

T = TypeVar("T")


def wait_for_condition(
    fn: Callable[[], T | None],
    timeout_s: float = 120.0,
    interval_s: float = 1.0,
    desc: str = "condition",
) -> T:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            res = fn()
            if res is not None and res is not False:
                return res
        except Exception as exc:
            last_err = exc
        time.sleep(interval_s)
    msg = f"Timed out waiting for {desc} after {timeout_s:.1f}s"
    if last_err is not None:
        raise TimeoutError(f"{msg} (last error: {last_err})") from last_err
    raise TimeoutError(msg)


def wait_for_job(client: object, job_id: str, timeout_s: float = 120.0, interval_s: float = 0.5):
    def _poll():
        st = client.get_job(job_id)  # type: ignore[attr-defined]
        if st.state in ("succeeded", "completed", "failed", "canceled", "cancelled", "error", "interrupted"):
            return st
        return None

    return wait_for_condition(_poll, timeout_s=timeout_s, interval_s=interval_s, desc=f"job {job_id}")
