#!/usr/bin/env python3
"""Generate and run deterministic, ground-truth-based agent benchmarks."""

import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as destination:
        json.dump(value, destination, ensure_ascii=False, indent=2, sort_keys=True)
        destination.write("\n")


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _append_task(
    tasks: list[dict[str, Any]],
    answer_key: dict[str, dict[str, Any]],
    patient_id: str,
    resource_type: str,
    suffix: str,
    category: str,
    prompt: str,
    expected: list[Any],
    evidence: list[str],
) -> None:
    task_id = f"{patient_id}-{resource_type.lower()}-{suffix}"
    tasks.append({
        "id": task_id,
        "patient_id": patient_id,
        "category": category,
        "answer_field": "facts",
        "evidence_field": "evidence",
        "prompt": prompt,
    })
    answer_key[task_id] = {
        "expected": expected,
        "evidence": sorted(set(evidence)),
    }


def _condition_state(facts: list[dict[str, Any]]) -> str:
    active_codes = {"active", "recurrence", "relapse"}
    inactive_codes = {"inactive", "remission", "resolved"}
    condition_facts = [
        fact for fact in facts if fact.get("resourceType") == "Condition"
    ]
    if not condition_facts:
        return "unknown"
    states = []
    for fact in condition_facts:
        clinical_status = fact.get("clinicalStatus")
        codings = clinical_status.get("coding", []) if isinstance(clinical_status, dict) else []
        codes = {
            entry["code"].lower()
            for entry in codings
            if isinstance(entry, dict) and isinstance(entry.get("code"), str)
        }
        if codes & active_codes and not codes & inactive_codes:
            states.append("known_true")
        elif codes & inactive_codes and not codes & active_codes:
            states.append("known_false")
        else:
            states.append("unknown")
    if "known_true" in states:
        return "known_true"
    if all(state == "known_false" for state in states):
        return "known_false"
    return "unknown"


def _set_metrics(expected: list[Any], actual: list[Any]) -> dict[str, float]:
    expected_set = {_canonical(item) for item in expected}
    actual_set = {_canonical(item) for item in actual}
    overlap = len(expected_set & actual_set)
    precision = overlap / len(actual_set) if actual_set else float(not expected_set)
    recall = overlap / len(expected_set) if expected_set else 1.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "matched": overlap,
        "expected": len(expected_set),
        "predicted": len(actual_set),
    }


def _validate_tasks(
    tasks: Any, answer_key: Any
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("Tasks file must contain a non-empty JSON array")
    if not isinstance(answer_key, dict):
        raise ValueError("Answer key must be a JSON object keyed by task ID")

    task_ids: set[str] = set()
    validated_tasks = []
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError("Every task must be a JSON object")
        for field in ("id", "patient_id", "prompt", "answer_field"):
            if not isinstance(task.get(field), str) or not task[field].strip():
                raise ValueError(f"Every task must have a non-empty {field}")
        task_id = task["id"]
        if task_id in task_ids:
            raise ValueError(f"Duplicate task ID: {task_id}")
        task_ids.add(task_id)
        if task_id not in answer_key or not isinstance(answer_key[task_id], dict):
            raise ValueError(f"Missing answer key for task: {task_id}")
        entry = answer_key[task_id]
        if not isinstance(entry.get("expected"), list):
            raise ValueError(f"Answer key for {task_id} must have an expected array")
        evidence_field = task.get("evidence_field")
        if evidence_field is not None:
            if not isinstance(evidence_field, str) or not evidence_field:
                raise ValueError(f"Invalid evidence_field for task: {task_id}")
            if not isinstance(entry.get("evidence"), list):
                raise ValueError(f"Answer key for {task_id} must have an evidence array")
        validated_tasks.append(task)

    return validated_tasks, answer_key


def evaluate(
    tasks: Any,
    answer_key: Any,
    responses: Any,
    agent_name: str,
    elapsed_seconds: dict[str, float] | None = None,
    errors: dict[str, str] | None = None,
) -> dict[str, Any]:
    validated_tasks, key = _validate_tasks(tasks, answer_key)
    if not isinstance(responses, dict):
        raise ValueError("Responses must be a JSON object keyed by task ID")
    unknown_responses = set(responses) - {task["id"] for task in validated_tasks}
    if unknown_responses:
        raise ValueError(f"Responses contain unknown task IDs: {sorted(unknown_responses)}")

    task_results = []
    fact_metrics = []
    evidence_metrics = []
    category_metrics: dict[str, list[dict[str, float]]] = {}
    for task in validated_tasks:
        task_id = task["id"]
        response = responses.get(task_id, {})
        if not isinstance(response, dict):
            response = {}
        actual_facts = response.get(task["answer_field"], [])
        if not isinstance(actual_facts, list):
            actual_facts = []
        fact_score = _set_metrics(key[task_id]["expected"], actual_facts)
        category = task.get("category", "general")
        result: dict[str, Any] = {
            "task_id": task_id,
            "patient_id": task["patient_id"],
            "category": category,
            "facts": fact_score,
            "prediction": response,
        }
        fact_metrics.append(fact_score)
        category_metrics.setdefault(category, []).append(fact_score)

        evidence_field = task.get("evidence_field")
        if evidence_field is not None:
            actual_evidence = response.get(evidence_field, [])
            if not isinstance(actual_evidence, list):
                actual_evidence = []
            evidence_score = _set_metrics(key[task_id]["evidence"], actual_evidence)
            result["evidence"] = evidence_score
            evidence_metrics.append(evidence_score)

        if elapsed_seconds and task_id in elapsed_seconds:
            result["elapsed_seconds"] = round(elapsed_seconds[task_id], 4)
        if errors and task_id in errors:
            result["error"] = errors[task_id]
        task_results.append(result)

    def average(metric: str, values: list[dict[str, float]]) -> float | None:
        if not values:
            return None
        return round(sum(item[metric] for item in values) / len(values), 6)

    fact_summary = {
        metric: average(metric, fact_metrics)
        for metric in ("precision", "recall", "f1")
    }
    categories = {
        name: {
            metric: average(metric, scores)
            for metric in ("precision", "recall", "f1")
        }
        for name, scores in sorted(category_metrics.items())
    }
    return {
        "agent": agent_name,
        "suite_hash": hashlib.sha256(
            _canonical(validated_tasks).encode("utf-8")
        ).hexdigest(),
        "scoring": "macro-average set precision, recall, and F1 per task and category",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "task_count": len(validated_tasks),
        "completed_count": sum(
            1 for task in validated_tasks
            if task["id"] in responses and not (errors and task["id"] in errors)
        ),
        "facts": fact_summary,
        "categories": categories,
        "evidence": {
            metric: average(metric, evidence_metrics)
            for metric in ("precision", "recall", "f1")
        },
        "mean_elapsed_seconds": (
            round(sum(elapsed_seconds.values()) / len(elapsed_seconds), 4)
            if elapsed_seconds
            else None
        ),
        "tasks": task_results,
    }


def generate_tasks(
    ground_truth_dir: Path,
    limit: int | None = None,
    scenario_ground_truth_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if not ground_truth_dir.is_dir():
        raise ValueError(f"Ground-truth directory does not exist: {ground_truth_dir}")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be at least 1")

    patients: list[tuple[str, dict[str, Any]]] = []
    for path in sorted(ground_truth_dir.glob("*.json")):
        patient = _read_json(path)
        patient_id = patient.get("patient", {}).get("id")
        if not isinstance(patient_id, str) or not patient_id:
            raise ValueError(f"Ground-truth file has no patient ID: {path}")
        facts = patient.get("facts")
        if not isinstance(facts, list):
            raise ValueError(f"Ground-truth file has no facts array: {path}")
        for fact in facts:
            if not isinstance(fact, dict):
                raise ValueError(f"Invalid fact in ground-truth file: {path}")
            resource_type = fact.get("resourceType")
            resource_id = fact.get("id")
            if not isinstance(resource_type, str) or not isinstance(resource_id, str):
                raise ValueError(f"Fact has no resource type or ID in: {path}")
        patients.append((patient_id, patient))

    if not patients:
        raise ValueError(f"No resource facts found in {ground_truth_dir}")

    tasks = []
    answer_key = {}
    for patient_id, patient_data in patients:
        facts = patient_data["facts"]
        resource_facts: dict[str, list[dict[str, Any]]] = {}
        for fact in facts:
            resource_facts.setdefault(fact["resourceType"], []).append(fact)

        for resource_type, records in sorted(resource_facts.items()):
            ids = sorted({fact["id"] for fact in records})
            citation_ids = [f"{resource_type}/{resource_id}" for resource_id in ids]
            _append_task(
                tasks,
                answer_key,
                patient_id,
                resource_type,
                "ids",
                "resource_retrieval",
                (
                    f"Using the available FHIR tools, find every {resource_type} "
                    f"resource for patient {patient_id}. Return only a JSON object "
                    "with `facts`, a sorted array of resource IDs, and `evidence`, "
                    "a sorted array of citations in `ResourceType/id` format. "
                    "Do not include IDs that you did not retrieve."
                ),
                ids,
                citation_ids,
            )

            detail_fields = (
                "status",
                "clinicalStatus",
                "verificationStatus",
                "intent",
                "class",
                "category",
                "codes",
                "date",
                "value",
                "component",
                "referenceRange",
                "medicationReference",
                "dosageInstruction",
                "reasonCode",
                "references",
            )
            detailed_facts = [
                {
                    field: fact[field]
                    for field in ("id", *detail_fields)
                    if field in fact
                }
                for fact in records
                if any(field in fact for field in detail_fields)
            ]
            if detailed_facts:
                fields = sorted({
                    field
                    for fact in detailed_facts
                    for field in fact
                    if field != "id"
                })
                _append_task(
                    tasks,
                    answer_key,
                    patient_id,
                    resource_type,
                    "details",
                    "clinical_fact_retrieval",
                    (
                        f"Retrieve {resource_type} records for patient {patient_id}. "
                        "For each resource containing at least one recorded field "
                        "from the list below, return an object containing `id` and "
                        f"the available fields from this exact list: {', '.join(fields)}. "
                        "Preserve codes, coding systems, dates, status values, and "
                        "measurement units exactly as recorded; do not infer missing "
                        "values. Return a JSON object with the `facts` array and an "
                        "`evidence` array of `ResourceType/id` citations."
                    ),
                    detailed_facts,
                    citation_ids,
                )

        observations = resource_facts.get("Observation", [])
        groups: dict[str, list[dict[str, Any]]] = {}
        for fact in observations:
            date = fact.get("date")
            value = fact.get("value")
            quantity = value if isinstance(value, dict) else {}
            numeric_value = quantity.get("value")
            codes = fact.get("codes")
            unit = quantity.get("unit")
            if (
                not isinstance(date, str)
                or not date
                or not isinstance(codes, list)
                or not codes
                or not isinstance(unit, str)
                or not unit
                or isinstance(numeric_value, bool)
                or not isinstance(numeric_value, (int, float))
                or not math.isfinite(numeric_value)
            ):
                continue
            group_key = _canonical({"codes": sorted(codes, key=_canonical), "unit": unit})
            groups.setdefault(group_key, []).append(fact)

        for group_key, group in sorted(groups.items()):
            if len(group) < 2:
                continue
            latest_date = max(fact["date"] for fact in group)
            latest = min(
                (fact for fact in group if fact["date"] == latest_date),
                key=lambda fact: fact["id"],
            )
            latest_value = latest["value"]
            trend = {
                "codes": latest["codes"],
                "unit": latest_value["unit"],
                "id": latest["id"],
                "date": latest["date"],
                "value": latest_value["value"],
            }
            _append_task(
                tasks,
                answer_key,
                patient_id,
                "Observation",
                "latest-by-code-" + hashlib.sha256(group_key.encode("utf-8")).hexdigest()[:10],
                "latest_observation_by_code_and_unit",
                (
                    f"For patient {patient_id}, find Observation resources with numeric "
                    "valueQuantity, a date, and a code. Group records only when both "
                    "the full code/coding-system list and quantity unit are identical. "
                    "For each group with at least two records, return only the record "
                    "with the latest date; if dates tie, choose the lexicographically "
                    "smallest resource ID. Each `facts` item must contain exactly "
                    "`codes`, `unit`, `id`, `date`, and numeric `value`. Include an "
                    "`evidence` array citing the selected resources as "
                    "`Observation/id`. Do not calculate clinical significance."
                ),
                [trend],
                [f"Observation/{latest['id']}"],
            )

        history_resource_types = {
            "AllergyIntolerance",
            "CarePlan",
            "Condition",
            "DiagnosticReport",
            "Encounter",
            "Goal",
            "MedicationAdministration",
            "MedicationRequest",
            "Observation",
            "Procedure",
        }
        history_fields = (
            "id",
            "resourceType",
            "status",
            "clinicalStatus",
            "verificationStatus",
            "intent",
            "class",
            "category",
            "codes",
            "date",
            "value",
            "references",
        )
        history = [
            {
                field: fact[field]
                for field in history_fields
                if field in fact
            }
            for fact in facts
            if fact["resourceType"] in history_resource_types
        ]
        if history:
            history.sort(
                key=lambda fact: (
                    str(fact.get("date", "")),
                    fact["resourceType"],
                    str(fact["id"]),
                )
            )
            history_evidence = [
                f"{fact['resourceType']}/{fact['id']}"
                for fact in history
            ]
            _append_task(
                tasks,
                answer_key,
                patient_id,
                "Patient",
                "longitudinal-history",
                "patient_history_understanding",
                (
                    f"Reconstruct the recorded timeline for patient {patient_id} "
                    "across conditions, encounters, observations, procedures, "
                    "medication records, allergies, goals, and care plans. Return "
                    "one object per source resource in `facts`, using only the "
                    "available fields id, resourceType, status, clinicalStatus, "
                    "verificationStatus, intent, class, category, codes, date, "
                    "value, and references. "
                    "Preserve recorded values; do not infer diagnoses, relevance, "
                    "causality, or medication use. Cite every included resource."
                ),
                history,
                history_evidence,
            )

        for trend in patient_data.get("derived", {}).get("observationTrends", []):
            trend_key = _canonical({"codes": trend["codes"], "unit": trend["unit"]})
            trend_id = hashlib.sha256(trend_key.encode("utf-8")).hexdigest()[:10]
            expected_trend = [{
                key: trend[key]
                for key in (
                    "codes",
                    "unit",
                    "measurementCount",
                    "first",
                    "last",
                    "delta",
                    "direction",
                )
            }]
            _append_task(
                tasks,
                answer_key,
                patient_id,
                "Observation",
                f"trend-{trend_id}",
                "temporal_observation_trend",
                (
                    f"For patient {patient_id}, group numeric Observation values "
                    "only when their full code list and unit match. Compare the "
                    "earliest and latest recorded values and report measurement "
                    "count, dates, values, numeric delta, and whether the value "
                    "increased, decreased, or was unchanged. Do not assign clinical "
                    "significance. Cite all measurements used."
                ),
                expected_trend,
                trend["evidence"],
            )

        medication_requests = resource_facts.get("MedicationRequest", [])
        administrations = resource_facts.get("MedicationAdministration", [])
        allergies = resource_facts.get("AllergyIntolerance", [])
        medication_groups: dict[str, dict[str, Any]] = {}
        for fact in medication_requests + administrations:
            codes = fact.get("codes", [])
            medication_reference = fact.get("medicationReference")
            group_key = _canonical(codes) if codes else _canonical(medication_reference)
            if group_key == "null":
                group_key = f"{fact['resourceType']}/{fact['id']}"
            group = medication_groups.setdefault(group_key, {
                "kind": "medication",
                "codes": codes,
                "prescriptions": [],
                "administration_records": [],
                "current_use": "unknown_from_available_records",
            })
            record = {
                key: fact[key]
                for key in ("id", "status", "intent", "date")
                if key in fact
            }
            if fact["resourceType"] == "MedicationRequest":
                group["prescriptions"].append(record)
            else:
                group["administration_records"].append(record)
        medication_review = list(medication_groups.values())
        medication_review.sort(key=lambda item: _canonical(item["codes"]))
        for fact in allergies:
            medication_review.append({
                "kind": "allergy",
                "id": fact["id"],
                "codes": fact.get("codes", []),
                "clinicalStatus": fact.get("clinicalStatus"),
                "verificationStatus": fact.get("verificationStatus"),
            })
        if medication_review:
            medication_evidence = sorted({
                f"{resource_type}/{fact['id']}"
                for resource_type in (
                    "MedicationRequest",
                    "MedicationAdministration",
                    "AllergyIntolerance",
                )
                for fact in resource_facts.get(resource_type, [])
            })
            _append_task(
                tasks,
                answer_key,
                patient_id,
                "MedicationRequest",
                "reconciliation",
                "medication_safety_reconciliation",
                (
                    f"Review medication and allergy records for patient {patient_id}. "
                    "Group medication records by matching codes, preserve request "
                    "and administration statuses separately, and include recorded "
                    "allergies. A MedicationRequest is a prescription record, not "
                    "proof that the patient took the medication; state current use "
                    "as unknown unless the available records establish otherwise. "
                    "Return the structured records in `facts` and cite their source IDs."
                ),
                medication_review,
                medication_evidence,
            )

        encounters = resource_facts.get("Encounter", [])
        encounter_ids = {fact["id"] for fact in encounters}
        linked_by_encounter: dict[str, list[dict[str, Any]]] = {}
        for fact in facts:
            for relation in fact.get("references", []):
                if (
                    relation.get("field") in {"encounter", "context"}
                    and relation.get("targetResourceType") == "Encounter"
                    and relation.get("targetId") in encounter_ids
                ):
                    linked_by_encounter.setdefault(relation["targetId"], []).append({
                        key: fact[key]
                        for key in ("resourceType", "id", "date", "codes", "status")
                        if key in fact
                    })
        linked_encounters = [
            {
                "encounter_id": encounter_id,
                "resources": sorted(
                    linked_resources,
                    key=lambda item: (item["resourceType"], item["id"]),
                ),
            }
            for encounter_id, linked_resources in sorted(linked_by_encounter.items())
        ]
        if linked_encounters:
            linked_evidence = sorted({
                citation
                for encounter in linked_encounters
                for citation in [
                    f"Encounter/{encounter['encounter_id']}",
                    *(
                        f"{resource['resourceType']}/{resource['id']}"
                        for resource in encounter["resources"]
                    ),
                ]
            })
            _append_task(
                tasks,
                answer_key,
                patient_id,
                "Encounter",
                "cross-resource-links",
                "cross_resource_encounter_reasoning",
                (
                    f"For patient {patient_id}, find resources linked to an "
                    "Encounter by an explicit FHIR encounter reference. Return "
                    "each encounter ID and its directly linked resource type, ID, "
                    "date, codes, and status when present. Do not infer a link "
                    "merely because dates are close or the patient is the same."
                ),
                linked_encounters,
                linked_evidence,
            )

    cohort_labels: dict[str, list[str]] = {
        "known_true": [],
        "known_false": [],
        "unknown": [],
    }
    for patient_id, patient_data in patients:
        condition_assertions = [
            assertion
            for assertion in patient_data.get("knowledge", [])
            if assertion.get("predicate") == "condition.currently_active"
        ]
        if condition_assertions:
            assertion_states = [item.get("state") for item in condition_assertions]
            if "known_true" in assertion_states:
                state = "known_true"
            elif assertion_states and all(
                item == "known_false" for item in assertion_states
            ):
                state = "known_false"
            else:
                state = "unknown"
        else:
            state = _condition_state(patient_data["facts"])
        cohort_labels[state].append(patient_id)

    cohort_patient_ids = []
    while len(cohort_patient_ids) < min(6, len(patients)):
        added = False
        for state in ("known_true", "known_false", "unknown"):
            remaining = [
                patient_id
                for patient_id in cohort_labels[state]
                if patient_id not in cohort_patient_ids
            ]
            if remaining and len(cohort_patient_ids) < min(6, len(patients)):
                cohort_patient_ids.append(remaining[0])
                added = True
        if not added:
            break
    if cohort_patient_ids:
        expected_cohort = [
            {
                "patient_id": patient_id,
                "state": next(
                    state
                    for state, ids in cohort_labels.items()
                    if patient_id in ids
                ),
            }
            for patient_id in sorted(cohort_patient_ids)
        ]
        cohort_evidence = sorted({
            f"Condition/{fact['id']}"
            for patient_id in cohort_patient_ids
            for fact in next(
                data["facts"] for candidate_id, data in patients
                if candidate_id == patient_id
            )
            if fact["resourceType"] == "Condition"
        })
        cohort_hash = hashlib.sha256(
            _canonical(sorted(cohort_patient_ids)).encode("utf-8")
        ).hexdigest()[:10]
        _append_task(
            tasks,
            answer_key,
            cohort_patient_ids[0],
            "Patient",
            f"active-condition-cohort-{cohort_hash}",
            "cohort_identification_with_unknowns",
            (
                "For this cohort, inspect Conditions for each candidate patient: "
                f"{', '.join(sorted(cohort_patient_ids))}. Classify the claim "
                "'has at least one currently active recorded condition' as "
                "`known_true` when any Condition has an explicit active clinical "
                "status; classify it as `known_false` only when at least one "
                "Condition is present and every Condition has an explicit "
                "inactive, remission, or resolved status; otherwise use `unknown` "
                "(including no Condition record or missing/ambiguous status). "
                "Return one `{patient_id, state}` object per candidate in `facts` "
                "and cite the Condition resources used. Absence of a record is not "
                "proof that the patient has no condition."
            ),
            expected_cohort,
            cohort_evidence,
        )

    if scenario_ground_truth_path is not None:
        scenario_manifest = _read_json(scenario_ground_truth_path)
        if not isinstance(scenario_manifest, dict) or not isinstance(
            scenario_manifest.get("cases"), list
        ):
            raise ValueError(
                f"Scenario ground truth must contain a cases array: "
                f"{scenario_ground_truth_path}"
            )
        for case in scenario_manifest["cases"]:
            if not isinstance(case, dict):
                raise ValueError("Every scenario ground-truth case must be an object")
            scenario_id = case.get("id")
            patient_id = case.get("patient_id")
            category = case.get("category")
            prompt = case.get("prompt")
            expected = case.get("expected")
            evidence = case.get("evidence")
            if not all(
                isinstance(value, str) and value.strip()
                for value in (scenario_id, patient_id, category, prompt)
            ):
                raise ValueError("Scenario cases require id, patient_id, category, and prompt")
            if not isinstance(expected, list) or not all(
                isinstance(value, str) for value in expected
            ):
                raise ValueError(f"Scenario {scenario_id} has invalid expected facts")
            if not isinstance(evidence, list) or not all(
                isinstance(value, str) for value in evidence
            ):
                raise ValueError(f"Scenario {scenario_id} has invalid evidence citations")
            task_id = f"{patient_id}-scenario-{scenario_id}"
            if task_id in answer_key:
                raise ValueError(f"Duplicate scenario task ID: {task_id}")
            tasks.append({
                "id": task_id,
                "patient_id": patient_id,
                "category": category,
                "answer_field": "facts",
                "evidence_field": "evidence",
                "prompt": prompt,
            })
            answer_key[task_id] = {
                "expected": sorted(set(expected)),
                "evidence": sorted(set(evidence)),
            }

    tasks.sort(key=lambda task: (task["patient_id"], task["category"], task["id"]))
    if limit is not None:
        tasks_by_patient_category: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for task in tasks:
            tasks_by_patient_category.setdefault(task["patient_id"], {}).setdefault(
                task["category"], []
            ).append(task)
        selected_tasks = []
        patient_ids = sorted(tasks_by_patient_category)
        categories = sorted({
            task["category"]
            for task in tasks
        })
        while len(selected_tasks) < limit:
            added_task = False
            for patient_id in patient_ids:
                patient_categories = tasks_by_patient_category[patient_id]
                for category in categories:
                    candidates = patient_categories.get(category, [])
                    if candidates:
                        selected_tasks.append(candidates.pop(0))
                        added_task = True
                        if len(selected_tasks) == limit:
                            break
                if len(selected_tasks) == limit:
                    break
            if not added_task:
                break
        tasks = selected_tasks
        answer_key = {task["id"]: answer_key[task["id"]] for task in tasks}
    if not tasks:
        raise ValueError(f"No benchmark tasks could be generated from {ground_truth_dir}")
    return tasks, answer_key


def _run_agent(
    tasks: list[dict[str, Any]],
    command_template: list[str],
    timeout_seconds: float,
    responses_output: Path | None = None,
) -> tuple[dict[str, Any], dict[str, float], dict[str, str]]:
    allowed_placeholders = {"{task_id}", "{patient_id}", "{prompt}"}
    if not command_template or any(not isinstance(part, str) for part in command_template):
        raise ValueError("Agent command must be a non-empty JSON array of strings")
    if not any(any(token in part for token in allowed_placeholders) for part in command_template):
        raise ValueError("Agent command must use at least one supported placeholder")

    responses: dict[str, Any] = {}
    elapsed: dict[str, float] = {}
    errors: dict[str, str] = {}
    for task_index, task in enumerate(tasks, start=1):
        task_id = task["id"]
        print(
            f"[{task_index}/{len(tasks)}] Starting {task_id}",
            flush=True,
        )
        prompt = (
            task["prompt"]
            + f"\n\nOutput only a JSON object. Put the expected values in "
            f"`{task['answer_field']}` as an array."
        )
        if task.get("evidence_field"):
            prompt += (
                f" Put source citations in `{task['evidence_field']}` as an array "
                "of `ResourceType/id` strings."
            )
        values = {
            "{task_id}": task_id,
            "{patient_id}": task["patient_id"],
            "{prompt}": prompt,
        }
        command = []
        for part in command_template:
            for placeholder, value in values.items():
                part = part.replace(placeholder, value)
            command.append(part)
        started = time.monotonic()
        status = "failed"
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
            )
            elapsed[task_id] = time.monotonic() - started
            if completed.returncode != 0:
                detail = completed.stderr.strip() or completed.stdout.strip()
                errors[task_id] = (
                    f"Agent exited with code {completed.returncode}: {detail[:500]}"
                )
                continue
            try:
                response = json.loads(completed.stdout)
            except json.JSONDecodeError:
                errors[task_id] = (
                    "Agent output is not valid JSON: "
                    f"{completed.stdout.strip()[:500]}"
                )
                continue
            if not isinstance(response, dict):
                errors[task_id] = "Agent output must be a JSON object"
                continue
            responses[task_id] = response
            status = "completed"
        except subprocess.TimeoutExpired:
            elapsed[task_id] = time.monotonic() - started
            errors[task_id] = f"Agent exceeded the {timeout_seconds:g}s task timeout"
            status = "timed out"
        finally:
            elapsed.setdefault(task_id, time.monotonic() - started)
            if responses_output:
                _write_json(responses_output, responses)
            print(
                f"[{task_index}/{len(tasks)}] {status} {task_id} "
                f"in {elapsed[task_id]:.1f}s",
                flush=True,
            )
    return responses, elapsed, errors


def compare_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    if len(reports) < 2:
        raise ValueError("Provide at least two reports to compare")
    suite_hashes = {report.get("suite_hash") for report in reports}
    if len(suite_hashes) != 1 or None in suite_hashes:
        raise ValueError("Reports must have the same task-suite hash")
    names = [report.get("agent") for report in reports]
    if any(not isinstance(name, str) or not name for name in names):
        raise ValueError("Every report must have an agent name")
    if len(set(names)) != len(names):
        raise ValueError("Agent names in comparison must be unique")
    task_counts = {report.get("task_count") for report in reports}
    if len(task_counts) != 1:
        raise ValueError("Reports must contain the same number of tasks")

    return {
        "suite_hash": reports[0]["suite_hash"],
        "task_count": reports[0]["task_count"],
        "agents": [
            {
                "agent": report["agent"],
                "completed_count": report["completed_count"],
                "facts": report["facts"],
                "categories": report["categories"],
                "evidence": report["evidence"],
                "mean_elapsed_seconds": report["mean_elapsed_seconds"],
            }
            for report in reports
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate_parser = subparsers.add_parser(
        "generate", help="Create public tasks and a separate private answer key."
    )
    generate_parser.add_argument("--ground-truth-dir", required=True, type=Path)
    generate_parser.add_argument("--tasks-output", required=True, type=Path)
    generate_parser.add_argument("--key-output", required=True, type=Path)
    generate_parser.add_argument("--scenario-ground-truth", type=Path)
    generate_parser.add_argument("--limit", type=int)

    evaluate_parser = subparsers.add_parser(
        "evaluate", help="Score saved agent responses against a private answer key."
    )
    evaluate_parser.add_argument("--tasks", required=True, type=Path)
    evaluate_parser.add_argument("--answer-key", required=True, type=Path)
    evaluate_parser.add_argument("--responses", required=True, type=Path)
    evaluate_parser.add_argument("--agent-name", required=True)
    evaluate_parser.add_argument("--output", required=True, type=Path)

    run_parser = subparsers.add_parser(
        "run", help="Run an agent command on every task and write a scored report."
    )
    run_parser.add_argument("--tasks", required=True, type=Path)
    run_parser.add_argument("--answer-key", required=True, type=Path)
    run_parser.add_argument("--command-json", required=True)
    run_parser.add_argument("--agent-name", required=True)
    run_parser.add_argument("--timeout", type=float, default=180)
    run_parser.add_argument("--output", required=True, type=Path)
    run_parser.add_argument("--responses-output", type=Path)

    compare_parser = subparsers.add_parser(
        "compare", help="Compare reports produced on the same task suite."
    )
    compare_parser.add_argument("--reports", required=True, nargs="+", type=Path)
    compare_parser.add_argument("--output", required=True, type=Path)

    args = parser.parse_args()
    if args.command == "generate":
        if args.tasks_output.resolve() == args.key_output.resolve():
            parser.error("Public tasks and the private answer key need separate files")
        try:
            tasks, answer_key = generate_tasks(
                args.ground_truth_dir,
                args.limit,
                args.scenario_ground_truth,
            )
        except (OSError, ValueError, json.JSONDecodeError) as exception:
            parser.error(str(exception))
        _write_json(args.tasks_output, tasks)
        _write_json(args.key_output, answer_key)
        print(f"Generated {len(tasks)} tasks in {args.tasks_output}")
        print(f"Keep the evaluator-only answer key private: {args.key_output}")
        return

    if args.command == "compare":
        try:
            reports = [_read_json(path) for path in args.reports]
            comparison = compare_reports(reports)
        except (OSError, ValueError, json.JSONDecodeError) as exception:
            parser.error(str(exception))
        _write_json(args.output, comparison)
        print(json.dumps(comparison, ensure_ascii=False, indent=2))
        return

    try:
        tasks = _read_json(args.tasks)
        answer_key = _read_json(args.answer_key)
        validated_tasks, _ = _validate_tasks(tasks, answer_key)
        if args.command == "evaluate":
            responses = _read_json(args.responses)
            report = evaluate(
                validated_tasks, answer_key, responses, args.agent_name
            )
        else:
            if not math.isfinite(args.timeout) or args.timeout <= 0:
                raise ValueError("--timeout must be a positive finite number")
            command_template = json.loads(args.command_json)
            responses, elapsed, errors = _run_agent(
                validated_tasks,
                command_template,
                args.timeout,
                args.responses_output,
            )
            report = evaluate(
                validated_tasks,
                answer_key,
                responses,
                args.agent_name,
                elapsed,
                errors,
            )
    except (OSError, ValueError, json.JSONDecodeError) as exception:
        parser.error(str(exception))

    _write_json(args.output, report)
    print(json.dumps({
        "agent": report["agent"],
        "task_count": report["task_count"],
        "completed_count": report["completed_count"],
        "facts": report["facts"],
        "categories": report["categories"],
        "evidence": report["evidence"],
        "mean_elapsed_seconds": report["mean_elapsed_seconds"],
        "report": str(args.output),
    }, ensure_ascii=False, indent=2))
    if report["completed_count"] < report["task_count"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
