#!/usr/bin/env python3
"""Print a comma-separated allowlist of Patient IDs in FHIR bundle JSON files."""

import argparse
import json
import re
from pathlib import Path


def get_patient_ids(input_directory: Path) -> list[str]:
    if not input_directory.is_dir():
        raise NotADirectoryError(input_directory)

    patient_ids = set()
    for path in input_directory.glob("*.json"):
        with path.open(encoding="utf-8") as source:
            bundle = json.load(source)
        if bundle.get("resourceType") != "Bundle":
            continue
        for entry in bundle.get("entry", []):
            resource = entry.get("resource", {}) if isinstance(entry, dict) else {}
            patient_id = resource.get("id")
            if resource.get("resourceType") != "Patient" or not isinstance(patient_id, str):
                continue
            if not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", patient_id):
                raise ValueError(f"Invalid FHIR Patient ID in {path.name}")
            patient_ids.add(patient_id)

    if not patient_ids:
        raise ValueError(f"No Patient resources found in {input_directory}")
    if len(patient_ids) > 500:
        raise ValueError("The backend currently allows at most 500 scoped Patient IDs")
    return sorted(patient_ids)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    args = parser.parse_args()
    print(",".join(get_patient_ids(args.input_dir)))


if __name__ == "__main__":
    main()
