import json
import secrets
import threading
import time
from collections import OrderedDict
from typing import Any

MAX_ANALYSIS_DATA_BYTES = 1_000_000
MAX_STORED_ANALYSIS_BYTES = 8_000_000
MAX_STORED_ANALYSIS_RESULTS = 32
ANALYSIS_DATA_TTL_SECONDS = 900

_lock = threading.Lock()
_results: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_stored_bytes = 0


def _remove_result(reference: str) -> None:
    global _stored_bytes
    result = _results.pop(reference, None)
    if result is not None:
        _stored_bytes -= len(result[1])


def _remove_expired(now: float) -> None:
    expired = [
        reference
        for reference, (created_at, _) in _results.items()
        if now - created_at >= ANALYSIS_DATA_TTL_SECONDS
    ]
    for reference in expired:
        _remove_result(reference)


def store_analysis_data(data: Any) -> str:
    global _stored_bytes
    serialized = json.dumps(
        data, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    if len(serialized) > MAX_ANALYSIS_DATA_BYTES:
        raise ValueError(
            f"FHIR search result exceeds the {MAX_ANALYSIS_DATA_BYTES}-byte "
            "limit for direct sandbox analysis"
        )

    now = time.monotonic()
    reference = secrets.token_urlsafe(24)
    with _lock:
        _remove_expired(now)
        while (
            _results
            and (
                len(_results) >= MAX_STORED_ANALYSIS_RESULTS
                or _stored_bytes + len(serialized) > MAX_STORED_ANALYSIS_BYTES
            )
        ):
            _remove_result(next(iter(_results)))
        _results[reference] = (now, serialized)
        _stored_bytes += len(serialized)
    return reference


def get_analysis_data(reference: str) -> Any:
    now = time.monotonic()
    with _lock:
        _remove_expired(now)
        result = _results.get(reference)
        if result is None:
            raise ValueError(
                "FHIR result reference is unknown or expired; run the FHIR search again"
            )
        _results.move_to_end(reference)
        serialized = result[1]
    return json.loads(serialized)
