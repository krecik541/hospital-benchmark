import os
from typing import Any

import httpx


class BackendClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 20,
    ) -> None:
        self.base_url = (base_url or os.getenv(
            "BENCHMARK_BACKEND_URL", "http://localhost:8081/api/v1"
        )).rstrip("/")
        self.api_key = api_key or os.getenv("AGENT_API_KEY", "")
        self.timeout_seconds = timeout_seconds
        if not self.api_key:
            raise RuntimeError("AGENT_API_KEY must be configured")

    def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        try:
            response = httpx.post(
                f"{self.base_url}/tools/{tool_name}",
                json=arguments,
                headers={"X-Agent-Api-Key": self.api_key},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exception:
            status = exception.response.status_code
            raise RuntimeError(
                f"Benchmark backend rejected {tool_name} (HTTP {status})"
            ) from exception
        except httpx.RequestError as exception:
            raise RuntimeError(
                f"Could not reach benchmark backend for {tool_name}"
            ) from exception

    def close(self) -> None:
        return None
