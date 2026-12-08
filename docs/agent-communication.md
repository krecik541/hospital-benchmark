# Komunikacja z agentem

**Projekt:** Hospital LLM Agent Benchmark  
**Backend:** Java 21 + Spring Boot  
**Serwer FHIR:** HAPI FHIR JPA (R4)  
**Komunikacja:** REST API i JSON tool calls

> **Stan implementacji:** dostępne są narzędzia FHIR przez zabezpieczone
> endpointy `/tools` oraz agent LangGraph/MCP. API cyklu życia `/executions`,
> trwałe logowanie `tool_calls` i ewaluator pozostają do implementacji; tabele
> w migracji są schematem docelowym, a nie działającymi endpointami.

## 1. Rola architektury

Agent LLM wykonuje zadania w symulowanym środowisku szpitalnym. Może odczytywać dane pacjenta, analizować historię leczenia i - jeśli pozwala na to scenariusz - tworzyć wybrane zasoby kliniczne.

Każde wykonanie zadania i każde wywołanie narzędzia musi być zapisane, tak aby można było odtworzyć przebieg eksperymentu.

Agent nie łączy się bezpośrednio z HAPI FHIR. Wszystkie operacje przechodzą przez backend Spring Boot:

```text
LLM Agent
    │ tool call
    ▼
Spring Boot – walidacja, autoryzacja, logowanie
    │ FHIR REST
    ▼
HAPI FHIR JPA ─── PostgreSQL
```

Backend benchmarku przechowuje osobno scenariusze, wykonania, wywołania narzędzi i wyniki ewaluacji. `ground_truth` jest dostępne wyłącznie dla ewaluatora.

## 2. Odpowiedzialność komponentów

### Agent

Agent:

- otrzymuje instrukcję zadania i dostępny kontekst;
- wybiera narzędzia i przekazuje im argumenty;
- interpretuje wyniki;
- przygotowuje odpowiedź końcową.

Agent nie powinien mieć dostępu do SQL, `ground_truth`, dowolnych zapytań HTTP do HAPI ani funkcji resetowania danych.

### Backend Spring Boot

Backend:

- udostępnia katalog ograniczonych narzędzi FHIR;
- wymaga klucza serwisowego i pilnuje listy dozwolonych ID pacjentów;
- waliduje parametry wyszukiwania i payloady zapisu;
- wykonuje żądania do HAPI i zwraca odpowiedzi FHIR;
- domyślnie blokuje zapisy.

Zarządzanie wykonaniami, trwałe logowanie i reset są elementami docelowymi,
ale nie są jeszcze dostępne jako API.

### HAPI FHIR

HAPI przechowuje dane kliniczne i udostępnia standardowe operacje FHIR. Nie zarządza agentami, scenariuszami ani wynikami benchmarku.

## 3. Narzędzia agenta

Agent ma następujące narzędzia odczytu:

| Narzędzie | Zastosowanie |
|---|---|
| `search_patients` | Wyszukiwanie pacjentów |
| `search_encounters` | Historia wizyt i hospitalizacji |
| `search_conditions` | Rozpoznania i problemy zdrowotne |
| `search_observations` | Wyniki badań i pomiary |
| `search_medicationrequests` | Leki i zlecenia |
| `search_medicationadministrations` | Udokumentowane podania leków |
| `search_procedures` | Wykonane procedury |
| `search_diagnosticreports` | Raporty diagnostyczne |
| `search_documentreferences` | Dokumenty kliniczne |
| `search_allergyintolerances` | Alergie i nietolerancje |
| `search_careplans` | Plany opieki |
| `search_goals` | Cele pacjenta |

Opcjonalne narzędzia zapisu to `create_observation`,
`create_medicationrequest` i `create_servicerequest`. Włączają je osobno
`--allow-write` po stronie agenta i `FHIR_WRITES_ENABLED=true` po stronie
backendu. Usuwanie zasobów jest niedostępne.

Każde narzędzie powinno mieć nazwę, opis, schemat argumentów i wyniku, reguły walidacji oraz wymagane uprawnienia. Przykładowe wywołanie:

```json
{
  "patient_id": "123",
  "category": "laboratory",
  "date_from": "2024-01-01",
  "count": 50
}
```

Wyniki wyszukiwania powinny zachowywać standardowy format FHIR `Bundle` typu `searchset`.

## 4. API backendu

Base URL: `http://localhost:8081/api/v1`

### Cykl życia wykonań (docelowy, jeszcze niezaimplementowany)

| Metoda | Endpoint | Znaczenie |
|---|---|---|
| `POST` | `/executions` | Utworzenie wykonania |
| `GET` | `/executions/{id}` | Pobranie informacji o wykonaniu |
| `POST` | `/executions/{id}/start` | Rozpoczęcie wykonania |
| `POST` | `/executions/{id}/complete` | Zapisanie odpowiedzi końcowej |
| `POST` | `/executions/{id}/fail` | Oznaczenie wykonania jako nieudanego |

### Wywołania narzędzi (zaimplementowane)

| Metoda | Endpoint | Znaczenie |
|---|---|---|
| `GET` | `/tools` | Lista narzędzi |
| `POST` | `/tools/{toolName}` | Wykonanie wyszukiwania albo dozwolonego zapisu |

Każde żądanie wymaga nagłówka `X-Agent-Api-Key`. Pacjenci są ograniczani
konfiguracją `AGENT_ALLOWED_PATIENT_IDS`; pusta lista blokuje zapytania.
Dokładne uruchomienie, schemat parametrów i źródła ground truth opisuje
[`agent-usage.md`](./agent-usage.md).

## 5. Rejestrowanie i bezpieczeństwo

Docelowo tabela `benchmark.tool_calls` zapisuje co najmniej:

- `execution_id` i numer kolejny;
- nazwę narzędzia oraz argumenty;
- wynik i status;
- czas rozpoczęcia, zakończenia i trwania;
- komunikat błędu, jeśli wystąpił.


W MVP obowiązują:

- brak bezpośredniego dostępu agenta do HAPI i SQL;
- ograniczona lista narzędzi;
- kontrola pacjenta przy każdym wywołaniu;
- limit liczby wywołań, czasu i rozmiaru odpowiedzi;
- walidacja danych wejściowych i paginacji;
- osobne uprawnienia do operacji zapisu.

Przed uruchomieniem kolejnego agenta środowisko należy przywrócić do stanu początkowego:

```text
reset → wykonanie agenta → zapis wyników → reset → kolejny agent
```

Reset nie jest narzędziem dostępnym dla agenta.

## 6. Ewaluacja

Po zakończeniu wykonania ewaluator może obliczyć między innymi:

- powodzenie zadania;
- poprawność i kompletność odpowiedzi;
- poprawność wywołań narzędzi;
- liczbę wywołań i czas wykonania;
- liczbę niepopartych twierdzeń;
- zużycie tokenów, jeśli dostarcza je provider.

Wyniki zapisujemy w `benchmark.evaluations`. Dzięki resetowi dwa wykonania tego samego zadania powinny zaczynać się z porównywalnego stanu danych.
