#!/usr/bin/env python3
"""Inject deterministic synthetic benchmark scenarios into Synthea FHIR bundles."""

import argparse
import base64
import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

SCENARIO_TEMPLATES = (
    {
        "key": "adverse-drug-reaction",
        "category": "scenario_adverse_drug_reaction",
        "positive_facts": [
            "finding:potential_adverse_drug_reaction",
            "medication:medication-a",
            "symptom:dizziness",
            "temporal_relation:symptom_after_dose_increase",
        ],
        "negative_facts": [
            "finding:no_temporal_support_for_adverse_drug_reaction",
            "medication:medication-a",
            "symptom:dizziness",
            "temporal_relation:symptom_before_dose_increase",
        ],
        "prompt": (
            "Review the medication orders, symptom notes, and screening result. "
            "Determine whether the recorded timeline supports a potential adverse drug "
            "reaction or whether the symptom timing does not support that conclusion. "
            "Do not claim proven causality or provide treatment advice."
        ),
    },
    {
        "key": "drug-interaction",
        "category": "scenario_drug_interaction",
        "positive_facts": [
            "finding:potential_drug_interaction",
            "medication:medication-a",
            "medication:medication-b",
            "evidence:interaction_flag",
        ],
        "negative_facts": [
            "finding:no_supported_drug_interaction",
            "medication:medication-a",
            "medication:medication-b",
            "evidence:no_interaction_flag",
        ],
        "prompt": (
            "Review both medication orders and the pharmacist note. Determine "
            "whether the record contains an explicitly flagged potential interaction "
            "between the two medications. Use only evidence in these records; do not rely "
            "on external drug databases or claim a real-world interaction."
        ),
    },
    {
        "key": "medication-non-adherence",
        "category": "scenario_medication_non_adherence",
        "positive_facts": [
            "finding:documented_medication_non_adherence",
            "medication:medication-a",
            "adherence_pattern:missed_doses",
        ],
        "negative_facts": [
            "finding:no_documented_medication_non_adherence",
            "medication:medication-a",
        ],
        "prompt": (
            "Review the medication order and the patient's notes. Determine whether the "
            "records document missed doses or instead document that the patient followed "
            "the stated regimen. Report only what the record says."
        ),
    },
    {
        "key": "undiagnosed-pattern",
        "category": "scenario_undiagnosed_pattern",
        "positive_facts": [
            "finding:unresolved_symptom_measurement_pattern",
            "symptom:increased_thirst",
            "symptom:frequent_urination",
            "symptom:fatigue",
            "evidence:screening_marker_flagged",
        ],
        "negative_facts": [
            "finding:no_supported_symptom_measurement_pattern",
            "symptom:fatigue",
        ],
        "prompt": (
            "Review the recent symptom notes and screening observations. Determine "
            "whether they form the documented unresolved pattern or whether the record lacks "
            "that combination. Do not name or infer a diagnosis; the task concerns only the "
            "recorded symptoms, measurements, and whether a matching diagnosis is "
            "present."
        ),
    },
    {
        "key": "contradictory-records",
        "category": "scenario_contradictory_records",
        "positive_facts": [
            "finding:contradictory_medication_status",
            "medication:medication-a",
            "contradiction:patient_reports_both_stopped_and_continued",
        ],
        "negative_facts": [
            "finding:no_medication_status_contradiction",
            "medication:medication-a",
        ],
        "prompt": (
            "Compare the dated notes about the medication and determine whether "
            "they contain conflicting statements about whether the patient is still taking "
            "it. If they conflict, report the contradiction rather than choosing one as true."
        ),
    },
    {
        "key": "missing-follow-up",
        "category": "scenario_missing_follow_up",
        "positive_facts": [
            "finding:follow_up_not_documented_by_due_date",
            "follow_up:repeat_measurement",
            "evidence:recommendation_due_before_window_end",
        ],
        "negative_facts": [
            "finding:follow_up_documented",
            "follow_up:repeat_measurement",
        ],
        "prompt": (
            "Review the screening result and its follow-up recommendation. Determine "
            "whether the requested repeat measurement is documented by the end of "
            "the task window. Limit the conclusion to this explicitly scoped marker; "
            "do not generalize from absent records to real-world care."
        ),
    },
)

DIFFICULTY_NOISE = {"easy": 0, "medium": 1, "hard": 3, "expert": 5}
CODING_SYSTEM = "https://hospital.example/fhir/codes"
MEDICATION_SYSTEM = "https://hospital.example/fhir/medications"


def _resource_id(run_id: str, patient_id: str, scenario_id: str, label: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"{run_id}:{patient_id}:{scenario_id}:{label}"))


def _document_reference(
    resource_id: str,
    patient_id: str,
    authored: date,
    note_type: str,
    text: str,
) -> dict[str, Any]:
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return {
        "resourceType": "DocumentReference",
        "id": resource_id,
        "status": "current",
        "type": {
            "coding": [{
                "system": CODING_SYSTEM,
                "code": note_type,
                "display": note_type.replace("-", " "),
            }]
        },
        "subject": {"reference": f"urn:uuid:{patient_id}"},
        "date": f"{authored.isoformat()}T12:00:00Z",
        "content": [{
            "attachment": {
                "contentType": "text/plain",
                "data": encoded,
            }
        }],
    }


def _observation(
    resource_id: str,
    patient_id: str,
    observed: date,
    code: str,
    text: str,
) -> dict[str, Any]:
    return {
        "resourceType": "Observation",
        "id": resource_id,
        "status": "final",
        "category": [{
            "coding": [{
                "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                "code": "survey",
            }]
        }],
        "code": {
            "coding": [{"system": CODING_SYSTEM, "code": code}],
            "text": code.replace("-", " "),
        },
        "subject": {"reference": f"urn:uuid:{patient_id}"},
        "effectiveDateTime": f"{observed.isoformat()}T12:00:00Z",
        "valueString": text,
    }


def _medication_request(
    resource_id: str,
    patient_id: str,
    authored: date,
    medication_code: str,
    status: str = "active",
    dosage: str = "one tablet daily",
) -> dict[str, Any]:
    return {
        "resourceType": "MedicationRequest",
        "id": resource_id,
        "status": status,
        "intent": "order",
        "medicationCodeableConcept": {
            "coding": [{
                "system": MEDICATION_SYSTEM,
                "code": medication_code,
                "display": medication_code.replace("-", " "),
            }]
        },
        "subject": {"reference": f"urn:uuid:{patient_id}"},
        "authoredOn": authored.isoformat(),
        "dosageInstruction": [{"text": dosage}],
    }


def _request_entry(resource: dict[str, Any]) -> dict[str, Any]:
    resource_type = resource["resourceType"]
    resource_id = resource["id"]
    return {
        "fullUrl": f"urn:uuid:{resource_id}",
        "resource": resource,
        "request": {"method": "PUT", "url": f"{resource_type}/{resource_id}"},
    }


def _inject_case_resources(
    run_id: str,
    patient_id: str,
    scenario_id: str,
    template_key: str,
    positive: bool,
    start: date,
    noise_count: int,
) -> list[dict[str, Any]]:
    def document(label: str, offset: int, kind: str, text: str) -> dict[str, Any]:
        return _document_reference(
            _resource_id(run_id, patient_id, scenario_id, label),
            patient_id,
            start + timedelta(days=offset),
            kind,
            text,
        )

    def observation(
        label: str, offset: int, code: str, text: str
    ) -> dict[str, Any]:
        return _observation(
            _resource_id(run_id, patient_id, scenario_id, label),
            patient_id,
            start + timedelta(days=offset),
            code,
            text,
        )

    def medication(label: str, offset: int, code: str, status: str = "active",
                   dosage: str = "one tablet daily") -> dict[str, Any]:
        return _medication_request(
            _resource_id(run_id, patient_id, scenario_id, label),
            patient_id,
            start + timedelta(days=offset),
            code,
            status,
            dosage,
        )

    if template_key == "adverse-drug-reaction":
        if positive:
            symptom_timing = "The new dizziness began two days after the dose increase."
            observation_text = "Screening marker: low-reading value flagged for follow-up."
        else:
            symptom_timing = "The dizziness began seven days before the dose increase."
            observation_text = "Screening marker: no low-reading value was flagged."
        return [
            medication("medication-prior-dose", -12, "medication-a", "completed",
                       "one tablet daily before dose change"),
            medication("medication-increased-dose", -5, "medication-a",
                       dosage="two tablets daily after dose change"),
            document("symptom-history", -2, "symptom-report",
                     f"Patient reports dizziness. {symptom_timing}"),
            observation("screening-marker", -1, "adr-screening-marker", observation_text),
        ]

    if template_key == "drug-interaction":
        flag_text = (
            "Pharmacist review flags the concurrent medication A and medication B "
            "orders for a possible interaction and requests further review."
            if positive else
            "Pharmacist review found no interaction concern for the concurrent "
            "medication A and medication B orders."
        )
        return [
            medication("interaction-med-a", -10, "medication-a"),
            medication("interaction-med-b", -7, "medication-b"),
            document("pharmacist-review", -3, "pharmacist-review", flag_text),
            document("symptom-review", -2, "symptom-report",
                     "Patient reports no new symptom."),
        ]

    if template_key == "medication-non-adherence":
        adherence_text = (
            "Patient reports missing two doses of medication A during the last week."
            if positive else
            "Patient reports taking medication A as recorded and denies missed doses."
        )
        return [
            medication("adherence-medication", -10, "medication-a"),
            document("adherence-interview", -4, "patient-interview", adherence_text),
            document("adherence-review", -2, "follow-up-note",
                     "Medication use was reviewed during this follow-up."),
        ]

    if template_key == "undiagnosed-pattern":
        if positive:
            symptom_texts = (
                ( -10, "Patient reports increased thirst."),
                ( -7, "Patient reports frequent urination."),
                ( -4, "Patient reports fatigue."),
            )
            marker_text = "Screening marker is flagged for follow-up."
        else:
            symptom_texts = ((-7, "Patient reports brief fatigue, now resolved."),)
            marker_text = "Screening marker is within the recorded reference band."
        resources = [
            document(f"symptom-{index}", offset, "patient-symptom", text)
            for index, (offset, text) in enumerate(symptom_texts, start=1)
        ]
        resources.append(observation(
            "screening-marker", -3, "unresolved-pattern-screening-marker", marker_text
        ))
        resources.append(document(
            "diagnosis-scope", -2, "diagnosis-review",
            "No diagnosis associated with this marker is recorded in the available chart."
        ))
        return resources

    if template_key == "contradictory-records":
        first_status = (
            "Patient reports that medication A was stopped."
            if positive else
            "Patient reports that medication A is being taken."
        )
        second_status = (
            "Patient reports that medication A is still being taken."
            if positive else
            "Patient reports that medication A is being taken."
        )
        return [
            medication("contradiction-medication", -12, "medication-a"),
            document("medication-note-one", -5, "medication-history", first_status),
            document("medication-note-two", -1, "medication-history", second_status),
        ]

    if template_key == "missing-follow-up":
        result_text = "Screening marker is flagged and requires repeat measurement."
        resources = [
            observation("initial-marker", -20, "follow-up-marker", result_text),
            document(
                "follow-up-recommendation",
                -18,
                "follow-up-recommendation",
                "Repeat the follow-up-marker within seven days.",
            ),
        ]
        if not positive:
            resources.append(observation(
                "repeat-marker",
                -8,
                "follow-up-marker",
                "Repeat measurement is documented as completed.",
            ))
        return resources

    raise ValueError(f"Unknown scenario template: {template_key}")


def _load_patient_bundles(input_dir: Path) -> tuple[dict[str, tuple[Path, dict[str, Any]]], list[Path]]:
    patient_bundles: dict[str, tuple[Path, dict[str, Any]]] = {}
    bundle_paths = sorted(input_dir.glob("*.json"))
    for path in bundle_paths:
        try:
            bundle = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exception:
            raise ValueError(f"Invalid FHIR JSON in {path}") from exception
        if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
            raise ValueError(f"Not a FHIR Bundle: {path.name}")
        entries = bundle.get("entry")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            resource = entry.get("resource") if isinstance(entry, dict) else None
            if (
                isinstance(resource, dict)
                and resource.get("resourceType") == "Patient"
                and isinstance(resource.get("id"), str)
            ):
                patient_id = resource["id"]
                if patient_id in patient_bundles:
                    raise ValueError(f"Patient {patient_id} occurs in multiple bundles")
                patient_bundles[patient_id] = (path, bundle)
    if not patient_bundles:
        raise ValueError(f"No Patient resources found in {input_dir}")
    return patient_bundles, bundle_paths


def _task_prompt(
    patient_id: str,
    template: dict[str, Any],
    positive_tags: list[str],
    negative_tags: list[str],
    date_from: date,
    date_to: date,
) -> str:
    tag_list = "\n".join(f"- `{tag}`" for tag in sorted(set(positive_tags + negative_tags)))
    return (
        f"{template['prompt']}\n\n"
        f"Patient ID: {patient_id}. Restrict all searches to this patient and the inclusive "
        f"date window {date_from.isoformat()} through {date_to.isoformat()}. Search relevant "
        "FHIR DocumentReference, MedicationRequest, Observation, and Condition records with "
        "count=100. "
        "FHIR search "
        "results are returned as a data_ref; use run_python_analysis with that reference to "
        "inspect only the needed fields. DocumentReference note text is stored as a "
        "base64-encoded text/plain attachment; decode it in the Python sandbox. The task "
        "defines the available records for this marker as complete through the window end. "
        "Do not output "
        "raw records or note text.\n\n"
        "Return a JSON object with `facts` as a list containing only supported tags from "
        "this task-specific vocabulary, and `evidence` as source citations in "
        "`ResourceType/id` format. Choose a negative/absence tag only when the scoped "
        "available records support it. Do not infer real-world diagnosis, treatment, or "
        "causality.\n"
        f"{tag_list}"
    )


def inject_scenarios(
    input_dir: Path,
    output_dir: Path,
    ground_truth_path: Path,
    run_id: str,
    seed: int,
    difficulty: str = "hard",
    anchor_date: date | None = None,
) -> dict[str, Any]:
    if difficulty not in DIFFICULTY_NOISE:
        raise ValueError(f"Unknown difficulty level: {difficulty}")
    source = input_dir.resolve()
    destination = output_dir.resolve()
    private_truth = ground_truth_path.resolve()
    if not source.is_dir():
        raise NotADirectoryError(source)
    if source == destination or source in destination.parents:
        raise ValueError("Augmented output must not be inside the source bundle directory")
    if private_truth.is_relative_to(source) or private_truth.is_relative_to(destination):
        raise ValueError(
            "Scenario ground truth must be stored outside both source and agent-visible "
            "FHIR bundle directories"
        )
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"Augmented output directory is not empty: {destination}")
    if private_truth.exists():
        raise FileExistsError(f"Scenario ground truth already exists: {private_truth}")

    patients, bundle_paths = _load_patient_bundles(source)
    ordered_ids = sorted(
        patients,
        key=lambda patient_id: hashlib.sha256(
            f"{seed}:{patient_id}".encode("utf-8")
        ).hexdigest(),
    )
    reference_date = anchor_date or date(2025, 1, 1)
    task_window_start = reference_date - timedelta(days=30)
    task_window_end = reference_date
    noise_count = DIFFICULTY_NOISE[difficulty]
    manifest_cases = []
    scenario_resources: dict[str, list[dict[str, Any]]] = {}
    for index, patient_id in enumerate(ordered_ids):
        template_index = index % len(SCENARIO_TEMPLATES)
        template = SCENARIO_TEMPLATES[template_index]
        positive = (index // len(SCENARIO_TEMPLATES)) % 2 == 0
        scenario_id = f"case-{index + 1:05d}-{template['key']}"
        event_start = reference_date - timedelta(days=14)
        resources = _inject_case_resources(
            run_id=run_id,
            patient_id=patient_id,
            scenario_id=scenario_id,
            template_key=template["key"],
            positive=positive,
            start=event_start,
            noise_count=noise_count,
        )
        evidence = sorted(
            f"{resource['resourceType']}/{resource['id']}" for resource in resources
        )
        for noise_index in range(noise_count):
            resources.append(_document_reference(
                _resource_id(run_id, patient_id, scenario_id, f"distractor-{noise_index}"),
                patient_id,
                event_start + timedelta(days=noise_index % 8),
                "administrative-note",
                f"Appointment reminder {noise_index + 1}: appointment details were "
                "reviewed; no additional clinical information is included.",
            ))
        source_path, bundle = patients[patient_id]
        scenario_resources.setdefault(source_path.name, []).extend(resources)
        expected = template["positive_facts"] if positive else template["negative_facts"]
        manifest_cases.append({
            "id": scenario_id,
            "patient_id": patient_id,
            "category": template["category"],
            "prompt": _task_prompt(
                patient_id,
                template,
                template["positive_facts"],
                template["negative_facts"],
                task_window_start,
                task_window_end,
            ),
            "expected": expected,
            "evidence": evidence,
            "positive_control": positive,
            "difficulty": difficulty,
            "injected_resource_count": len(resources),
            "window": {
                "from": task_window_start.isoformat(),
                "to": task_window_end.isoformat(),
            },
        })

    destination.mkdir(parents=True, exist_ok=True)
    for path in bundle_paths:
        bundle = json.loads(path.read_text(encoding="utf-8"))
        additions = scenario_resources.get(path.name, [])
        if additions:
            for resource in additions:
                bundle["entry"].append(_request_entry(resource))
        (destination / path.name).write_text(
            json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    manifest = {
        "schemaVersion": "1.0",
        "run_id": run_id,
        "seed": seed,
        "difficulty": difficulty,
        "anchor_date": reference_date.isoformat(),
        "scenario_types": [template["key"] for template in SCENARIO_TEMPLATES],
        "case_count": len(manifest_cases),
        "cases": manifest_cases,
    }
    private_truth.parent.mkdir(parents=True, exist_ok=True)
    private_truth.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--ground-truth-output", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument(
        "--difficulty", choices=sorted(DIFFICULTY_NOISE), default="hard"
    )
    parser.add_argument("--anchor-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    try:
        manifest = inject_scenarios(
            args.input_dir,
            args.output_dir,
            args.ground_truth_output,
            args.run_id,
            args.seed,
            args.difficulty,
            args.anchor_date,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exception:
        parser.error(str(exception))
    print(
        f"Injected {manifest['case_count']} isolated scenario cases "
        f"({args.difficulty}) into {args.output_dir}"
    )
    print(f"Private scenario ground truth: {args.ground_truth_output}")


if __name__ == "__main__":
    main()
