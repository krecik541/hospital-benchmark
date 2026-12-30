#!/usr/bin/env python3
"""Prepare and run one reproducible FHIR-agent benchmark experiment."""

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

if __package__:
    from .stage_generated import staged_bundle_matches
else:
    from stage_generated import staged_bundle_matches

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUN_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z_-?\d+$")
SECRET_DEFAULTS = {
    "POSTGRES_ADMIN_PASSWORD": "change-me-admin",
    "HAPI_DB_PASSWORD": "change-me-hapi",
    "BENCHMARK_DB_PASSWORD": "change-me-benchmark",
    "AGENT_API_KEY": "replace-with-a-long-random-key",
}


def read_dotenv(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def set_dotenv_value(path: Path, name: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(r"^\s*" + re.escape(name) + r"\s*=")
    updated = False
    result = []
    for line in lines:
        if pattern.match(line):
            result.append(f"{name}={value}")
            updated = True
        else:
            result.append(line)
    if not updated:
        result.append(f"{name}={value}")
    path.write_text("\n".join(result) + "\n", encoding="utf-8")


def ensure_configuration() -> tuple[Path, dict[str, str]]:
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        shutil.copy2(PROJECT_ROOT / ".env.example", env_path)
        print("Created .env from .env.example.")
    configuration = read_dotenv(env_path)
    for name, placeholder in SECRET_DEFAULTS.items():
        if not configuration.get(name) or configuration[name] == placeholder:
            set_dotenv_value(env_path, name, secrets.token_urlsafe(32))
    return env_path, read_dotenv(env_path)


def setting(argument: str | None, name: str, configuration: dict[str, str]) -> str | None:
    return argument or os.environ.get(name) or configuration.get(name) or None


def run_checked(command: list[str], env: dict[str, str] | None = None) -> None:
    print("+ " + json.dumps(command, ensure_ascii=False))
    subprocess.run(command, cwd=PROJECT_ROOT, env=env, check=True)


def run_generation(command: list[str]) -> str:
    print("+ " + json.dumps(command, ensure_ascii=False))
    process = subprocess.Popen(
        command,
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    run_id = None
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end="")
        match = re.match(r"^Run ID: ([A-Za-z0-9_]+)\s*$", line)
        if match:
            run_id = match.group(1)
    return_code = process.wait()
    if return_code:
        raise subprocess.CalledProcessError(return_code, command)
    if not run_id:
        raise RuntimeError("Synthea finished without reporting a Run ID.")
    return run_id


def patient_ids_from_bundles(paths: list[Path]) -> set[str]:
    patient_ids = set()
    for path in paths:
        bundle = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
            continue
        entries = bundle.get("entry", [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            resource = entry.get("resource")
            if (
                isinstance(resource, dict)
                and resource.get("resourceType") == "Patient"
                and isinstance(resource.get("id"), str)
            ):
                patient_ids.add(resource["id"])
    return patient_ids


def ensure_staged_bundles(source: Path, destination: Path) -> None:
    files = sorted(source.glob("*.json"))
    if not files:
        raise FileNotFoundError(f"No FHIR JSON bundles found in {source}")
    conflicts = [destination / path.name for path in files if (destination / path.name).exists()]
    if conflicts:
        same_staged_cohort = len(conflicts) == len(files) and all(
            staged_bundle_matches(source / path.name, path) for path in conflicts
        )
        if same_staged_cohort:
            print("FHIR bundles are already staged; leaving them unchanged.")
            return
        overlapping_ids = patient_ids_from_bundles(files) & patient_ids_from_bundles(conflicts)
        if overlapping_ids:
            sample_ids = ", ".join(sorted(overlapping_ids)[:5])
            raise FileExistsError(
                f"The generated cohort reuses {len(overlapping_ids)} Patient ID(s) "
                f"already present in '{destination}' (for example: {sample_ids}). "
                "Synthea produces the same patient IDs when reusing a seed, but "
                "the bundle contents differ. Choose a new --seed for a separate "
                "cohort, or deliberately use an isolated/reset FHIR database; "
                "the runner will not overwrite or mix these bundles."
            )
        raise FileExistsError(
            f"Import directory contains conflicting cohort files: {destination}. "
            "The runner will not overwrite existing bundles."
        )
    run_checked([
        "uv", "run", "--project", "agent", "python", "scripts/stage_generated.py",
        "--input-dir", str(source), "--output-dir", str(destination),
    ])


def run_id_paths(run_id: str) -> tuple[Path, Path]:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError(f"Invalid Run ID: {run_id}")
    run_root = PROJECT_ROOT / "data" / "generated" / run_id
    source_directory = run_root / "fhir"
    if not source_directory.is_dir():
        raise FileNotFoundError(f"No generated FHIR bundles found for Run ID {run_id}")
    scenario_directory = run_root / "fhir_scenarios"
    fhir_directory = scenario_directory if scenario_directory.is_dir() else source_directory
    return run_root, fhir_directory


def scenario_ground_truth_is_covered(
    ground_truth_directory: Path, scenario_manifest: dict[str, object]
) -> bool:
    expected_by_patient: dict[str, set[str]] = {}
    cases = scenario_manifest.get("cases")
    if not isinstance(cases, list):
        raise ValueError("Scenario ground truth has no cases array")
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Scenario ground truth contains an invalid case")
        patient_id = case.get("patient_id")
        evidence = case.get("evidence")
        if not isinstance(patient_id, str) or not isinstance(evidence, list):
            raise ValueError("Scenario case has invalid patient ID or evidence")
        expected_by_patient.setdefault(patient_id, set()).update(
            value for value in evidence if isinstance(value, str)
        )

    for patient_id, expected in expected_by_patient.items():
        path = ground_truth_directory / f"{patient_id}.json"
        if not path.is_file():
            return False
        patient = json.loads(path.read_text(encoding="utf-8"))
        facts = patient.get("facts") if isinstance(patient, dict) else None
        if not isinstance(facts, list):
            return False
        actual = {
            f"{fact.get('resourceType')}/{fact.get('id')}"
            for fact in facts
            if isinstance(fact, dict)
            and isinstance(fact.get("resourceType"), str)
            and isinstance(fact.get("id"), str)
        }
        if not expected <= actual:
            return False
    return True


def wait_for_http(name: str, url: str, timeout: int = 180) -> None:
    deadline = time.monotonic() + timeout
    last_error = "No response received."
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=5):
                print(f"{name} is ready.")
                return
        except (URLError, TimeoutError, OSError) as exception:
            last_error = str(exception)
            time.sleep(2)
    raise TimeoutError(f"{name} did not become ready in {timeout}s: {last_error}")


def wait_for_docker_engine(timeout_seconds: int = 120) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error = "No response received."
    print(f"Waiting up to {timeout_seconds}s for Docker Engine...")
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            print(f"Docker Engine is ready (version {result.stdout.strip()}).")
            return
        last_error = (result.stderr or result.stdout).strip()
        time.sleep(2)
    raise TimeoutError(
        "Docker Engine did not become available. Start Docker Desktop, wait for "
        "the Linux engine to finish starting, and verify `docker info`. "
        f"Last error: {last_error}"
    )


def sync_database_role_passwords(timeout_seconds: int = 120) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error = "PostgreSQL is not ready."
    while time.monotonic() < deadline:
        ready = subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "pg_isready", "-U", "postgres"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if ready.returncode == 0:
            break
        last_error = (ready.stderr or ready.stdout).strip()
        time.sleep(2)
    else:
        raise TimeoutError(
            f"PostgreSQL did not become ready in {timeout_seconds}s: {last_error}"
        )

    password_sync_sql = (
        "\\getenv hapi_password HAPI_DB_PASSWORD\n"
        "\\getenv benchmark_password BENCHMARK_DB_PASSWORD\n"
        "ALTER ROLE hapi_user WITH PASSWORD :'hapi_password';\n"
        "ALTER ROLE benchmark_user WITH PASSWORD :'benchmark_password';\n"
    )
    synchronized = subprocess.run(
        [
            "docker", "compose", "exec", "-T", "-u", "postgres", "postgres",
            "psql", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1",
        ],
        cwd=PROJECT_ROOT,
        input=password_sync_sql,
        capture_output=True,
        text=True,
        check=False,
    )
    if synchronized.returncode != 0:
        detail = (synchronized.stderr or synchronized.stdout).strip()
        raise RuntimeError(
            "Could not synchronize PostgreSQL application-role passwords from "
            f"the current Compose environment: {detail}"
        )
    print("PostgreSQL application-role passwords match the current Compose environment.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261206)
    parser.add_argument("--state", default="Massachusetts")
    parser.add_argument("--run-id")
    parser.add_argument("--agent-name", default="baseline")
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument("--task-limit", type=int, default=0)
    parser.add_argument("--timeout-seconds", type=int, default=180)
    parser.add_argument("--max-actions", type=int, default=8)
    parser.add_argument(
        "--scenario-difficulty",
        choices=("easy", "medium", "hard", "expert"),
        default="hard",
    )
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()

    if not 1 <= args.count <= 500:
        parser.error("--count must be between 1 and 500")
    if args.task_limit < 0:
        parser.error("--task-limit must be zero or a positive number")
    if not 1 <= args.timeout_seconds <= 3600:
        parser.error("--timeout-seconds must be between 1 and 3600")
    if not 1 <= args.max_actions <= 20:
        parser.error("--max-actions must be between 1 and 20")
    if not args.agent_name.strip():
        parser.error("--agent-name must not be empty")
    if shutil.which("uv") is None:
        parser.error("uv is required; install it and add it to PATH.")

    env_path, configuration = ensure_configuration()
    selected_model = setting(args.model, "OPENAI_MODEL", configuration)
    selected_base_url = setting(args.base_url, "OPENAI_BASE_URL", configuration)
    selected_api_key = setting(None, "OPENAI_API_KEY", configuration)
    if not args.prepare_only:
        if not selected_model:
            selected_model = input("OpenAI-compatible model name: ").strip()
            if selected_model:
                set_dotenv_value(env_path, "OPENAI_MODEL", selected_model)
        if not selected_base_url:
            selected_base_url = input("OpenAI-compatible base URL (e.g. http://localhost:8000/v1): ").strip()
            if selected_base_url:
                set_dotenv_value(env_path, "OPENAI_BASE_URL", selected_base_url)
        if not selected_model or not selected_base_url:
            parser.error("A model name and OpenAI-compatible base URL are required.")
        if not selected_api_key:
            parser.error("Set OPENAI_API_KEY in .env or the environment.")
        if shutil.which("docker") is None:
            parser.error("Docker with Compose is required; install it and add it to PATH.")
        wait_for_docker_engine()

    run_checked(["uv", "sync", "--project", "agent", "--extra", "test"])

    if args.run_id:
        run_id = args.run_id
        run_root, _ = run_id_paths(run_id)
    else:
        generation_command = [
            "uv", "run", "--project", "agent", "python", "scripts/generate_patients.py",
            "--count", str(args.count), "--seed", str(args.seed), "--state", args.state,
        ]
        run_id = run_generation(generation_command)
        run_root, _ = run_id_paths(run_id)

    source_fhir_directory = run_root / "fhir"
    fhir_directory = run_root / "fhir_scenarios"
    scenario_ground_truth_path = (
        PROJECT_ROOT / "data" / "benchmark" / "private"
        / f"{run_id}-scenario-ground-truth.json"
    )
    scenario_seed = int(run_id.rsplit("_", 1)[1])
    scenario_anchor_date = time.strptime(run_id[:8], "%Y%m%d")
    scenario_anchor_iso = time.strftime("%Y-%m-%d", scenario_anchor_date)
    augmented_exists = fhir_directory.is_dir() and any(fhir_directory.iterdir())
    scenario_key_exists = scenario_ground_truth_path.is_file()
    if augmented_exists != scenario_key_exists:
        raise RuntimeError(
            f"Scenario preparation for Run ID {run_id} is incomplete. Keep both "
            f"'{fhir_directory}' and '{scenario_ground_truth_path}', or remove both "
            "and rerun preparation."
        )
    if not augmented_exists:
        run_checked([
            "uv", "run", "--project", "agent", "python", "-m",
            "hospital_agent.scenario_injection",
            "--input-dir", str(source_fhir_directory),
            "--output-dir", str(fhir_directory),
            "--ground-truth-output", str(scenario_ground_truth_path),
            "--run-id", run_id,
            "--seed", str(scenario_seed),
            "--difficulty", args.scenario_difficulty,
            "--anchor-date", scenario_anchor_iso,
        ])
    else:
        try:
            scenario_manifest = json.loads(
                scenario_ground_truth_path.read_text(encoding="utf-8")
            )
        except json.JSONDecodeError as exception:
            raise RuntimeError(
                f"Existing scenario ground truth is invalid JSON: {scenario_ground_truth_path}"
            ) from exception
        if (
            not isinstance(scenario_manifest, dict)
            or scenario_manifest.get("run_id") != run_id
            or scenario_manifest.get("seed") != scenario_seed
            or scenario_manifest.get("difficulty") != args.scenario_difficulty
            or not isinstance(scenario_manifest.get("cases"), list)
            or scenario_manifest.get("case_count") != len(scenario_manifest["cases"])
        ):
            raise RuntimeError(
                "The existing Run ID was prepared with different scenario settings. "
                "Use its original --scenario-difficulty, or generate a new Run ID."
            )

    ground_truth_directory = (
        PROJECT_ROOT / "data" / "ground_truth" / run_id / "v2"
    )
    ground_truth_files = (
        sorted(ground_truth_directory.glob("*.json"))
        if ground_truth_directory.is_dir()
        else []
    )
    scenario_manifest = json.loads(
        scenario_ground_truth_path.read_text(encoding="utf-8")
    )
    if not ground_truth_files or not scenario_ground_truth_is_covered(
        ground_truth_directory, scenario_manifest
    ):
        if ground_truth_files:
            ground_truth_directory = (
                PROJECT_ROOT / "data" / "ground_truth" / run_id / "v2-scenarios"
            )
            existing_scenario_gt = (
                sorted(ground_truth_directory.glob("*.json"))
                if ground_truth_directory.is_dir()
                else []
            )
            if existing_scenario_gt and not scenario_ground_truth_is_covered(
                ground_truth_directory, scenario_manifest
            ):
                raise RuntimeError(
                    "Existing scenario ground truth does not match the injected FHIR "
                    f"bundles: {ground_truth_directory}"
                )
        else:
            existing_scenario_gt = []
        if not existing_scenario_gt:
            run_checked([
                "uv", "run", "--project", "agent", "python", "-m",
                "hospital_agent.ground_truth", "--input-dir", str(fhir_directory),
                "--output-dir", str(ground_truth_directory),
            ])
        ground_truth_files = sorted(ground_truth_directory.glob("*.json"))
        if not scenario_ground_truth_is_covered(ground_truth_directory, scenario_manifest):
            raise RuntimeError(
                f"Ground truth is missing injected scenario resources: {ground_truth_directory}"
            )
    if not ground_truth_files:
        raise RuntimeError(f"No ground-truth files were generated in {ground_truth_directory}")
    for path in ground_truth_files:
        try:
            ground_truth_patient = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exception:
            raise RuntimeError(
                f"Ground truth is not valid JSON: {path}"
            ) from exception
        if (
            not isinstance(ground_truth_patient, dict)
            or ground_truth_patient.get("schemaVersion") != "2.0"
        ):
            raise RuntimeError(
                f"Ground truth is incomplete or has an unsupported schema: {path}"
            )
    print(f"Using ground truth for Run ID {run_id}.")

    ensure_staged_bundles(fhir_directory, PROJECT_ROOT / "data" / "import" / "fhir")
    ids_result = subprocess.run(
        [
            "uv", "run", "--project", "agent", "python", "scripts/get_patient_ids.py",
            "--input-dir", str(fhir_directory),
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    id_lines = ids_result.stdout.strip().splitlines()
    if not id_lines:
        raise RuntimeError("Patient ID extraction returned no output.")
    patient_ids = id_lines[-1]
    if not re.fullmatch(r"[A-Za-z0-9.,-]+", patient_ids):
        raise RuntimeError("Patient ID extraction returned an invalid allowlist.")
    set_dotenv_value(env_path, "AGENT_ALLOWED_PATIENT_IDS", patient_ids)

    safe_agent_name = re.sub(r"[^A-Za-z0-9._-]", "_", args.agent_name)
    public_dir = PROJECT_ROOT / "data" / "benchmark" / "public"
    private_dir = PROJECT_ROOT / "data" / "benchmark" / "private"
    results_dir = PROJECT_ROOT / "data" / "benchmark" / "results"
    public_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    tasks_path = public_dir / f"{run_id}-tasks.json"
    answer_key_path = private_dir / f"{run_id}-answer-key.json"
    report_path = results_dir / f"{run_id}-{safe_agent_name}-report.json"
    responses_path = results_dir / f"{run_id}-{safe_agent_name}-responses.json"
    task_command = [
        "uv", "run", "--project", "agent", "hospital-agent-benchmark", "generate",
        "--ground-truth-dir", str(ground_truth_directory),
        "--tasks-output", str(tasks_path), "--key-output", str(answer_key_path),
        "--scenario-ground-truth", str(scenario_ground_truth_path),
    ]
    if args.task_limit:
        task_command.extend(["--limit", str(args.task_limit)])
    run_checked(task_command)

    if args.prepare_only:
        print(f"Preparation complete. Run ID: {run_id}")
        print(f"Tasks: {tasks_path}")
        print(f"Private answer key: {answer_key_path}")
        return

    configuration = read_dotenv(env_path)
    runner_image = configuration.get("CODE_RUNNER_IMAGE") or "python:3.12.12-alpine3.21"
    image = subprocess.run(
        ["docker", "image", "inspect", runner_image],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if image.returncode:
        run_checked(["docker", "pull", runner_image])
    run_checked(["docker", "compose", "up", "-d", "postgres"])
    sync_database_role_passwords()
    run_checked(["docker", "compose", "up", "-d", "hapi"])
    run_checked(["docker", "compose", "up", "--force-recreate", "hapi-importer"])
    run_checked(["docker", "compose", "up", "--build", "-d", "backend"])
    wait_for_http("HAPI FHIR", "http://localhost:8080/fhir/metadata")
    wait_for_http("Benchmark backend", "http://localhost:8081/api/v1/actuator/health")

    agent_environment = os.environ.copy()
    agent_environment.update({
        "AGENT_API_KEY": configuration["AGENT_API_KEY"],
        "AGENT_ALLOWED_PATIENT_IDS": patient_ids,
        "BENCHMARK_BACKEND_URL": "http://localhost:8081/api/v1",
        "OPENAI_MODEL": selected_model,
        "OPENAI_BASE_URL": selected_base_url,
        "OPENAI_API_KEY": selected_api_key,
        "CODE_RUNNER_IMAGE": runner_image,
    })
    agent_command = [
        "uv", "run", "--project", "agent", "hospital-agent",
        "{prompt}", "--patient-id", "{patient_id}", "--max-actions", str(args.max_actions),
    ]
    run_checked([
        "uv", "run", "--project", "agent", "hospital-agent-benchmark", "run",
        "--tasks", str(tasks_path), "--answer-key", str(answer_key_path),
        "--agent-name", args.agent_name, "--command-json", json.dumps(agent_command),
        "--timeout", str(args.timeout_seconds), "--responses-output", str(responses_path),
        "--output", str(report_path),
    ], env=agent_environment)

    print("Experiment completed.")
    print(f"Run ID: {run_id}")
    print(f"Report: {report_path}")
    print(f"Responses: {responses_path}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, TimeoutError) as exception:
        print(f"Experiment failed: {exception}", file=sys.stderr)
        raise SystemExit(1) from exception
