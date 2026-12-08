# Narzędzia agenta

## Wyszukiwanie FHIR

| Tool | Co wyszukuje i dostępne filtry |
| --- | --- |
| `search_patients` | Pacjentów po `patient_id`, `name`, `gender` lub `birthdate`. |
| `search_encounters` | Wizyty po dacie, `status`, `class_code` i `type_code`. |
| `search_conditions` | Schorzenia po dacie początku, `code`, `clinical_status` i `verification_status`. |
| `search_observations` | Wyniki i pomiary po dacie, `code`, `category` i `status`. |
| `search_medicationrequests` | Zlecenia leków po dacie wystawienia, `medication_code`, `category`, `status` i `intent`. |
| `search_medicationadministrations` | Udokumentowane podania leków po dacie efektywnej, kodzie leku i statusie. |
| `search_procedures` | Procedury po dacie, `code`, `category` i `status`. |
| `search_diagnosticreports` | Raporty po dacie, `code`, `category` i `status`. |
| `search_documentreferences` | Dokumenty po dacie, `category`, `status` i `type_code`. |
| `search_allergyintolerances` | Alergie po dacie, `code`, `clinical_status` i `verification_status`. |
| `search_careplans` | Plany opieki po dacie, `category` i `status`. |
| `search_goals` | Cele pacjenta po dacie docelowej, `category` i statusie cyklu życia. |

W narzędziach historii `patient_id` jest wymagane. `date_from` i `date_to`
określają włączne granice przedziału w formacie `YYYY-MM-DD`; data oznacza
odpowiednie pole zasobu, np. datę efektywną obserwacji, datę wystawienia
zlecenia albo datę docelową celu. `count` ogranicza wynik do 1–100 rekordów (domyślnie 20), a
`sort="date_asc"` lub `sort="date_desc"` porządkuje go chronologicznie.

Kody można podawać jako `system|code`, np. `http://loinc.org|718-7`.
Nieobsługiwany dla danego toola filtr zwraca błąd. Wyszukiwanie jest ograniczone
do pacjentów z backendowej allowlisty.

Przykład zawężenia badań laboratoryjnych:

```json
{
  "patient_id": "p-123",
  "date_from": "2024-01-01",
  "date_to": "2024-03-31",
  "category": "laboratory",
  "code": "http://loinc.org|718-7",
  "sort": "date_desc",
  "count": 20
}
```

## Analiza i zapis

- `run_python_analysis` przyjmuje `code` i `data`, a następnie wykonuje kod
  Python na przekazanych danych FHIR w efemerycznym, pozbawionym sieci
  kontenerze Docker. Tool nie udostępnia plików hosta ani ground truth.
- `create_observation`, `create_medicationrequest` i `create_servicerequest`
  przyjmują `patient_id` i `resource` (payload FHIR JSON). Zapis jest domyślnie
  wyłączony; wymaga `--allow-write` po stronie agenta oraz
  `FHIR_WRITES_ENABLED=true` po stronie backendu.
