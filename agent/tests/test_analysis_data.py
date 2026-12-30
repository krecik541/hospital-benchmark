import time

import pytest

from hospital_agent import analysis_data


def test_analysis_data_is_available_by_opaque_reference() -> None:
    data = {"resourceType": "Bundle", "entry": [{"secret": "not-in-the-handle"}]}

    reference = analysis_data.store_analysis_data(data)

    assert "not-in-the-handle" not in reference
    assert analysis_data.get_analysis_data(reference) == data


def test_analysis_data_reference_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    now = time.monotonic()
    monkeypatch.setattr(analysis_data.time, "monotonic", lambda: now)
    reference = analysis_data.store_analysis_data({"entry": []})
    monkeypatch.setattr(
        analysis_data.time,
        "monotonic",
        lambda: now + analysis_data.ANALYSIS_DATA_TTL_SECONDS + 1,
    )

    with pytest.raises(ValueError, match="unknown or expired"):
        analysis_data.get_analysis_data(reference)


def test_analysis_data_rejects_payloads_larger_than_sandbox_limit() -> None:
    data = {"too_large": "x" * analysis_data.MAX_ANALYSIS_DATA_BYTES}

    with pytest.raises(ValueError, match="exceeds"):
        analysis_data.store_analysis_data(data)
