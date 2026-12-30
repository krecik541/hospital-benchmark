import httpx
import pytest

from hospital_agent.analysis_data import get_analysis_data
from hospital_agent.backend import BackendClient
from hospital_agent.tools import create_agent_tools, create_code_tool, create_fhir_tools


def test_backend_client_sends_key_and_tool_name(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"resourceType": "Bundle", "entry": []})

    client = BackendClient(
        base_url="http://backend.test/api/v1",
        api_key="test-key",
    )
    transport = httpx.MockTransport(handle)

    def mocked_post(url: str, **kwargs: object) -> httpx.Response:
        with httpx.Client(transport=transport) as http_client:
            return http_client.post(url, **kwargs)

    monkeypatch.setattr(httpx, "post", mocked_post)
    client.invoke("search_observations", {"patientId": "p-1"})

    assert len(requests) == 1
    assert requests[0].url.path == "/api/v1/tools/search_observations"
    assert requests[0].headers["X-Agent-Api-Key"] == "test-key"


def test_tool_closures_call_their_own_endpoints() -> None:
    calls = []

    class FakeBackend:
        def invoke(self, tool_name: str, arguments: dict[str, object]) -> dict[str, object]:
            calls.append((tool_name, arguments))
            return {
                "resourceType": "Bundle",
                "entry": [{"resource": {"resourceType": "Observation", "id": "obs-1"}}],
            }

    tools = {tool.name: tool for tool in create_fhir_tools(FakeBackend())}
    patient_search = tools["search_patients"].invoke({"patient_id": "p-1"})
    observation_search = tools["search_observations"].invoke(
        {
            "patient_id": "p-2",
            "code": "http://loinc.org|718-7",
            "date_from": "2024-01-01",
            "date_to": "2024-01-31",
            "category": "laboratory",
            "sort": "date_desc",
        }
    )
    assert set(patient_search) == {"data_ref", "record_count", "expires_in_seconds"}
    assert set(observation_search) == {"data_ref", "record_count", "expires_in_seconds"}
    assert observation_search["record_count"] == 1
    assert get_analysis_data(observation_search["data_ref"]) == {
        "resourceType": "Bundle",
        "entry": [{"resource": {"resourceType": "Observation", "id": "obs-1"}}],
    }
    assert calls == [
        ("search_patients", {"patientId": "p-1"}),
        (
            "search_observations",
            {
                "patientId": "p-2",
                "code": "http://loinc.org|718-7",
                "dateFrom": "2024-01-01",
                "dateTo": "2024-01-31",
                "category": "laboratory",
                "sort": "date_desc",
            },
        ),
    ]


def test_python_tool_transfers_referenced_fhir_data_without_model_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = {"resourceType": "Bundle", "entry": [{"id": "only-in-agent-memory"}]}

    class FakeBackend:
        def invoke(self, tool_name: str, arguments: dict[str, object]) -> dict[str, object]:
            return data

    search_tool = {tool.name: tool for tool in create_fhir_tools(FakeBackend())}[
        "search_observations"
    ]
    search_result = search_tool.invoke({"patient_id": "p-1"})
    received = {}
    monkeypatch.setattr(
        "hospital_agent.tools.run_python_analysis",
        lambda code, tool_data: received.update(code=code, data=tool_data) or "ok",
    )

    result = create_code_tool().invoke(
        {"code": "print(len(data['entry']))", "data_ref": search_result["data_ref"]}
    )

    assert "only-in-agent-memory" not in str(search_result)
    assert received == {
        "code": "print(len(data['entry']))",
        "data": data,
    }
    assert result == "ok"


def test_search_tools_expose_only_resource_relevant_filters() -> None:
    class FakeBackend:
        def invoke(self, tool_name: str, arguments: dict[str, object]) -> str:
            return tool_name

    tools = {tool.name: tool for tool in create_fhir_tools(FakeBackend())}
    observation_fields = tools["search_observations"].args_schema.model_fields
    medication_fields = tools["search_medicationrequests"].args_schema.model_fields
    administration_fields = (
        tools["search_medicationadministrations"].args_schema.model_fields
    )
    goal_fields = tools["search_goals"].args_schema.model_fields

    assert {"date_from", "date_to", "code", "category", "status", "sort"} <= set(
        observation_fields
    )
    assert "medication_code" not in observation_fields
    assert {"medication_code", "intent", "category"} <= set(medication_fields)
    assert "verification_status" not in medication_fields
    assert {"date_from", "date_to", "code", "status"} <= set(administration_fields)
    assert {"date_from", "date_to", "category", "status"} <= set(goal_fields)
    assert "code" not in goal_fields


def test_new_search_tools_map_to_fhir_request_field_names() -> None:
    calls = []

    class FakeBackend:
        def invoke(self, tool_name: str, arguments: dict[str, object]) -> str:
            calls.append((tool_name, arguments))
            return tool_name

    tools = {tool.name: tool for tool in create_fhir_tools(FakeBackend())}
    tools["search_medicationadministrations"].invoke({
        "patient_id": "p-1",
        "date_from": "2024-01-01",
        "code": "rxnorm|123",
    })
    tools["search_goals"].invoke({
        "patient_id": "p-1",
        "date_to": "2024-12-31",
        "status": "active",
    })

    assert calls == [
        (
            "search_medicationadministrations",
            {"patientId": "p-1", "dateFrom": "2024-01-01", "code": "rxnorm|123"},
        ),
        (
            "search_goals",
            {"patientId": "p-1", "dateTo": "2024-12-31", "status": "active"},
        ),
    ]


def test_agent_toolset_includes_sandbox_by_default_but_not_writes() -> None:
    tools = {tool.name for tool in create_agent_tools(BackendClient(api_key="test-key"))}

    assert "run_python_analysis" in tools
    assert "create_observation" not in tools


def test_agent_toolset_can_disable_sandbox() -> None:
    tools = {
        tool.name
        for tool in create_agent_tools(
            BackendClient(api_key="test-key"), include_code=False
        )
    }

    assert "run_python_analysis" not in tools


def test_backend_client_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="AGENT_API_KEY"):
        BackendClient(api_key="")
