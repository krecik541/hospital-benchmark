import json
import os
import queue
import subprocess
import threading
import time
import uuid
from typing import Any, BinaryIO

MAX_CODE_BYTES = 16_000
MAX_INPUT_BYTES = 1_000_000
MAX_OUTPUT_BYTES = 32_000
MAX_TIMEOUT_SECONDS = 12
RUNNER_IMAGE = os.getenv("CODE_RUNNER_IMAGE", "python:3.12.12-alpine3.21")

_RUNNER = r"""
import json
import sys

request = json.loads(sys.stdin.read())
data = request["data"]
code = request["code"]
exec(compile(code, "<agent-analysis>", "exec"), {"data": data})
"""


def _read_output(stream: BinaryIO, output_queue: queue.Queue[bytes | None]) -> None:
    try:
        while chunk := stream.read(4096):
            output_queue.put(chunk)
    finally:
        output_queue.put(None)


def _write_input(stream: BinaryIO, payload: bytes) -> None:
    try:
        stream.write(payload)
        stream.close()
    except BrokenPipeError:
        return


def _remove_container(name: str) -> None:
    try:
        result = subprocess.run(
            ["docker", "rm", "--force", "--volumes", name],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired as exception:
        raise RuntimeError("Timed out removing Python sandbox container") from exception
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace")
        if "No such container" not in message:
            raise RuntimeError(f"Could not remove Python sandbox container: {message.strip()}")


def run_python_analysis(code: str, data: Any) -> str:
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        raise ValueError(f"code exceeds {MAX_CODE_BYTES} bytes")

    payload = json.dumps(
        {"code": code, "data": data}, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    if len(payload) > MAX_INPUT_BYTES:
        raise ValueError(f"analysis input exceeds {MAX_INPUT_BYTES} bytes")

    container_name = f"hospital-agent-code-{uuid.uuid4().hex[:16]}"
    command = [
        "docker", "run", "--interactive", "--name", container_name,
        "--network=none", "--read-only", "--memory=128m", "--cpus=0.5",
        "--pids-limit=32", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--ulimit=cpu=10:10", "--ulimit=nofile=64:64", "--user=10000:10000",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=16m,uid=10000,gid=10000",
        RUNNER_IMAGE, "python", "-I", "-S", "-c", _RUNNER,
    ]

    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as exception:
        raise RuntimeError("Could not start Docker for the Python sandbox") from exception

    assert process.stdin is not None
    assert process.stdout is not None
    output_queue: queue.Queue[bytes | None] = queue.Queue(maxsize=1)
    threading.Thread(
        target=_write_input, args=(process.stdin, payload), daemon=True
    ).start()
    threading.Thread(
        target=_read_output, args=(process.stdout, output_queue), daemon=True
    ).start()

    output = bytearray()
    finished_reading = False
    deadline = time.monotonic() + MAX_TIMEOUT_SECONDS
    failure: RuntimeError | None = None

    try:
        while not finished_reading or process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failure = RuntimeError("Python sandbox exceeded its time limit")
                break
            try:
                chunk = output_queue.get(timeout=min(remaining, 0.1))
            except queue.Empty:
                continue
            if chunk is None:
                finished_reading = True
            else:
                output.extend(chunk)
                if len(output) > MAX_OUTPUT_BYTES:
                    failure = RuntimeError("Python sandbox exceeded its output limit")
                    break

        if failure is not None:
            if process.poll() is None:
                process.kill()
            raise failure

        return_code = process.wait(timeout=1)
        result = output.decode("utf-8", errors="replace").strip()
        if return_code != 0:
            raise RuntimeError(
                f"Python sandbox failed (exit {return_code}): {result[:1000]}"
            )
        return result or "(no output)"
    except subprocess.TimeoutExpired as exception:
        if process.poll() is None:
            process.kill()
        raise RuntimeError("Python sandbox exceeded its time limit") from exception
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=1)
        _remove_container(container_name)
