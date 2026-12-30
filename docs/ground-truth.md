# Ground truth: format, reguły i ocena

Ground truth to prywatny, deterministyczny opis danych FHIR używany wyłącznie
przez generator zadań i ewaluator. Powstaje z oryginalnych bundli Synthea przed
importem do HAPI. Agent nie dostaje plików ground truth ani klucza odpowiedzi;
widzi dane przez ograniczone narzędzia FHIR.

## Generowanie i lokalizacja

Pełny eksperyment tworzy ground truth automatycznie. Można je też wygenerować
osobno:

```text
uv run --project agent python -m hospital_agent.ground_truth --input-dir data/generated/<RunId>/fhir --output-dir data/ground_truth/<RunId>/v2
```

Wynikiem jest osobny plik JSON dla każdego pacjenta. `schemaVersion: "2.0"`
oznacza rozszerzony format. Pliki trafiają do ignorowanego przez Git katalogu
`data/ground_truth`; klucz benchmarku pozostaje osobno w
`data/benchmark/private`.

## Co zawiera plik pacjenta

- `patient` — ID oraz wybrane dane demograficzne z Patient.
- `facts` — znormalizowane zasoby i zapisane pola: ID, statusy, kody z
  systemami, daty, wartości, jednostki, zakresy referencyjne, komponenty,
  dawki i referencje. Uwzględniane typy to m.in. Condition, Encounter,
  Observation, MedicationRequest, MedicationAdministration, AllergyIntolerance,
  Procedure, CarePlan i Goal.
- `resourceCounts` i `resourceCoverage` — liczba znalezionych zasobów. Wartość
  `unknown` w pokryciu oznacza, że w przekazanych bundlach nie znaleziono
  zasobu danego typu; **nie dowodzi**, że zdarzenie nie miało miejsca.
- `timeline` — zapisane zdarzenia uporządkowane po dacie zasobu.
- `relations` — jawne połączenia FHIR, np. zasób z referencją do Encounter.
  Powiązanie nie jest dopowiadane na podstawie samej zbieżności dat.
- `knowledge` — ograniczone, trójwartościowe asercje z cytowaniem zasobu:
  `known_true`, `known_false` albo `unknown`.
- `derived.observationTrends` — matematyczne porównanie najwcześniejszego i
  najpóźniejszego pomiaru liczbowego o identycznych kodach i jednostce:
  wartości, liczba pomiarów, delta, kierunek oraz źródła. Trend nie oznacza
  klinicznego pogorszenia ani poprawy.

## Reguły pewności

- **Condition:** jawny status kliniczny `active`, `recurrence` lub `relapse`
  potwierdza aktywny wpis; `inactive`, `remission` lub `resolved` potwierdza,
  że wpis nie jest oznaczony jako aktywny. Brak lub sprzeczne statusy dają
  `unknown`.
- **MedicationRequest:** status FHIR opisuje stan zlecenia. Nie dowodzi, że
  pacjent przyjął lek; `medication.currently_taken` pozostaje `unknown`.
  MedicationAdministration jest przechowywany osobno jako zapis podania i
  również sam nie potwierdza bieżącego stosowania.
- **AllergyIntolerance:** status weryfikacji `confirmed` daje `known_true`,
  `refuted` — `known_false`; pozostałe lub brak statusu dają `unknown`.
- Brak zasobu lub pola nie jest automatycznie zamieniany na `known_false`.
  Asercje rozstrzygają tylko to, co wynika z jawnego zapisu FHIR.

## Zadania generowane z ground truth

Generator tworzy mierzalne zadania z prywatnym kluczem odpowiedzi:

1. **Odnajdywanie i odtwarzanie zasobów** — ID, statusy, kody, wartości, daty
   i cytowania.
2. **Rozumienie historii pacjenta** — ułożenie zapisanych faktów z wielu
   rodzajów zasobów w jednej osi czasu, bez dopisywania diagnoz ani przyczyn.
3. **Rozumowanie temporalne** — wybór najnowszego pomiaru oraz porównanie
   najwcześniejszej i najpóźniejszej wartości w grupie o tych samych kodach
   i jednostce.
4. **Uzgadnianie leków i bezpieczeństwo** — oddzielne raportowanie zleceń,
   udokumentowanych podań i alergii; agent nie może utożsamiać recepty
   z przyjęciem leku.
5. **Powiązania między zasobami** — odtworzenie wyłącznie jawnych referencji
   do wizyty.
6. **Identyfikacja kohorty z niepewnością** — dla małej, deterministycznie
   dobranej grupy pacjentów agent klasyfikuje aktywny zapis Condition jako
   `known_true`, `known_false` albo `unknown`. `known_false` wymaga co najmniej
   jednego Condition i jawnego nieaktywnego statusu dla każdego z nich;
   brak Condition oznacza `unknown`.

W kluczu odpowiedzi są oczekiwane fakty i źródłowe cytowania. Publiczne zadania
nie zawierają etykiet odpowiedzi. Ewaluator raportuje precyzję, czułość i F1
faktów oraz cytowań, w tym wyniki dla kategorii zadań. Struktury i cytowania są
porównywane deterministycznie; ocena nie używa LLM jako sędziego.

## Granice obecnej implementacji

### Prywatny klucz scenariuszy

Runner może dołączyć do Synthea sześć deterministycznych, syntetycznych
scenariuszy kontrolowanych: potencjalne działanie niepożądane, jawnie
oznaczoną interakcję, niestosowanie się do dawkowania, wzorzec objawów bez
diagnozy, sprzeczne notatki o statusie leku i brak udokumentowanej kontroli.
Przypadki pozytywne i negatywne są przydzielane cyklicznie; każdy pacjent ma
najwyżej jeden przypadek. Poziom trudności dodaje notatki rozpraszające.

Wstrzyknięte FHIR zasoby trafiają do
`data/generated/<RunId>/fhir_scenarios`, a manifest przypadków z oczekiwanymi
tagami oraz cytowaniami pozostaje w
`data/benchmark/private/<RunId>-scenario-ground-truth.json`. Generator zadań
czyta ten manifest tylko po stronie ewaluatora i dopisuje publiczne polecenia
bez etykiet. Oceniane tagi są porównywane jako zbiory, a źródła jako dokładne
cytowania FHIR.

To kontrolowane testy przepływu informacji i rozumowania nad treścią
scenariusza, nie walidacja kliniczna. Leki, kody interakcji i markery są
fikcyjne; związek przyczynowy nie jest uznawany za potwierdzony. Brak wpisu o
kontroli jest oceniany wyłącznie w jawnie określonym, kompletnym zakresie
syntetycznego scenariusza. Poziomy `easy`, `medium`, `hard` i `expert` dodają
odpowiednio 0, 1, 3 i 5 nieistotnych notatek.

Ground truth nie ocenia poprawności diagnozy, klinicznej istotności trendu ani
przyczynowości. Brak zasobu oznacza tylko brak zapisu w dostarczonym zbiorze.
Zadania cohort są ograniczone do jawnego statusu Condition i nie twierdzą, że
pacjent nie ma schorzenia.

Scenariusze wymagające kolejności działań, blokowania wypisu, tworzenia
podsumowania lub sprawdzania końcowego stanu szpitala wymagają trwałego,
stanowego środowiska oraz logowania akcji. Obecny backend nie udostępnia
takiego workflow, więc takie zadania nie są jeszcze punktowane. Nie należy
interpretować ich jako zaimplementowanych tylko dlatego, że struktura FHIR
zawiera powiązane dane.

Ground truth z Synthea opisuje syntetyczny zapis, a nie rzeczywistą dokumentację
ani zalecenie medyczne. Zachowuj seed, commit Synthea i wersję schematu przy
porównywaniu przebiegów.
