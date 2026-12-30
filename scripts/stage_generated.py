#!/usr/bin/env python3
"""Safely stage generated FHIR bundles in the Docker import directory."""

import argparse
import json
import shutil
from pathlib import Path


def _remove_unresolved_location_references(value: object) -> bool:
    changed = False
    if isinstance(value, dict):
        for key, child in list(value.items()):
            if (
                key == "reference"
                and isinstance(child, str)
                and child.startswith("Location?identifier=")
                and child.endswith("|null")
            ):
                del value[key]
                changed = True
            else:
                changed = _remove_unresolved_location_references(child) or changed
    elif isinstance(value, list):
        for child in value:
            changed = _remove_unresolved_location_references(child) or changed
    return changed


def _load_bundle(path: Path) -> dict:
    with path.open(encoding="utf-8") as bundle_file:
        bundle = json.load(bundle_file)
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise ValueError(f"Not a FHIR Bundle: {path.name}")
    return bundle


def staged_bundle_matches(source_path: Path, staged_path: Path) -> bool:
    source_bundle = _load_bundle(source_path)
    staged_bundle = _load_bundle(staged_path)
    _remove_unresolved_location_references(source_bundle)
    return source_bundle == staged_bundle


def stage_bundles(input_dir: Path, output_dir: Path) -> int:
    source = input_dir.resolve()
    destination = output_dir.resolve()
    if not source.is_dir():
        raise NotADirectoryError(source)
    if source == destination or source in destination.parents:
        raise ValueError("Import directory must not be inside the generated input directory")

    bundles = sorted(source.glob("*.json"))
    if not bundles:
        raise ValueError(f"No JSON files found in {source}")
    for path in bundles:
        _load_bundle(path)

    destination.mkdir(parents=True, exist_ok=True)
    conflicts = [path.name for path in bundles if (destination / path.name).exists()]
    if conflicts:
        raise FileExistsError(
            "Refusing to overwrite existing import files: " + ", ".join(conflicts[:10])
        )
    for path in bundles:
        bundle = _load_bundle(path)
        if _remove_unresolved_location_references(bundle):
            (destination / path.name).write_text(
                json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        else:
            shutil.copy2(path, destination / path.name)
    return len(bundles)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output-dir", default=Path("data/import/fhir"), type=Path)
    args = parser.parse_args()
    try:
        count = stage_bundles(args.input_dir, args.output_dir)
    except (OSError, ValueError, json.JSONDecodeError) as exception:
        parser.error(str(exception))
    print(f"Staged {count} FHIR bundles in {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
