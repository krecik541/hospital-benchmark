import json
import sys

import pytest

from hospital_agent.benchmark import (
    _run_agent,
    compare_reports,
    evaluate,
    generate_tasks,
)


def test_evaluate_scores_fact_and_evidence_precision_recall() -> None:
    tasks = [{
        "id": "p1-condition-ids",
        "patient_id": "p1",
        "category": "resource_retrieval",
        "prompt": "List condition IDs",
        "answer_field": "facts",
        "evidence_field": "evidence",
    }]
    answer_key = {
        "p1-condition-ids": {
            "expected": ["c1", "c2"],
            "evidence": ["Condition/c1", "Condition/c2"],
        }
    }
    responses = {
        "p1-condition-ids": {
            "facts": ["c1", "invented"],
            "evidence": ["Condition/c1"],
        }
    }

    result = evaluate(tasks, answer_key, responses, "test-agent")

    assert result["facts"] == {"precision": 0.5, "recall": 0.5, "f1": 0.5}
    assert result["evidence"] == {
        "precision": 1.0,
        "recall": 0.5,
        "f1": pytest.approx(2 / 3),
    }
    assert result["categories"]["resource_retrieval"]["f1"] == 0.5
    assert result["completed_count"] == 1


def test_evaluate_counts_missing_or_malformed_responses_as_empty() -> None:
    tasks = [{
        "id": "p1-observation-ids",
        "patient_id": "p1",
        "prompt": "List observation IDs",
        "answer_field": "facts",
    }]
    answer_key = {"p1-observation-ids": {"expected": ["o1"]}}

    result = evaluate(tasks, answer_key, {}, "test-agent")

    assert result["facts"] == {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    assert result["completed_count"] == 0


def test_generate_tasks_keeps_expected_ids_out_of_public_tasks(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    (ground_truth_dir / "p1.json").write_text(json.dumps({
        "patient": {"id": "p1"},
        "facts": [
            {
                "resourceType": "Condition",
                "id": "c1",
                "clinicalStatus": {"coding": [{"code": "active"}]},
                "codes": [{"system": "snomed", "code": "123"}],
                "date": "2024-01-01",
            },
            {
                "resourceType": "Condition",
                "id": "c2",
                "clinicalStatus": {"coding": [{"code": "resolved"}]},
                "codes": [{"system": "snomed", "code": "456"}],
                "date": "2023-01-01",
            },
        ],
    }), encoding="utf-8")

    tasks, answer_key = generate_tasks(ground_truth_dir)

    assert len(tasks) == 4
    assert "c1" not in json.dumps(tasks)
    assert answer_key["p1-condition-ids"] == {
        "expected": ["c1", "c2"],
        "evidence": ["Condition/c1", "Condition/c2"],
    }
    detail_task = next(task for task in tasks if task["category"] == "clinical_fact_retrieval")
    assert detail_task["id"] == "p1-condition-details"
    assert answer_key[detail_task["id"]]["expected"][0]["id"] in {"c1", "c2"}
    cohort_task = next(
        task for task in tasks
        if task["category"] == "cohort_identification_with_unknowns"
    )
    assert answer_key[cohort_task["id"]]["expected"] == [
        {"patient_id": "p1", "state": "known_true"}
    ]


def test_generate_tasks_adds_scenario_cases_without_leaking_answer_key(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    (ground_truth_dir / "p1.json").write_text(json.dumps({
        "patient": {"id": "p1"},
        "facts": [{
            "resourceType": "Patient",
            "id": "p1",
        }],
    }), encoding="utf-8")
    scenario_key = tmp_path / "scenario-key.json"
    scenario_key.write_text(json.dumps({
        "schemaVersion": "1.0",
        "cases": [{
            "id": "case-00001-adverse-drug-reaction",
            "patient_id": "p1",
            "category": "scenario_adverse_drug_reaction",
            "prompt": "Review records and report a supported scenario finding.",
            "expected": ["finding:potential_adverse_drug_reaction"],
            "evidence": ["DocumentReference/note-1"],
        }],
    }), encoding="utf-8")

    tasks, answer_key = generate_tasks(
        ground_truth_dir,
        scenario_ground_truth_path=scenario_key,
    )

    scenario_task = next(
        task for task in tasks if task["category"] == "scenario_adverse_drug_reaction"
    )
    assert scenario_task["id"] == "p1-scenario-case-00001-adverse-drug-reaction"
    assert "potential_adverse_drug_reaction" not in json.dumps(tasks)
    assert answer_key[scenario_task["id"]] == {
        "expected": ["finding:potential_adverse_drug_reaction"],
        "evidence": ["DocumentReference/note-1"],
    }


def test_generate_tasks_creates_latest_numeric_observation_case(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    (ground_truth_dir / "p1.json").write_text(json.dumps({
        "patient": {"id": "p1"},
        "facts": [
            {
                "resourceType": "Observation",
                "id": "o2",
                "codes": [{"system": "loinc", "code": "123"}],
                "date": "2024-02-01",
                "value": {"value": 4.2, "unit": "mg/L"},
            },
            {
                "resourceType": "Observation",
                "id": "o1",
                "codes": [{"system": "loinc", "code": "123"}],
                "date": "2024-01-01",
                "value": {"value": 3.1, "unit": "mg/L"},
            },
        ],
    }), encoding="utf-8")

    tasks, answer_key = generate_tasks(ground_truth_dir)

    latest_task = next(
        task for task in tasks
        if task["category"] == "latest_observation_by_code_and_unit"
    )
    assert answer_key[latest_task["id"]] == {
        "expected": [{
            "codes": [{"system": "loinc", "code": "123"}],
            "unit": "mg/L",
            "id": "o2",
            "date": "2024-02-01",
            "value": 4.2,
        }],
        "evidence": ["Observation/o2"],
    }


def test_latest_observation_tie_breaks_by_smallest_id(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    (ground_truth_dir / "p1.json").write_text(json.dumps({
        "patient": {"id": "p1"},
        "facts": [
            {
                "resourceType": "Observation",
                "id": "z-observation",
                "codes": [{"system": "loinc", "code": "123"}],
                "date": "2024-02-01",
                "value": {"value": 4.2, "unit": "mg/L"},
            },
            {
                "resourceType": "Observation",
                "id": "a-observation",
                "codes": [{"system": "loinc", "code": "123"}],
                "date": "2024-02-01",
                "value": {"value": 3.1, "unit": "mg/L"},
            },
        ],
    }), encoding="utf-8")

    tasks, answer_key = generate_tasks(ground_truth_dir)

    latest_task = next(
        task for task in tasks
        if task["category"] == "latest_observation_by_code_and_unit"
    )
    assert answer_key[latest_task["id"]]["expected"][0]["id"] == "a-observation"


def test_generate_tasks_adds_history_trend_reconciliation_and_link_tasks(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    patient = {
        "schemaVersion": "2.0",
        "patient": {"id": "p1"},
        "facts": [
            {"resourceType": "Encounter", "id": "e1", "status": "finished", "date": "2024-01-01"},
            {
                "resourceType": "Observation",
                "id": "o1",
                "codes": [{"system": "loinc", "code": "123"}],
                "date": "2024-01-02",
                "value": {"value": 2, "unit": "mg/L"},
                "references": [],
            },
            {
                "resourceType": "Observation",
                "id": "o2",
                "codes": [{"system": "loinc", "code": "123"}],
                "date": "2024-02-02",
                "value": {"value": 4, "unit": "mg/L"},
                "references": [],
            },
            {
                "resourceType": "MedicationRequest",
                "id": "m1",
                "codes": [{"system": "rxnorm", "code": "456"}],
                "status": "active",
                "intent": "order",
            },
            {
                "resourceType": "MedicationAdministration",
                "id": "ma1",
                "codes": [{"system": "rxnorm", "code": "456"}],
                "status": "completed",
                "date": "2024-02-04",
            },
            {
                "resourceType": "AllergyIntolerance",
                "id": "a1",
                "codes": [{"system": "snomed", "code": "789"}],
            },
            {
                "resourceType": "Procedure",
                "id": "pr1",
                "date": "2024-02-03",
                "references": [{
                    "field": "encounter",
                    "reference": "Encounter/e1",
                    "targetResourceType": "Encounter",
                    "targetId": "e1",
                }],
            },
        ],
        "derived": {
            "observationTrends": [{
                "codes": [{"system": "loinc", "code": "123"}],
                "unit": "mg/L",
                "measurementCount": 2,
                "first": {"id": "o1", "date": "2024-01-02", "value": 2},
                "last": {"id": "o2", "date": "2024-02-02", "value": 4},
                "delta": 2,
                "direction": "increased",
                "evidence": ["Observation/o1", "Observation/o2"],
            }],
        },
        "knowledge": [],
    }
    (ground_truth_dir / "p1.json").write_text(json.dumps(patient), encoding="utf-8")

    tasks, answer_key = generate_tasks(ground_truth_dir)
    categories = {task["category"] for task in tasks}
    assert {
        "patient_history_understanding",
        "temporal_observation_trend",
        "medication_safety_reconciliation",
        "cross_resource_encounter_reasoning",
        "cohort_identification_with_unknowns",
    } <= categories

    medication_task = next(
        task for task in tasks
        if task["category"] == "medication_safety_reconciliation"
    )
    expected_medication = answer_key[medication_task["id"]]["expected"]
    medication_record = next(item for item in expected_medication if item["kind"] == "medication")
    assert medication_record["current_use"] == "unknown_from_available_records"
    assert medication_record["administration_records"] == [
        {"id": "ma1", "status": "completed", "date": "2024-02-04"}
    ]


def test_cohort_tasks_distinguish_known_false_from_unknown(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    patients = {
        "p-active": [{"resourceType": "Condition", "id": "c1",
                      "clinicalStatus": {"coding": [{"code": "active"}]}}],
        "p-resolved": [{"resourceType": "Condition", "id": "c2",
                        "clinicalStatus": {"coding": [{"code": "resolved"}]}}],
        "p-empty": [],
    }
    for patient_id, facts in patients.items():
        (ground_truth_dir / f"{patient_id}.json").write_text(
            json.dumps({"patient": {"id": patient_id}, "facts": facts}),
            encoding="utf-8",
        )

    tasks, answer_key = generate_tasks(ground_truth_dir)
    cohort_task = next(
        task for task in tasks
        if task["category"] == "cohort_identification_with_unknowns"
    )
    assert answer_key[cohort_task["id"]]["expected"] == [
        {"patient_id": "p-active", "state": "known_true"},
        {"patient_id": "p-empty", "state": "unknown"},
        {"patient_id": "p-resolved", "state": "known_false"},
    ]


def test_generate_tasks_rejects_resources_without_ids(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground_truth"
    ground_truth_dir.mkdir()
    (ground_truth_dir / "p1.json").write_text(json.dumps({
        "patient": {"id": "p1"},
        "facts": [{"resourceType": "Condition"}],
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="no resource type or ID"):
        generate_tasks(ground_truth_dir)


def test_run_agent_uses_task_placeholders_and_parses_json() -> None:
    tasks = [{
        "id": "p1-condition-ids",
        "patient_id": "p1",
        "prompt": "Find Conditions",
        "answer_field": "facts",
        "evidence_field": "evidence",
    }]
    command = [
        sys.executable,
        "-c",
        "import json,sys; print(json.dumps({'facts':[sys.argv[1]],"
        "'evidence':['Condition/' + sys.argv[1]]}))",
        "{patient_id}",
    ]

    responses, elapsed, errors = _run_agent(tasks, command, 5)

    assert responses["p1-condition-ids"] == {
        "facts": ["p1"],
        "evidence": ["Condition/p1"],
    }
    assert elapsed["p1-condition-ids"] >= 0
    assert errors == {}


def test_run_agent_checkpoints_responses_after_each_task(tmp_path) -> None:
    tasks = [
        {
            "id": f"p1-task-{index}",
            "patient_id": "p1",
            "prompt": "Return JSON",
            "answer_field": "facts",
        }
        for index in range(2)
    ]
    command = [
        sys.executable,
        "-c",
        "import json,sys; print(json.dumps({'facts':[sys.argv[1]]}))",
        "{task_id}",
    ]
    responses_output = tmp_path / "responses.json"

    responses, _, errors = _run_agent(
        tasks, command, 5, responses_output=responses_output
    )

    assert errors == {}
    assert responses == {
        "p1-task-0": {"facts": ["p1-task-0"]},
        "p1-task-1": {"facts": ["p1-task-1"]},
    }
    assert json.loads(responses_output.read_text(encoding="utf-8")) == responses


def test_compare_reports_requires_identical_task_suite() -> None:
    reports = [
        {"agent": "a", "suite_hash": "one", "task_count": 1},
        {"agent": "b", "suite_hash": "two", "task_count": 1},
    ]

    with pytest.raises(ValueError, match="same task-suite hash"):
        compare_reports(reports)
