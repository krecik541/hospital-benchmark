#!/usr/bin/env python3
"""Extract deterministic, evaluator-only facts from Synthea FHIR bundles."""

import argparse
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TRACKED_RESOURCE_TYPES = {
    "AllergyIntolerance",
    "CarePlan",
    "Condition",
    "DiagnosticReport",
    "DocumentReference",
    "Encounter",
    "Goal",
    "MedicationAdministration",
    "MedicationRequest",
    "Observation",
    "Procedure",
    "ServiceRequest",
}
PATIENT_REFERENCE_FIELDS = ("subject", "patient", "beneficiary", "individual")
REFERENCE_FIELDS = (
    "subject",
    "patient",
    "beneficiary",
    "individual",
    "encounter",
    "context",
    "basedOn",
    "reasonReference",
    "result",
    "medicationReference",
)
CODE_FIELDS = ("code", "medicationCodeableConcept", "description")
DATE_FIELDS = (
    "onsetDateTime",
    "onsetPeriod",
    "effectiveDateTime",
    "effectivePeriod",
    "startDate",
    "targetDate",
    "period",
    "authoredOn",
    "issued",
    "date",
    "performedDateTime",
    "performedPeriod",
    "occurrenceDateTime",
    "occurrencePeriod",
)
VALUE_FIELDS = (
    "valueQuantity",
    "valueCodeableConcept",
    "valueString",
    "valueBoolean",
    "valueInteger",
    "valueRange",
    "valueRatio",
)
ACTIVE_CONDITION_STATUSES = {"active", "recurrence", "relapse"}
INACTIVE_CONDITION_STATUSES = {"inactive", "remission", "resolved"}
TRACKED_RESOURCE_TYPE_LIST = sorted(TRACKED_RESOURCE_TYPES)


def _reference_value(value: Any) -> str | None:
    if isinstance(value, dict):
        reference = value.get("reference")
        return reference if isinstance(reference, str) else None
    return None


def _patient_id_from_reference(
    reference: str | None,
    full_url_resources: dict[str, dict[str, Any]],
) -> str | None:
    if not reference:
        return None
    if reference.startswith("Patient/"):
        return reference.split("/", 1)[1]
    target = full_url_resources.get(reference)
    if target and target.get("resourceType") == "Patient":
        patient_id = target.get("id")
        return patient_id if isinstance(patient_id, str) else None
    return None


def _reference_target(
    reference: str | None,
    full_url_resources: dict[str, dict[str, Any]],
) -> tuple[str | None, str | None]:
    if not reference:
        return None, None
    target = full_url_resources.get(reference)
    if target is not None:
        resource_type = target.get("resourceType")
        resource_id = target.get("id")
        if isinstance(resource_type, str) and isinstance(resource_id, str):
            return resource_type, resource_id
    parts = reference.split("/")
    if len(parts) >= 2 and parts[0] in TRACKED_RESOURCE_TYPES | {"Patient"}:
        return parts[0], parts[1]
    return None, None


def _reference_entries(value: Any) -> list[dict[str, Any]]:
    entries = value if isinstance(value, list) else [value]
    return [
        entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("reference"), str)
    ]


def _resource_references(
    resource: dict[str, Any],
    full_url_resources: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    references = []
    for field in REFERENCE_FIELDS:
        for entry in _reference_entries(resource.get(field)):
            reference = entry["reference"]
            target_type, target_id = _reference_target(reference, full_url_resources)
            relationship = {"field": field, "reference": reference}
            if target_type and target_id:
                relationship["targetResourceType"] = target_type
                relationship["targetId"] = target_id
            references.append(relationship)
    return sorted(
        references,
        key=lambda item: (
            item["field"],
            item.get("targetResourceType", ""),
            item.get("targetId", ""),
            item["reference"],
        ),
    )


def _codes(resource: dict[str, Any]) -> list[dict[str, Any]]:
    coding = []
    for field in CODE_FIELDS:
        codeable = resource.get(field)
        if not isinstance(codeable, dict):
            continue
        codings = codeable.get("coding", [])
        if isinstance(codings, list):
            for item in codings:
                if isinstance(item, dict):
                    coding.append({
                        key: item[key]
                        for key in ("system", "code", "display")
                        if isinstance(item.get(key), str)
                    })
        if isinstance(codeable.get("text"), str):
            coding.append({"text": codeable["text"]})
    return coding


def _first_present(resource: dict[str, Any], fields: tuple[str, ...]) -> Any:
    for field in fields:
        if field in resource:
            return resource[field]
    return None


def _fact(
    resource: dict[str, Any],
    full_url_resources: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    fact: dict[str, Any] = {
        "resourceType": resource["resourceType"],
        "id": resource.get("id"),
    }
    for field in (
        "status",
        "clinicalStatus",
        "verificationStatus",
        "intent",
        "class",
        "category",
    ):
        if field in resource:
            fact[field] = resource[field]
    codes = _codes(resource)
    if codes:
        fact["codes"] = codes
    date = _first_present(resource, DATE_FIELDS)
    if date is not None:
        fact["date"] = date
    value = _first_present(resource, VALUE_FIELDS)
    if value is not None:
        fact["value"] = value
    for field in (
        "component",
        "referenceRange",
        "medicationReference",
        "dosageInstruction",
        "reasonCode",
    ):
        if field in resource:
            fact[field] = resource[field]
    references = _resource_references(resource, full_url_resources)
    if references:
        fact["references"] = references
    return fact


def _date_value(value: Any) -> str | None:
    if isinstance(value, str) and value:
        return value
    if isinstance(value, dict):
        start = value.get("start")
        end = value.get("end")
        if isinstance(start, str) and start:
            return start
        if isinstance(end, str) and end:
            return end
    return None


def _date_sort_key(value: Any) -> tuple[datetime, str] | None:
    date_value = _date_value(value)
    if date_value is None:
        return None
    try:
        parsed = datetime.fromisoformat(date_value.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
        for date_format in ("%Y", "%Y-%m"):
            try:
                parsed = datetime.strptime(date_value, date_format)
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc), date_value


def _code_values(value: Any) -> set[str]:
    if not isinstance(value, dict):
        return set()
    coding = value.get("coding", [])
    if not isinstance(coding, list):
        return set()
    return {
        entry["code"].lower()
        for entry in coding
        if isinstance(entry, dict) and isinstance(entry.get("code"), str)
    }


def _knowledge_assertions(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    assertions = []
    for fact in facts:
        resource_type = fact["resourceType"]
        resource_id = fact["id"]
        evidence = [f"{resource_type}/{resource_id}"]
        if resource_type == "Condition":
            codes = _code_values(fact.get("clinicalStatus"))
            has_active = bool(codes & ACTIVE_CONDITION_STATUSES)
            has_inactive = bool(codes & INACTIVE_CONDITION_STATUSES)
            if has_active and not has_inactive:
                state, value = "known_true", True
            elif has_inactive and not has_active:
                state, value = "known_false", False
            else:
                state, value = "unknown", None
            assertions.append({
                "subject": f"Condition/{resource_id}",
                "predicate": "condition.currently_active",
                "state": state,
                "value": value,
                "statusCodes": sorted(codes),
                "evidence": evidence,
            })
        elif resource_type == "MedicationRequest":
            status = fact.get("status")
            if status == "active":
                state, value = "known_true", True
            elif isinstance(status, str) and status in {
                "on-hold", "cancelled", "completed", "entered-in-error",
                "stopped", "draft",
            }:
                state, value = "known_false", False
            else:
                state, value = "unknown", None
            assertions.extend([
                {
                    "subject": f"MedicationRequest/{resource_id}",
                    "predicate": "medication_request.active",
                    "state": state,
                    "value": value,
                    "evidence": evidence,
                },
                {
                    "subject": f"MedicationRequest/{resource_id}",
                    "predicate": "medication.currently_taken",
                    "state": "unknown",
                    "value": None,
                    "evidence": evidence,
                },
            ])
        elif resource_type == "AllergyIntolerance":
            codes = _code_values(fact.get("verificationStatus"))
            if "confirmed" in codes and "refuted" not in codes:
                state, value = "known_true", True
            elif "refuted" in codes and "confirmed" not in codes:
                state, value = "known_false", False
            else:
                state, value = "unknown", None
            assertions.append({
                "subject": f"AllergyIntolerance/{resource_id}",
                "predicate": "allergy.confirmed",
                "state": state,
                "value": value,
                "statusCodes": sorted(codes),
                "evidence": evidence,
            })
    return sorted(assertions, key=lambda item: (item["subject"], item["predicate"]))


def _observation_trends(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for fact in facts:
        if fact["resourceType"] != "Observation":
            continue
        date_sort = _date_sort_key(fact.get("date"))
        value = fact.get("value")
        quantity = value if isinstance(value, dict) else {}
        numeric_value = quantity.get("value")
        codes = fact.get("codes")
        unit = quantity.get("unit")
        if (
            date_sort is None
            or not isinstance(codes, list)
            or not codes
            or not isinstance(unit, str)
            or not unit
            or isinstance(numeric_value, bool)
            or not isinstance(numeric_value, (int, float))
            or not math.isfinite(numeric_value)
        ):
            continue
        key = json.dumps(
            {"codes": sorted(codes, key=lambda item: json.dumps(item, sort_keys=True)),
             "unit": unit},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        groups.setdefault(key, []).append({
            "codes": codes,
            "unit": unit,
            "id": fact["id"],
            "date": _date_value(fact.get("date")),
            "value": numeric_value,
            "_dateSort": date_sort[0],
        })

    trends = []
    for observations in groups.values():
        if len(observations) < 2:
            continue
        observations.sort(key=lambda item: (item["_dateSort"], item["id"]))
        first = observations[0]
        last = observations[-1]
        delta = last["value"] - first["value"]
        rounded_delta = round(delta, 12)
        trends.append({
            "codes": first["codes"],
            "unit": first["unit"],
            "measurementCount": len(observations),
            "first": {key: first[key] for key in ("id", "date", "value")},
            "last": {key: last[key] for key in ("id", "date", "value")},
            "delta": rounded_delta,
            "direction": (
                "increased"
                if rounded_delta > 0
                else "decreased"
                if rounded_delta < 0
                else "unchanged"
            ),
            "evidence": [f"Observation/{item['id']}" for item in observations],
        })
    return sorted(trends, key=lambda item: json.dumps(item["codes"], sort_keys=True))


def extract_ground_truth(bundles: list[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    resources: list[tuple[str, dict[str, Any]]] = []
    full_url_resources: dict[str, dict[str, Any]] = {}
    for file_name, bundle in bundles:
        entries = bundle.get("entry", [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("resource"), dict):
                continue
            resource = entry["resource"]
            full_url = entry.get("fullUrl")
            if isinstance(full_url, str):
                full_url_resources[full_url] = resource
            resources.append((file_name, resource))

    patients: dict[str, dict[str, Any]] = {}
    for file_name, resource in resources:
        if resource.get("resourceType") != "Patient" or not isinstance(resource.get("id"), str):
            continue
        patient_id = resource["id"]
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", patient_id):
            raise ValueError(f"Invalid FHIR Patient ID: {patient_id!r}")
        patient = {
            "patient": {
                key: resource[key]
                for key in ("id", "gender", "birthDate", "deceasedBoolean", "deceasedDateTime")
                if key in resource
            },
            "facts": [],
            "resourceCounts": {},
            "sourceBundles": set(),
        }
        patients.setdefault(patient_id, patient)
        patient["sourceBundles"].add(file_name)

    for file_name, resource in resources:
        resource_type = resource.get("resourceType")
        if resource_type not in TRACKED_RESOURCE_TYPES:
            continue
        patient_id = None
        for field in PATIENT_REFERENCE_FIELDS:
            patient_id = _patient_id_from_reference(
                _reference_value(resource.get(field)), full_url_resources
            )
            if patient_id:
                break
        if patient_id not in patients:
            continue
        patient = patients[patient_id]
        patient["facts"].append(_fact(resource, full_url_resources))
        patient["sourceBundles"].add(file_name)

    for patient in patients.values():
        patient["facts"].sort(
            key=lambda item: (
                item["resourceType"],
                str(item.get("date", "")),
                str(item.get("id", "")),
            )
        )
        patient["resourceCounts"] = dict(sorted(Counter(
            fact["resourceType"] for fact in patient["facts"]
        ).items()))
        patient["sourceBundles"] = sorted(patient["sourceBundles"])
        patient["resourceCoverage"] = {
            resource_type: (
                "known_true"
                if patient["resourceCounts"].get(resource_type, 0)
                else "unknown"
            )
            for resource_type in TRACKED_RESOURCE_TYPE_LIST
        }
        patient["timeline"] = sorted(
            [
                {
                    "date": _date_value(fact.get("date")),
                    "resourceType": fact["resourceType"],
                    "id": fact["id"],
                    "codes": fact.get("codes", []),
                    "status": fact.get("status"),
                    "clinicalStatus": fact.get("clinicalStatus"),
                    "verificationStatus": fact.get("verificationStatus"),
                    "intent": fact.get("intent"),
                    "value": fact.get("value"),
                    "evidence": f"{fact['resourceType']}/{fact['id']}",
                }
                for fact in patient["facts"]
                if _date_value(fact.get("date")) is not None
            ],
            key=lambda item: (
                _date_sort_key(item["date"]) or (datetime.max.replace(tzinfo=timezone.utc), ""),
                item["resourceType"],
                str(item["id"]),
            ),
        )
        patient["relations"] = sorted(
            [
                {
                    "source": f"{fact['resourceType']}/{fact['id']}",
                    "field": relation["field"],
                    "target": (
                        f"{relation['targetResourceType']}/{relation['targetId']}"
                        if relation.get("targetResourceType") and relation.get("targetId")
                        else relation["reference"]
                    ),
                }
                for fact in patient["facts"]
                for relation in fact.get("references", [])
            ],
            key=lambda item: (item["source"], item["field"], item["target"]),
        )
        patient["knowledge"] = _knowledge_assertions(patient["facts"])
        patient["derived"] = {
            "observationTrends": _observation_trends(patient["facts"]),
            "medicationUseCaveat": (
                "MedicationRequest records represent prescriptions, not proof of ingestion."
            ),
        }

    return {
        patient_id: {"schemaVersion": "2.0", **patient}
        for patient_id, patient in sorted(patients.items())
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path, help="Directory containing FHIR bundle JSON.")
    parser.add_argument("--output-dir", required=True, type=Path, help="Private evaluator-only output directory.")
    args = parser.parse_args()
    if not args.input_dir.is_dir():
        parser.error(f"Input directory does not exist: {args.input_dir}")
    if args.output_dir.resolve().is_relative_to(args.input_dir.resolve()):
        parser.error("Ground truth output must not be written into the agent-visible input directory.")
    if args.output_dir.exists() and any(args.output_dir.iterdir()):
        parser.error(f"Ground truth output directory must be empty: {args.output_dir}")
    args.output_dir.mkdir(parents=True, exist_ok=True)

    bundles = []
    for path in sorted(args.input_dir.glob("*.json")):
        with path.open(encoding="utf-8") as source:
            bundle = json.load(source)
        if bundle.get("resourceType") == "Bundle":
            bundles.append((path.name, bundle))
    ground_truth = extract_ground_truth(bundles)
    if not ground_truth:
        parser.error("No Patient resources found in the supplied FHIR bundles.")

    for patient_id, facts in ground_truth.items():
        destination = args.output_dir / f"{patient_id}.json"
        with destination.open("w", encoding="utf-8") as output:
            json.dump(facts, output, ensure_ascii=False, indent=2, sort_keys=True)
            output.write("\n")
    print(f"Extracted ground truth for {len(ground_truth)} patients into {args.output_dir}")


if __name__ == "__main__":
    main()
