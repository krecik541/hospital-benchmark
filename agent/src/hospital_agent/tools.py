from collections.abc import Callable
from typing import Any, Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from hospital_agent.analysis_data import get_analysis_data, store_analysis_data
from hospital_agent.backend import BackendClient
from hospital_agent.code_runner import run_python_analysis

FHIR_SEARCH_TOOLS = {
    "search_patients": "Find synthetic patients by ID or demographics.",
    "search_encounters": (
        "Search one patient's encounters. Filter by inclusive service date range, status, "
        "FHIR encounter class (class_code) or visit type code (type_code)."
    ),
    "search_conditions": (
        "Search one patient's conditions by inclusive onset-date range, code, clinical status, "
        "or verification status. A code may be a FHIR token such as "
        "'http://snomed.info/sct|44054006'."
    ),
    "search_observations": (
        "Search one patient's observations by inclusive effective date range, status, category, "
        "or exact FHIR code token (system|code, for example 'http://loinc.org|718-7'). "
        "Use sort='date_desc' for newest-first results."
    ),
    "search_medicationrequests": (
        "Search one patient's medication requests by inclusive authored-on date range, "
        "medication code, status, medication category, or intent."
    ),
    "search_medicationadministrations": (
        "Search one patient's medication administration records by inclusive effective-time "
        "range, medication code, or administration status. These records indicate documented "
        "administration, not necessarily ongoing medication use."
    ),
    "search_procedures": (
        "Search one patient's procedures by inclusive performed-date range, code, category, "
        "or status."
    ),
    "search_diagnosticreports": (
        "Search one patient's diagnostic reports by inclusive report date range, code, "
        "category, or status."
    ),
    "search_documentreferences": (
        "Search one patient's document references by inclusive document date range, status, "
        "category, or type code."
    ),
    "search_allergyintolerances": (
        "Search one patient's allergy records by inclusive recorded date range, code, "
        "clinical status, or verification status."
    ),
    "search_careplans": (
        "Search one patient's care plans by inclusive date range, category, or status."
    ),
    "search_goals": (
        "Search one patient's recorded goals by target-date range, category, and lifecycle status."
    ),
}
FHIR_CREATE_TOOLS = {
    "create_observation": "Create an Observation for the specified patient.",
    "create_medicationrequest": "Create a MedicationRequest for the specified patient.",
    "create_servicerequest": "Create a ServiceRequest for the specified patient.",
}


class PatientSearchArguments(BaseModel):
    patient_id: str | None = Field(default=None, description="FHIR patient logical ID.")
    name: str | None = Field(default=None, description="Patient name search term.")
    gender: str | None = Field(default=None, description="FHIR administrative gender.")
    birthdate: str | None = Field(default=None, description="Patient birth date (YYYY-MM-DD).")
    count: int | None = Field(default=None, ge=1, le=100, description="Maximum results.")


class PatientHistorySearchArguments(BaseModel):
    patient_id: str = Field(description="FHIR patient logical ID, e.g. p-123.")
    date_from: str | None = Field(
        default=None, description="Inclusive lower bound (YYYY-MM-DD) for this resource's date."
    )
    date_to: str | None = Field(
        default=None, description="Inclusive upper bound (YYYY-MM-DD) for this resource's date."
    )
    count: int | None = Field(default=None, ge=1, le=100, description="Maximum results (1-100).")
    sort: Literal["date_asc", "date_desc"] | None = Field(
        default=None, description="Sort by this resource's date, oldest-first or newest-first."
    )


class ObservationSearchArguments(PatientHistorySearchArguments):
    code: str | None = Field(
        default=None, description="Exact FHIR token, optionally system|code (e.g. http://loinc.org|718-7)."
    )
    category: str | None = Field(default=None, description="FHIR Observation category code.")
    status: str | None = Field(default=None, description="FHIR Observation status.")


class ConditionSearchArguments(PatientHistorySearchArguments):
    code: str | None = Field(default=None, description="Exact condition code, optionally system|code.")
    clinical_status: str | None = Field(default=None, description="FHIR clinical-status code.")
    verification_status: str | None = Field(default=None, description="FHIR verification-status code.")


class EncounterSearchArguments(PatientHistorySearchArguments):
    status: str | None = Field(default=None, description="FHIR Encounter status.")
    class_code: str | None = Field(default=None, description="Encounter class token, optionally system|code.")
    type_code: str | None = Field(default=None, description="Encounter type token, optionally system|code.")


class MedicationRequestSearchArguments(PatientHistorySearchArguments):
    medication_code: str | None = Field(
        default=None, description="Medication code token, optionally system|code."
    )
    category: str | None = Field(default=None, description="FHIR medication request category code.")
    status: str | None = Field(default=None, description="FHIR MedicationRequest status.")
    intent: str | None = Field(default=None, description="FHIR MedicationRequest intent.")


class MedicationAdministrationSearchArguments(PatientHistorySearchArguments):
    code: str | None = Field(
        default=None, description="Medication code token, optionally system|code."
    )
    status: str | None = Field(
        default=None, description="FHIR MedicationAdministration status."
    )


class CodedHistorySearchArguments(PatientHistorySearchArguments):
    code: str | None = Field(default=None, description="Exact resource code, optionally system|code.")
    category: str | None = Field(default=None, description="FHIR resource category code.")
    status: str | None = Field(default=None, description="FHIR resource status.")


class DocumentReferenceSearchArguments(PatientHistorySearchArguments):
    category: str | None = Field(default=None, description="FHIR document category code.")
    status: str | None = Field(default=None, description="FHIR DocumentReference status.")
    type_code: str | None = Field(default=None, description="Document type token, optionally system|code.")


class AllergySearchArguments(PatientHistorySearchArguments):
    code: str | None = Field(default=None, description="Allergy code token, optionally system|code.")
    clinical_status: str | None = Field(default=None, description="FHIR clinical-status code.")
    verification_status: str | None = Field(default=None, description="FHIR verification-status code.")


class CarePlanSearchArguments(PatientHistorySearchArguments):
    category: str | None = Field(default=None, description="FHIR CarePlan category code.")
    status: str | None = Field(default=None, description="FHIR CarePlan status.")


class GoalSearchArguments(PatientHistorySearchArguments):
    category: str | None = Field(default=None, description="FHIR Goal category code.")
    status: str | None = Field(default=None, description="FHIR Goal lifecycle status.")


class FhirCreateArguments(BaseModel):
    patient_id: str = Field(description="FHIR patient logical ID.")
    resource: dict[str, Any] = Field(description="FHIR resource payload for this create tool.")


FHIR_SEARCH_ARGUMENTS: dict[str, type[BaseModel]] = {
    "search_patients": PatientSearchArguments,
    "search_encounters": EncounterSearchArguments,
    "search_conditions": ConditionSearchArguments,
    "search_observations": ObservationSearchArguments,
    "search_medicationrequests": MedicationRequestSearchArguments,
    "search_procedures": CodedHistorySearchArguments,
    "search_diagnosticreports": CodedHistorySearchArguments,
    "search_documentreferences": DocumentReferenceSearchArguments,
    "search_allergyintolerances": AllergySearchArguments,
    "search_careplans": CarePlanSearchArguments,
    "search_medicationadministrations": MedicationAdministrationSearchArguments,
    "search_goals": GoalSearchArguments,
}


class CodeAnalysisArguments(BaseModel):
    code: str = Field(description="Python code. Print the result to stdout.")
    data_ref: str = Field(
        description=(
            "Opaque data_ref returned by a FHIR search tool. The corresponding records are "
            "passed directly from agent memory to the Docker sandbox and are not sent to the model."
        )
    )


def create_fhir_tools(
    backend: BackendClient, include_writes: bool = False
) -> list[StructuredTool]:
    tool_names = dict(FHIR_SEARCH_TOOLS)
    if include_writes:
        tool_names.update(FHIR_CREATE_TOOLS)

    tools = []
    for tool_name, description in tool_names.items():
        tool_description = description
        if tool_name.startswith("search_"):
            tool_description += (
                " Search results are kept out of the model context. The result contains an "
                "opaque data_ref; pass it to run_python_analysis to inspect the records."
            )

        def make_tool(tool_name: str, tool_description: str) -> Callable[..., Any]:
            def invoke(**arguments: Any) -> Any:
                api_names = {
                    "patient_id": "patientId",
                    "date_from": "dateFrom",
                    "date_to": "dateTo",
                    "clinical_status": "clinicalStatus",
                    "verification_status": "verificationStatus",
                    "medication_code": "code",
                    "class_code": "encounterClass",
                    "type_code": "typeCode",
                }
                result = backend.invoke(
                    tool_name,
                    {
                        api_names.get(key, key): value
                        for key, value in arguments.items()
                        if value is not None
                    },
                )
                if tool_name.startswith("search_"):
                    reference = store_analysis_data(result)
                    entries = result.get("entry") if isinstance(result, dict) else None
                    return {
                        "data_ref": reference,
                        "record_count": len(entries) if isinstance(entries, list) else None,
                        "expires_in_seconds": 900,
                    }
                return result

            invoke.__name__ = tool_name
            invoke.__doc__ = tool_description
            return invoke

        # Capture the tool name in a factory so each closure routes to its own endpoint.
        invoke = make_tool(tool_name, tool_description)
        tools.append(StructuredTool.from_function(
            func=invoke,
            name=tool_name,
            description=tool_description,
            args_schema=(
                FhirCreateArguments if tool_name.startswith("create_")
                else FHIR_SEARCH_ARGUMENTS[tool_name]
            ),
        ))

    return tools


def create_code_tool() -> StructuredTool:
    def run_analysis(code: str, data_ref: str) -> str:
        return run_python_analysis(code, get_analysis_data(data_ref))

    return StructuredTool.from_function(
        func=run_analysis,
        name="run_python_analysis",
        description=(
            "Run a short Python analysis on FHIR results returned by a search tool. Pass its "
            "data_ref; the data is transferred directly from agent memory to a disposable, "
            "network-isolated Docker container and is never included in the model context. "
            "Print only the concise facts needed to answer the task, not raw records."
        ),
        args_schema=CodeAnalysisArguments,
    )


def create_agent_tools(
    backend: BackendClient,
    include_writes: bool = False,
    include_code: bool = True,
) -> list[StructuredTool]:
    tools = create_fhir_tools(backend, include_writes=include_writes)
    if include_code:
        tools.append(create_code_tool())
    return tools
