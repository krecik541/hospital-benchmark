import io
import subprocess
from types import SimpleNamespace

import pytest

from hospital_agent import code_runner


def test_code_runner_applies_isolation_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}

    class FakeProcess:
        stdin = None
        stdout = None

        def __init__(self) -> None:
            self.returncode = 0

        def poll(self) -> int:
            return 0

        def wait(self, timeout: int) -> int:
            return 0

    def fake_popen(command: list[str], **kwargs: object) -> FakeProcess:
        seen["command"] = command
        raise OSError("docker unavailable")

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError, match="Could not start Docker"):
        code_runner.run_python_analysis("print(len(data))", {"rows": [1]})

    command = seen["command"]
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--memory=128m" in command
    assert not any(part.startswith("--volume") or part == "-v" for part in command)


def test_code_runner_returns_bounded_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeProcess:
        def __init__(self) -> None:
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(b"42\n")
            self.returncode = 0

        def poll(self) -> int:
            return self.returncode

        def wait(self, timeout: int) -> int:
            return self.returncode

        def kill(self) -> None:
            self.returncode = -9

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: FakeProcess())
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stderr=b""),
    )

    assert code_runner.run_python_analysis("print(len(data))", {"rows": [1]}) == "42"


@pytest.mark.parametrize(
    ("code", "data"),
    [
        ("", {}),
        ("x" * (code_runner.MAX_CODE_BYTES + 1), {}),
        ("print(1)", {"large": "x" * code_runner.MAX_INPUT_BYTES}),
    ],
)
def test_code_runner_rejects_oversized_input(code: str, data: object) -> None:
    with pytest.raises(ValueError):
        code_runner.run_python_analysis(code, data)
