from hospital_agent.ground_truth import extract_ground_truth


def test_extract_ground_truth_links_patient_facts_and_counts() -> None:
    patient_url = "urn:uuid:patient-1"
    bundle = {
        "resourceType": "Bundle",
        "entry": [
            {
                "fullUrl": patient_url,
                "resource": {
                    "resourceType": "Patient",
                    "id": "p-1",
                    "gender": "female",
                    "birthDate": "1990-01-02",
                },
            },
            {
                "resource": {
                    "resourceType": "Condition",
                    "id": "c-1",
                    "subject": {"reference": patient_url},
                    "clinicalStatus": {"coding": [{"code": "active"}]},
                    "code": {"coding": [{"system": "snomed", "code": "123", "display": "Example"}]},
                    "onsetDateTime": "2024-02-01",
                },
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "o-1",
                    "subject": {"reference": "Patient/p-1"},
                    "status": "final",
                    "code": {"text": "Test"},
                    "valueQuantity": {"value": 4.2, "unit": "mg/L"},
                },
            },
            {
                "resource": {
                    "resourceType": "Organization",
                    "id": "org-1",
                },
            },
        ],
    }

    result = extract_ground_truth([("source.json", bundle)])

    patient = result["p-1"]
    assert patient["patient"]["birthDate"] == "1990-01-02"
    assert patient["resourceCounts"] == {"Condition": 1, "Observation": 1}
    assert patient["facts"][0]["codes"][0]["code"] == "123"
    assert patient["facts"][1]["value"]["value"] == 4.2
    assert patient["sourceBundles"] == ["source.json"]
    assert patient["schemaVersion"] == "2.0"
    assert patient["knowledge"][0]["predicate"] == "condition.currently_active"
    assert patient["knowledge"][0]["state"] == "known_true"
    assert patient["derived"]["observationTrends"] == []


def test_extract_ground_truth_builds_timeline_relations_trends_and_unknowns() -> None:
    bundle = {
        "resourceType": "Bundle",
        "entry": [
            {
                "resource": {
                    "resourceType": "Patient",
                    "id": "p-1",
                },
            },
            {
                "resource": {
                    "resourceType": "Encounter",
                    "id": "e-1",
                    "subject": {"reference": "Patient/p-1"},
                    "status": "finished",
                    "period": {"start": "2024-01-01"},
                },
            },
            {
                "resource": {
                    "resourceType": "Condition",
                    "id": "c-active",
                    "subject": {"reference": "Patient/p-1"},
                    "clinicalStatus": {"coding": [{"code": "active"}]},
                },
            },
            {
                "resource": {
                    "resourceType": "Condition",
                    "id": "c-resolved",
                    "subject": {"reference": "Patient/p-1"},
                    "clinicalStatus": {"coding": [{"code": "resolved"}]},
                },
            },
            {
                "resource": {
                    "resourceType": "Condition",
                    "id": "c-unknown",
                    "subject": {"reference": "Patient/p-1"},
                },
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "o-1",
                    "subject": {"reference": "Patient/p-1"},
                    "encounter": {"reference": "Encounter/e-1"},
                    "effectiveDateTime": "2024-01-02",
                    "code": {"coding": [{"system": "loinc", "code": "718-7"}]},
                    "valueQuantity": {"value": 10, "unit": "mg/L"},
                },
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "o-2",
                    "subject": {"reference": "Patient/p-1"},
                    "encounter": {"reference": "Encounter/e-1"},
                    "effectiveDateTime": "2024-02-02",
                    "code": {"coding": [{"system": "loinc", "code": "718-7"}]},
                    "valueQuantity": {"value": 12, "unit": "mg/L"},
                },
            },
            {
                "resource": {
                    "resourceType": "MedicationRequest",
                    "id": "m-1",
                    "subject": {"reference": "Patient/p-1"},
                    "status": "active",
                    "intent": "order",
                    "medicationCodeableConcept": {
                        "coding": [{"system": "rxnorm", "code": "123"}],
                    },
                },
            },
            {
                "resource": {
                    "resourceType": "MedicationAdministration",
                    "id": "ma-1",
                    "subject": {"reference": "Patient/p-1"},
                    "context": {"reference": "Encounter/e-1"},
                    "status": "completed",
                    "medicationCodeableConcept": {
                        "coding": [{"system": "rxnorm", "code": "123"}],
                    },
                    "effectiveDateTime": "2024-02-04",
                },
            },
            {
                "resource": {
                    "resourceType": "AllergyIntolerance",
                    "id": "a-1",
                    "patient": {"reference": "Patient/p-1"},
                    "verificationStatus": {"coding": [{"code": "refuted"}]},
                },
            },
            {
                "resource": {
                    "resourceType": "Procedure",
                    "id": "pr-1",
                    "subject": {"reference": "Patient/p-1"},
                    "encounter": {"reference": "Encounter/e-1"},
                    "performedDateTime": "2024-02-03",
                    "code": {"text": "Procedure"},
                },
            },
        ],
    }

    patient = extract_ground_truth([("source.json", bundle)])["p-1"]
    assertions = {
        (item["subject"], item["predicate"]): item
        for item in patient["knowledge"]
    }

    assert assertions[("Condition/c-active", "condition.currently_active")]["state"] == "known_true"
    assert assertions[("Condition/c-resolved", "condition.currently_active")]["state"] == "known_false"
    assert assertions[("Condition/c-unknown", "condition.currently_active")]["state"] == "unknown"
    assert assertions[("MedicationRequest/m-1", "medication.currently_taken")]["state"] == "unknown"
    assert assertions[("AllergyIntolerance/a-1", "allergy.confirmed")]["state"] == "known_false"
    assert patient["derived"]["observationTrends"][0]["delta"] == 2
    assert patient["derived"]["observationTrends"][0]["direction"] == "increased"
    assert patient["timeline"][0]["id"] == "e-1"
    assert {
        "source": "Procedure/pr-1",
        "field": "encounter",
        "target": "Encounter/e-1",
    } in patient["relations"]
    assert {
        "source": "MedicationAdministration/ma-1",
        "field": "context",
        "target": "Encounter/e-1",
    } in patient["relations"]
    assert patient["resourceCoverage"]["Goal"] == "unknown"
