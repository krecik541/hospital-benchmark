import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.run_experiment import (
    ensure_staged_bundles,
    scenario_ground_truth_is_covered,
    sync_database_role_passwords,
    wait_for_docker_engine,
)
from scripts.stage_generated import stage_bundles, staged_bundle_matches


def test_staging_removes_null_location_reference_but_keeps_display(tmp_path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    bundle = {
        "resourceType": "Bundle",
        "entry": [{
            "resource": {
                "resourceType": "Encounter",
                "location": [{
                    "location": {
                        "reference": (
                            "Location?identifier=https://example.test/synthea|null"
                        ),
                        "display": "Patient's Home",
                    }
                }],
            }
        }],
    }
    source_bundle = source / "patient.json"
    source_bundle.write_text(json.dumps(bundle), encoding="utf-8")

    assert stage_bundles(source, destination) == 1

    staged = json.loads((destination / "patient.json").read_text(encoding="utf-8"))
    location = staged["entry"][0]["resource"]["location"][0]["location"]
    assert "reference" not in location
    assert location["display"] == "Patient's Home"
    original = json.loads(source_bundle.read_text(encoding="utf-8"))
    assert original["entry"][0]["resource"]["location"][0]["location"]["reference"].endswith(
        "|null"
    )
    assert staged_bundle_matches(source_bundle, destination / "patient.json")


def test_wait_for_docker_engine_retries_until_engine_is_ready(monkeypatch) -> None:
    results = iter([
        subprocess.CompletedProcess(
            args=["docker", "info"],
            returncode=1,
            stdout="",
            stderr="engine is starting",
        ),
        subprocess.CompletedProcess(
            args=["docker", "info"],
            returncode=0,
            stdout="29.9.3\n",
            stderr="",
        ),
    ])
    calls = []
    monotonic_values = iter([0.0, 0.0, 1.0])

    def fake_run(command, cwd, capture_output, text, check):
        assert cwd.is_dir()
        assert capture_output is True
        assert text is True
        assert check is False
        calls.append(command)
        return next(results)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("scripts.run_experiment.time.monotonic", lambda: next(monotonic_values))
    monkeypatch.setattr("scripts.run_experiment.time.sleep", lambda _: None)

    wait_for_docker_engine(timeout_seconds=10)

    assert len(calls) == 2
    assert calls[0] == ["docker", "info", "--format", "{{.ServerVersion}}"]


def test_staging_explains_same_patient_ids_with_different_bundle_content(tmp_path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    bundle_name = "patient.json"
    (source / bundle_name).write_text(
        '{"resourceType":"Bundle","entry":[{"resource":{"resourceType":"Patient",'
        '"id":"same-patient"}},{"resource":{"resourceType":"Condition","id":"new"}}]}',
        encoding="utf-8",
    )
    (destination / bundle_name).write_text(
        '{"resourceType":"Bundle","entry":[{"resource":{"resourceType":"Patient",'
        '"id":"same-patient"}},{"resource":{"resourceType":"Condition","id":"old"}}]}',
        encoding="utf-8",
    )

    with pytest.raises(FileExistsError, match="Choose a new --seed"):
        ensure_staged_bundles(source, destination)


def test_database_password_sync_reads_values_from_container_environment(monkeypatch) -> None:
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    sync_database_role_passwords()

    assert len(calls) == 2
    sql = calls[1][1]["input"]
    assert "\\getenv hapi_password HAPI_DB_PASSWORD" in sql
    assert "\\getenv benchmark_password BENCHMARK_DB_PASSWORD" in sql
    assert "ALTER ROLE hapi_user" in sql
    assert "ALTER ROLE benchmark_user" in sql
    assert calls[1][1]["capture_output"] is True


def test_scenario_ground_truth_coverage_requires_every_expected_resource(tmp_path) -> None:
    ground_truth_dir = tmp_path / "ground-truth"
    ground_truth_dir.mkdir()
    (ground_truth_dir / "patient-1.json").write_text(
        '{"facts":[{"resourceType":"Observation","id":"obs-1"}]}',
        encoding="utf-8",
    )
    manifest = {
        "cases": [{
            "patient_id": "patient-1",
            "evidence": ["Observation/obs-1", "DocumentReference/note-1"],
        }]
    }

    assert not scenario_ground_truth_is_covered(ground_truth_dir, manifest)
    (ground_truth_dir / "patient-1.json").write_text(
        '{"facts":[{"resourceType":"Observation","id":"obs-1"},'
        '{"resourceType":"DocumentReference","id":"note-1"}]}',
        encoding="utf-8",
    )
    assert scenario_ground_truth_is_covered(ground_truth_dir, manifest)
