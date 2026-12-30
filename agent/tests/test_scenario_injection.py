import base64
import json
from datetime import date

import pytest

from hospital_agent.scenario_injection import (
    DIFFICULTY_NOISE,
    SCENARIO_TEMPLATES,
    inject_scenarios,
)
from hospital_agent.benchmark import generate_tasks
from hospital_agent.ground_truth import extract_ground_truth


def _write_patient_bundles(directory, count: int) -> None:
    directory.mkdir()
    for index in range(count):
        patient_id = f"patient-{index:03d}"
        bundle = {
            "resourceType": "Bundle",
            "type": "transaction",
            "entry": [{
                "fullUrl": f"urn:uuid:{patient_id}",
                "resource": {"resourceType": "Patient", "id": patient_id},
                "request": {"method": "PUT", "url": f"Patient/{patient_id}"},
            }],
        }
        (directory / f"{patient_id}.json").write_text(
            json.dumps(bundle), encoding="utf-8"
        )
    (directory / "hospitalInformation.json").write_text(
        json.dumps({"resourceType": "Bundle", "type": "transaction", "entry": []}),
        encoding="utf-8",
    )


def test_injection_creates_deterministic_positive_and_negative_scenario_cases(tmp_path) -> None:
    source = tmp_path / "source"
    _write_patient_bundles(source, 12)
    first_output = tmp_path / "augmented-one"
    first_key = tmp_path / "private-one.json"
    second_output = tmp_path / "augmented-two"
    second_key = tmp_path / "private-two.json"

    first = inject_scenarios(
        source, first_output, first_key, "run-1", 731, "hard", date(2026, 12, 8)
    )
    second = inject_scenarios(
        source, second_output, second_key, "run-1", 731, "hard", date(2026, 12, 8)
    )

    assert first == second
    assert len(first["cases"]) == 12
    assert {case["category"] for case in first["cases"]} == {
        template["category"] for template in SCENARIO_TEMPLATES
    }
    assert {case["positive_control"] for case in first["cases"]} == {True, False}
    assert all(case["difficulty"] == "hard" for case in first["cases"])
    for patient_id in (f"patient-{index:03d}" for index in range(12)):
        first_bundle = json.loads((first_output / f"{patient_id}.json").read_text())
        second_bundle = json.loads((second_output / f"{patient_id}.json").read_text())
        assert first_bundle == second_bundle
        assert len(first_bundle["entry"]) > 1
        for entry in first_bundle["entry"][1:]:
            resource = entry["resource"]
            assert entry["request"]["url"] == (
                f"{resource['resourceType']}/{resource['id']}"
            )
            assert resource["subject"]["reference"] == f"urn:uuid:{patient_id}"

    patient_bundle = json.loads((first_output / "patient-000.json").read_text())
    note = next(
        entry["resource"]
        for entry in patient_bundle["entry"]
        if entry["resource"]["resourceType"] == "DocumentReference"
    )
    note_text = base64.b64decode(
        note["content"][0]["attachment"]["data"]
    ).decode("utf-8")
    assert note_text
    assert "synthetic" not in note_text.lower()


def test_injection_noise_count_tracks_selected_difficulty(tmp_path) -> None:
    source = tmp_path / "source"
    _write_patient_bundles(source, 1)
    manifest = inject_scenarios(
        source,
        tmp_path / "augmented",
        tmp_path / "private.json",
        "run-2",
        55,
        "expert",
        date(2026, 12, 8),
    )

    case = manifest["cases"][0]
    assert case["injected_resource_count"] == 4 + DIFFICULTY_NOISE["expert"]
    bundle = json.loads((tmp_path / "augmented" / "patient-000.json").read_text())
    assert sum(
        entry["resource"].get("type", {}).get("coding", [{}])[0].get("code")
        == "administrative-note"
        for entry in bundle["entry"][1:]
    ) == DIFFICULTY_NOISE["expert"]


def test_injection_refuses_to_store_private_truth_with_agent_data(tmp_path) -> None:
    source = tmp_path / "source"
    _write_patient_bundles(source, 1)
    output = tmp_path / "augmented"

    with pytest.raises(ValueError, match="outside both source and agent-visible"):
        inject_scenarios(
            source,
            output,
            output / "private-key.json",
            "run-2",
            55,
            "easy",
            date(2026, 12, 8),
        )


def test_injected_scenarios_flow_into_ground_truth_and_benchmark_tasks(tmp_path) -> None:
    source = tmp_path / "source"
    _write_patient_bundles(source, 12)
    augmented = tmp_path / "augmented"
    scenario_key = tmp_path / "scenario-key.json"
    manifest = inject_scenarios(
        source,
        augmented,
        scenario_key,
        "run-3",
        99,
        "medium",
        date(2026, 12, 8),
    )
    bundles = [
        (path.name, json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(augmented.glob("*.json"))
    ]
    patient_ground_truth = extract_ground_truth(bundles)
    ground_truth_dir = tmp_path / "ground-truth"
    ground_truth_dir.mkdir()
    for patient_id, patient in patient_ground_truth.items():
        (ground_truth_dir / f"{patient_id}.json").write_text(
            json.dumps(patient), encoding="utf-8"
        )

    tasks, answer_key = generate_tasks(
        ground_truth_dir,
        scenario_ground_truth_path=scenario_key,
    )

    scenario_tasks = [
        task for task in tasks if task["category"].startswith("scenario_")
    ]
    assert len(scenario_tasks) == len(manifest["cases"]) == 12
    for case in manifest["cases"]:
        task_id = f"{case['patient_id']}-scenario-{case['id']}"
        assert task_id in answer_key
        patient_fact_citations = {
            f"{fact['resourceType']}/{fact['id']}"
            for fact in patient_ground_truth[case["patient_id"]]["facts"]
        }
        assert set(case["evidence"]) <= patient_fact_citations
