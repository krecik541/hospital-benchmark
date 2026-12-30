# Uruchomienie eksperymentu z agentem

Instrukcja prowadzi od sklonowania repozytorium do raportu z porównywalnego
eksperymentu. Główny skrypt Python działa na Windows, macOS i Linuxie; nie
wymaga ręcznego klonowania Synthea ani wpisywania poleceń do importu danych.
Wszystkie dane Synthea są syntetyczne i nie służą do opieki klinicznej.

## Wymagania

Zainstaluj jednorazowo i dodaj do `PATH`:

- Git;
- Java 21 lub nowszą;
- `uv`;
- Docker z Docker Compose i uruchomionym silnikiem.

Potrzebny jest również endpoint modelu zgodny z OpenAI API. Pierwsze
uruchomienie pobiera źródła Synthea, zależności Gradle, pakiety Python/Maven
oraz obrazy kontenerów, więc może potrwać dłużej. Skrypt nie instaluje Git,
Javy, `uv`, Dockera ani nie konfiguruje endpointu modelu.

## 1. Sklonuj projekt i skonfiguruj model

W dowolnym terminalu:

```text
git clone <adres-repozytorium-hospital-benchmark> hospital-benchmark
cd hospital-benchmark
```

W katalogu projektu utwórz `.env` na podstawie `.env.example` albo pozwól
skryptowi utworzyć go przy pierwszym uruchomieniu. Wpisz nazwę modelu, adres
OpenAI-compatible API oraz klucz:

```text
OPENAI_MODEL=<nazwa-modelu>
OPENAI_BASE_URL=<adres-endpointu>/v1
OPENAI_API_KEY=<klucz-modelu-lub-local>
```

Skrypt tworzy losowe hasła PostgreSQL/HAPI i klucz API backendu, jeśli wartości
w `.env` nadal są przykładowe. Nie udostępniaj `.env` ani nie umieszczaj klucza
modelu w poleceniu. Dla lokalnego endpointu można pozostawić `local` jako klucz,
jeśli endpoint tego wymaga. Dla lokalnego Ollama pod `localhost:11434` agent
używa natywnego API z kontekstem 16 384 tokenów, zamiast domyślnego kontekstu
4 096 tokenów endpointu OpenAI-compatible. Zapis FHIR pozostaje domyślnie
wyłączony.

## 2. Uruchom eksperyment

To samo polecenie działa w PowerShell, CMD, macOS i Linuxie:

```text
uv run --project agent python scripts/run_experiment.py --count 10 --seed 20261206 --agent-name model-a
```

Skrypt automatycznie:

1. tworzy/uzupełnia `.env` i instaluje zależności Python;
2. klonuje oficjalne repozytorium Synthea obok projektu, jeśli go brakuje,
   oraz uruchamia właściwy launcher dla systemu operacyjnego; Gradle pobiera
   brakujące biblioteki i swoją dystrybucję;
3. generuje kohortę, zapisuje seed, commit Synthea i pozostałe metadane;
4. zachowuje oryginalne bund­le Synthea, tworzy w `fhir_scenarios` osobne
   bund­le z deterministycznie wstrzykniętymi przypadkami i odkłada ich
   oczekiwane odpowiedzi w katalogu prywatnym;
5. tworzy ground truth z bundli scenariuszowych i bezpiecznie kopiuje je do
   katalogu importu, nie nadpisując istniejących danych; przy kopiowaniu usuwa
   z kopii niepoprawne referencje `Location?...|null`, zachowując ich opis;
6. ustawia allowlistę identyfikatorów pacjentów w `.env`;
7. generuje zadania benchmarku i prywatny klucz odpowiedzi, łącząc zwykłe
   zadania odtworzenia FHIR z zadaniami wstrzykniętych scenariuszy;
8. pobiera obraz sandboxa Python, jeśli nie ma go lokalnie, uruchamia
   PostgreSQL, synchronizuje hasła ról aplikacyjnych z aktualnym `.env`
   (również dla istniejącego wolumenu), a następnie uruchamia HAPI, importer
   i backend;
9. uruchamia agenta i zapisuje raport oraz surowe odpowiedzi.

Kohorta jest ograniczona do 500 pacjentów, zgodnie z limitem allowlisty
backendu. Na końcu skrypt wypisze `Run ID` i ścieżki wyników. Dane i raporty są
w `data/generated`, `data/ground_truth` oraz `data/benchmark`.

Każda nowa kohorta powinna używać nowego ziarna (`--seed`). Ponowne użycie
ziarna Synthea tworzy tych samych pacjentów, a staging celowo odrzuci inne
bund­le z tymi samymi ID zamiast nadpisywać wcześniej przygotowane dane. Do
porównania agentów nie generuj kohorty ponownie — użyj istniejącego `--run-id`.
Scenariusze są przypisywane cyklicznie do pacjentów; `--scenario-difficulty`
może mieć wartość `easy`, `medium`, `hard` lub `expert` (domyślnie `hard`).
Ponowne użycie `Run ID` wymaga zachowania tego samego poziomu trudności, aby
zadania i odpowiedzi pozostały identyczne.

### Próba przygotowawcza

Aby wygenerować pacjentów, ground truth oraz zadania bez uruchamiania Dockera
i modelu:

```text
uv run --project agent python scripts/run_experiment.py --count 10 --seed 20261206 --prepare-only
```

Przykład z jednym dodatnim i jednym ujemnym przypadkiem dla każdego z sześciu
typów scenariuszy:

```text
uv run --project agent python scripts/run_experiment.py --count 12 --seed 20261229 --scenario-difficulty hard --prepare-only
```

Do krótszego sprawdzenia można dodać `--task-limit 20`. Ograniczony zestaw
zadań nie jest porównywalny z pełnym; wszystkie oceniane agenty muszą dostać
identyczny zestaw zadań.
Runner wypisuje postęp osobno dla każdego zadania i zapisuje ukończone
odpowiedzi na bieżąco w pliku `*-responses.json`. Pełny benchmark może długo
działać, ponieważ zadania są wykonywane sekwencyjnie.

Generator MVP obsługuje sześć scenariuszy: potencjalne działanie niepożądane
leku, jawnie oznaczoną interakcję fikcyjnych leków, pomijanie dawek,
niezdiagnozowany wzorzec objawów i pomiarów, sprzeczne informacje o leku oraz
brak udokumentowanej kontroli. Przy `--count 120` powstaje 10 pozytywnych i 10
negatywnych przykładów każdego typu. Kody i treści scenariuszy są fikcyjne:
nie korzystają z klinicznej bazy interakcji i nie stanowią diagnozy ani porady.
Prywatny klucz scenariuszy znajduje się w
`data/benchmark/private/<RunId>-scenario-ground-truth.json`; nie udostępniaj go
agentowi.

## 3. Porównaj agentów

Zachowaj ten sam `Run ID`, aby agenty otrzymały identyczną kohortę, ground
truth i zestaw zadań. Uruchom kolejny model, zmieniając nazwę i opcjonalnie
ustawienia endpointu:

```text
uv run --project agent python scripts/run_experiment.py --run-id 20261206T213230Z_20261206 --agent-name model-b --model <nazwa-modelu> --base-url <adres-endpointu>/v1
```

Klucz API pozostaje w `.env`. Warto wykonać kilka przebiegów dla
niedeterministycznych modeli. Nazwa agenta jest oczyszczana w nazwach plików,
a każdy raport i odpowiedzi są zapisywane osobno.

Raporty można porównać poleceniem:

```text
uv run --project agent hospital-agent-benchmark compare --reports data/benchmark/results/20261206T213230Z_20261206-model-a-report.json data/benchmark/results/20261206T213230Z_20261206-model-b-report.json --output data/benchmark/results/20261206T213230Z_20261206-comparison.json
```

Porównywarka odrzuca raporty o różnych zestawach zadań.

## Co mierzą benchmark i ground truth

Ground truth pochodzi z bundli przed importem do HAPI. Agent nie dostaje go
przez narzędzia. Rozszerzony format `v2` zawiera fakty, oś czasu, jawne
referencje, trendy liczbowe i asercje `known_true` / `known_false` / `unknown`.
Pliki są w `data/ground_truth/<RunId>/v2`, a prywatny klucz odpowiedzi w
`data/benchmark/private` (oba katalogi są ignorowane przez Git); klucz nie
trafia do promptu. Pełny schemat i reguły opisuje
[docs/ground-truth.md](./ground-truth.md).

Automatyczny zestaw obejmuje:

1. **Wyszukiwanie zasobów** — ID zasobów FHIR przypisanych do pacjenta;
2. **Historia i rozumowanie temporalne** — fakty z wielu zasobów, jawne
   powiązania z wizytami, wybór najnowszego pomiaru i matematyczny trend
   najwcześniejszej do najpóźniejszej wartości;
3. **Uzgadnianie leków** — oddzielenie zleceń od udokumentowanych podań oraz
   sprawdzenie zapisów o alergiach bez wnioskowania, że recepta oznacza
   przyjęcie leku;
4. **Kohorta z niepewnością** — podział jawnych statusów Condition na
   potwierdzone aktywne, jawnie nieaktywne i nieznane;
5. **Cytowanie źródła** — mierzone osobno od poprawności wydobytych faktów.

Raport podaje precyzję, czułość i F1 dla faktów oraz cytowań, wyniki według
rodzaju zadania, ukończone zadania i średni czas wykonania. Ocena jest
deterministyczna i nie używa LLM jako sędziego. Nie ocenia jakości swobodnego
opisu, diagnozy ani zaleceń klinicznych; do tego potrzebny jest odrębny zestaw
odpowiedzi zweryfikowanych przez człowieka.

Brak faktu oznacza tylko „brak zapisu w tym syntetycznym zbiorze”, a nie dowód,
że zdarzenie nie zaszło. `MedicationRequest` nie dowodzi przyjęcia leku, a współwystępowanie zdarzeń nie
dowodzi związku przyczynowego. Trend liczbowy nie jest sam w sobie pogorszeniem
klinicznym. Zachowuj seed, commit Synthea, metadane kohorty, raport i wersję
modelu.

## Narzędzia FHIR i precyzyjne filtry

Narzędzia wyszukiwania mają osobne schematy argumentów, więc agent widzi tylko
filtry właściwe dla danego rodzaju zasobu. Każde wyszukiwanie historii wymaga
`patient_id` z allowlisty. Zakresy `date_from` i `date_to` są włączne i
przyjmują `YYYY-MM-DD`; znaczenie daty zależy od zasobu:

Skrócona lista narzędzi i przykład wywołania znajduje się w
[docs/tools.md](./tools.md).

| Narzędzie | Filtry |
| --- | --- |
| `search_observations` | data efektywna, kod, kategoria, status, sortowanie po dacie |
| `search_conditions` | data początku, kod, status kliniczny, status weryfikacji |
| `search_encounters` | data wizyty, status, klasa wizyty, typ wizyty |
| `search_medicationrequests` | data wystawienia, kod leku, kategoria, status, intent |
| `search_medicationadministrations` | data podania, kod leku, status |
| `search_procedures` | data wykonania, kod, kategoria, status |
| `search_diagnosticreports` | data raportu, kod, kategoria, status |
| `search_documentreferences` | data dokumentu, kategoria, status, typ |
| `search_allergyintolerances` | data zapisu, kod, status kliniczny, status weryfikacji |
| `search_careplans` | data, kategoria, status |
| `search_goals` | data docelowa, kategoria, status cyklu życia |

Dla kodów można podać kod FHIR z systemem, np.
`http://loinc.org|718-7`; ogranicza to wyniki dokładniej niż sam kod. Kategorie,
statusy, klasy i typy są kodami FHIR danego zasobu. `sort="date_desc"` zwraca
najnowsze wyniki jako pierwsze, a `sort="date_asc"` najstarsze. `count` określa
maksimum wyników (1–100, domyślnie 20). Jeśli zakres nadal zwraca zbyt wiele
wyników, zawęź daty i wykonaj kolejne wyszukiwanie dla osobnego przedziału.

Backend sprawdza, czy dany filtr jest obsługiwany przez wybrane narzędzie i
zwraca błąd dla nieobsługiwanych filtrów zamiast po cichu pomijać warunek.
Ogranicza też zapytania do `AGENT_ALLOWED_PATIENT_IDS`; wymaga klucza API i nie
udostępnia bezpośrednio bazy danych, plików ground truth ani połączenia do HAPI.

## Sandbox i zapisy

Sandbox Python jest dostępny domyślnie w lokalnym agencie i serwerze MCP.
Używa efemerycznego kontenera Docker bez sieci ani montowania plików hosta,
z limitami zasobów, czasu, wejścia i wyjścia. Skrypt eksperymentu pobiera obraz
sandboxa przed uruchomieniem agenta, jeśli brakuje go lokalnie. Aby wyłączyć
sandbox w CLI, podaj `--no-code`; dla MCP ustaw `ENABLE_AGENT_CODE=false`.

Agent może też udostępniać narzędzia tworzące `Observation`,
`MedicationRequest` i `ServiceRequest`, ale zapis jest domyślnie wyłączony.
Wymaga jednocześnie `--allow-write` i `FHIR_WRITES_ENABLED=true`. Nie włączaj go
w benchmarku odczytu, chyba że osobno oceniasz zapisy.

Serwer MCP musi otrzymać w swoim środowisku `AGENT_API_KEY` i
`BENCHMARK_BACKEND_URL`; sandbox jest w nim włączony domyślnie. To sandbox
lokalnego środowiska badawczego, a nie izolacja dla złośliwych obciążeń
wielodostępnych. Nie udostępniaj Dockerowi sekretów ani plików hosta i nie
uruchamiaj kodu z niezaufanych promptów.

Wyniki wyszukiwań FHIR są przechowywane w pamięci agenta i narzędziu wyszukiwania
zwracają wyłącznie nieprzezroczysty `data_ref` oraz liczbę rekordów. Gdy agent
wywoła `run_python_analysis` z tym odnośnikiem, agent przekazuje oryginalny JSON
bezpośrednio do wejścia kontenera; rekordy nie są umieszczane w kontekście modelu.
Referencje są ograniczone czasowo do 15 minut i mogą być użyte do kolejnych analiz
w tym samym procesie agenta.
