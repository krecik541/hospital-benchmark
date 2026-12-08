#!/usr/bin/env python3
"""Generate a reproducible, isolated Synthea FHIR R4 cohort."""

import argparse
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SYNTHEA_ROOT = PROJECT_ROOT.parent / "synthea"
SYNTHEA_REPOSITORY_URL = "https://github.com/synthetichealth/synthea.git"


def ensure_synthea_repository() -> tuple[Path, str, list[str]]:
    if os.name == "nt":
        launcher = SYNTHEA_ROOT / "run_synthea.bat"
        wrapper = SYNTHEA_ROOT / "gradlew.bat"
    else:
        launcher = SYNTHEA_ROOT / "run_synthea"
        wrapper = SYNTHEA_ROOT / "gradlew"
    if not SYNTHEA_ROOT.exists():
        if shutil.which("git") is None:
            raise RuntimeError("Git is required to download Synthea automatically")
        subprocess.run(
            ["git", "clone", "--depth", "1", SYNTHEA_REPOSITORY_URL, str(SYNTHEA_ROOT)],
            check=True,
        )
    if not launcher.is_file() or not wrapper.is_file():
        raise FileNotFoundError(
            f"Synthea checkout is incomplete for this platform: expected {launcher} and {wrapper}"
        )
    if shutil.which("java") is None:
        raise RuntimeError("Java 17 or newer is required to run Synthea")

    commit = subprocess.run(
        ["git", "-C", str(SYNTHEA_ROOT), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "-C", str(SYNTHEA_ROOT), "status", "--porcelain", "--untracked-files=no"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    modified_paths = [line[3:] for line in status]
    return launcher, commit, modified_paths


def generate_patients(count: int, seed: int, state: str) -> Path:
    if not 1 <= count <= 10_000:
        raise ValueError("count must be between 1 and 10000")
    if not state.strip():
        raise ValueError("state must not be empty")

    launcher, synthea_commit, synthea_modified_paths = ensure_synthea_repository()
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{seed}"
    output_root = PROJECT_ROOT / "data" / "generated" / run_id
    output_root.mkdir(parents=True, exist_ok=False)
    relative_output_root = Path(os.path.relpath(output_root, SYNTHEA_ROOT)).as_posix()

    command = (
        ["cmd.exe", "/c", str(launcher)]
        if os.name == "nt"
        else [shutil.which("sh") or "sh", str(launcher)]
    )
    command.extend([
        "-s",
        str(seed),
        "-p",
        str(count),
        f"--exporter.baseDirectory={relative_output_root}/",
        "--exporter.fhir.export=true",
        "--exporter.fhir.transaction_bundle=true",
        "--exporter.fhir.use_uuid_filenames=true",
        state,
    ])
    subprocess.run(command, cwd=SYNTHEA_ROOT, check=True)

    bundle_directory = output_root / "fhir"
    bundles = list(bundle_directory.glob("*.json")) if bundle_directory.is_dir() else []
    if not bundles:
        raise RuntimeError(f"Synthea produced no FHIR JSON bundles in {bundle_directory}")
    metadata = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requested_patient_count": count,
        "seed": seed,
        "state": state,
        "synthea_repository": SYNTHEA_REPOSITORY_URL,
        "synthea_commit": synthea_commit,
        "synthea_modified_paths": synthea_modified_paths,
        "bundle_count_including_shared_resources": len(bundles),
    }
    with (output_root / "run-metadata.json").open("w", encoding="utf-8") as output:
        json.dump(metadata, output, ensure_ascii=False, indent=2, sort_keys=True)
        output.write("\n")
    print(f"Generated {len(bundles)} FHIR bundles in {bundle_directory}")
    print(f"Run ID: {run_id}")
    print(f"Run metadata: {output_root / 'run-metadata.json'}")
    return bundle_directory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261114)
    parser.add_argument("--state", default="Massachusetts")
    args = parser.parse_args()
    generate_patients(args.count, args.seed, args.state)


if __name__ == "__main__":
    main()
