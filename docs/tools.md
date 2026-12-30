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

- Narzędzia wyszukiwania FHIR zwracają tylko `data_ref` i liczbę rekordów, a nie
  same zasoby. Wynik pozostaje w pamięci procesu agenta.
- `run_python_analysis` przyjmuje `code` i `data_ref` otrzymany z wyszukiwania.
  Agent przekazuje powiązane dane bezpośrednio do efemerycznego, pozbawionego
  sieci kontenera Docker przez standardowe wejście — dane nie trafiają do
  kontekstu modelu ani nie są przepisywane przez model. Referencje wygasają po
  15 minutach; kontener nie ma dostępu do plików hosta ani ground truth.
  Wydrukuj tylko krótkie fakty potrzebne do odpowiedzi, nie całe rekordy FHIR.
- `create_observation`, `create_medicationrequest` i `create_servicerequest`
  przyjmują `patient_id` i `resource` (payload FHIR JSON). Zapis jest domyślnie
  wyłączony; wymaga `--allow-write` po stronie agenta oraz
  `FHIR_WRITES_ENABLED=true` po stronie backendu.

## Wstrzyknięte scenariusze benchmarkowe

Runner eksperymentu automatycznie tworzy osobny, deterministyczny zestaw
scenariuszy i importuje dodatkowe zasoby FHIR razem z kohortą Synthea. Każdy
pacjent otrzymuje najwyżej jeden scenariusz, aby przypadki nie mieszały sobie
wzajemnie dowodów. Dostępne typy:

- potencjalne działanie niepożądane zlecenia leku — oceniana jest chronologia,
  nie udowodniona przyczynowość;
- jawnie oznaczona w scenariuszu potencjalna interakcja dwóch fikcyjnych leków;
- udokumentowane pomijanie dawek;
- rozdzielone notatki o objawach i syntetyczny marker bez stawiania diagnozy;
- sprzeczne albo zgodne notatki o statusie leku;
- zalecenie kontrolnego pomiaru i sprawdzenie, czy zapis kontrolny istnieje.

Własne notatki są `DocumentReference` z załącznikiem `text/plain`, zakodowanym
Base64. Agent pobiera wynik przez `search_documentreferences` i dekoduje potrzebny
tekst w sandboxie. Dodatkowe zlecenia leków i obserwacje są wyszukiwane ich
standardowymi narzędziami.

Przykład dla sześciu dodatnich i sześciu ujemnych przypadków (po jednym na typ):

```text
uv run --project agent python scripts/run_experiment.py --count 12 --seed 20261229 --scenario-difficulty hard --prepare-only
```

Typ scenariusza jest przypisywany cyklicznie. Dla 10 wariantów każdego typu i
każdej polaryzacji użyj co najmniej `--count 120`; ten dobór zapewnia 10
dodatnich i 10 ujemnych przypadków na każdy z sześciu typów. `easy`, `medium`,
`hard` i `expert` dodają odpowiednio 0, 1, 3 i 5 nieistotnych notatek do
każdego przypadku.

Zasoby zasilające agenta są w
`data/generated/<RunId>/fhir_scenarios`. Prywatne etykiety i oczekiwane
cytowania zapisują się do `data/benchmark/private/<RunId>-scenario-ground-truth.json`;
nie kopiuj ich do danych agenta. Wyniki tych zadań są oceniane tagami
`facts` oraz dokładnymi cytowaniami `ResourceType/id`. Wszystkie kody leków i
markery `hospital-benchmark.example` są fikcyjne i nie stanowią klinicznej bazy
wiedzy ani porady medycznej.
