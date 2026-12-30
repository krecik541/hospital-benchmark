# Hospital Benchmark

MVP backendu benchmarkowego z osobną instancją HAPI FHIR JPA i PostgreSQL.

## Uruchomienie

1. Skopiuj `.env.example` do `.env` i zmień wszystkie hasła.
2. Uruchom `docker compose up --build`.
3. Importer poczeka na HAPI i zaimportuje bund­le z `data/import/fhir`.
4. Sprawdź HAPI: `http://localhost:8080/fhir/metadata`.
5. Sprawdź backend: `http://localhost:8081/api/v1/actuator/health`.

Pierwsze uruchomienie tworzy dwie bazy w kontenerze PostgreSQL:

- `hospital_fhir` dla HAPI (`hapi_user`);
- `hospital_benchmark` dla backendu (`benchmark_user`).

Skrypt inicjalizacyjny jest wykonywany wyłącznie dla nowego wolumenu PostgreSQL.
Po zmianie haseł lub skryptu inicjalizacyjnego należy usunąć wolumen danych i
uruchomić Compose ponownie.

Migracje tabel backendu wykonuje Flyway przy starcie aplikacji. HAPI zarządza
własnym schematem JPA w bazie `hospital_fhir`.

Importer zapisuje znaczniki zaimportowanych plików w wolumenie
`fhir_import_state`, dzięki czemu ponowne uruchomienie nie wysyła tych samych
transaction bundles ponownie.

## Agent, dane testowe i ground truth

Instrukcje uruchamiania agenta LangGraph/MCP, tworzenia pacjentów Synthea,
zakresu narzędzi FHIR, ground truth oraz sandboxa Python znajdują się w
[docs/agent-usage.md](./docs/agent-usage.md).
Format ground truth, reguły pewności i typy generowanych zadań opisuje
[docs/ground-truth.md](./docs/ground-truth.md).

Pełny eksperyment można przygotować i uruchomić na Windows, macOS lub Linuxie:
`uv run --project agent python scripts/run_experiment.py --count 10 --seed 20261206 --agent-name model-a`.
Skrypt automatyzuje zależności projektu, pobranie Synthea, generowanie/import
kohorty, wstrzykiwanie scenariuszy, uruchomienie sandboxa i zapis raportu;
wymagane pozostaje skonfigurowanie endpointu modelu.

## Struktura repozytorium

hospital-benchmark/
│
├── docker-compose.yml
├── .env.example
├── README.md
│
├── infrastructure/
│   ├── postgres/
│   │   └── init/
│   │       └── 01-create-databases.sql
│   │
│   └── hapi/
│       └── application.yaml
│
├── backend/
│   ├── pom.xml
│   └── src/
│       ├── main/
│       │   ├── java/pl/hospital/benchmark/
│       │   │   ├── HospitalBenchmarkApplication.java
│       │   │   ├── config/
│       │   │   │   └── FhirClientConfig.java
│       │   │   ├── controller/
│       │   │   │   └── DatasetController.java
│       │   │   ├── dto/
│       │   │   │   └── DatasetDto.java
│       │   │   └── service/
│       │   │       └── DatasetService.java
│       │   │
│       │   └── resources/
│       │       ├── application.yaml
│       │       └── db/migration/
│       │           └── V1__initial_schema.sql
│       │
│       └── test/
│
├── data/
│   ├── synthea/
│   └── import/
│
└── docs/
    ├── architecture.md
    ├── database-schema.md
    └── fhir-resources.md