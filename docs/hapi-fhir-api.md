# HAPI FHIR API

**Projekt:** Hospital LLM Agent Benchmark  
**FHIR:** R4 (4.0.1)  
**Serwer:** HAPI FHIR JPA  
**Baza:** PostgreSQL  
**Base URL:** `http://localhost:8080/fhir`

## 1. Rola HAPI FHIR

HAPI FHIR przechowuje kliniczne zasoby FHIR i udostępnia je przez REST API. W tym projekcie obejmuje to między innymi pacjentów, wizyty, rozpoznania, wyniki badań, leki, alergie i procedury.

HAPI nie zarządza agentami, scenariuszami benchmarku ani ewaluacją. Agent nie powinien łączyć się z nim bezpośrednio — robi to backend Spring Boot, który kontroluje dostęp i zapisuje wywołania.

## 2. Podstawowe operacje

| Metoda | Endpoint | Zastosowanie |
|---|---|---|
| `GET` | `/metadata` | CapabilityStatement serwera |
| `GET` | `/{resourceType}/{id}` | Pobranie zasobu |
| `GET` | `/{resourceType}` | Wyszukiwanie zasobów |
| `GET` | `/{resourceType}/{id}/_history` | Historia zasobu |
| `GET` | `/{resourceType}/{id}/_history/{vid}` | Konkretna wersja zasobu |
| `POST` | `/{resourceType}` | Utworzenie zasobu |
| `PUT` | `/{resourceType}/{id}` | Aktualizacja zasobu |
| `DELETE` | `/{resourceType}/{id}` | Usunięcie zasobu |
| `POST` | `/` | Transaction lub batch Bundle |

Dostępność operacji i parametry wyszukiwania należy potwierdzić na konkretnej instancji:

```http
GET http://localhost:8080/fhir/metadata
Accept: application/fhir+json
```

Odpowiedź opisuje wersję FHIR, obsługiwane zasoby, operacje i parametry wyszukiwania.

## 3. Zasoby używane w benchmarku

| Zasób | Przykładowe wyszukiwanie | Zastosowanie |
|---|---|---|
| `Patient` | `/Patient?name=John` | Dane demograficzne i identyfikacja |
| `Encounter` | `/Encounter?patient=123&status=finished` | Wizyty i hospitalizacje |
| `Condition` | `/Condition?patient=123&clinical-status=active` | Rozpoznania i aktywne problemy |
| `Observation` | `/Observation?patient=123&category=laboratory` | Wyniki badań i pomiary |
| `MedicationRequest` | `/MedicationRequest?subject=Patient/123&status=active` | Zlecone leki |
| `MedicationStatement` | `/MedicationStatement?subject=Patient/123` | Informacje o przyjmowanych lekach |
| `AllergyIntolerance` | `/AllergyIntolerance?patient=123` | Alergie i nietolerancje |
| `Procedure` | `/Procedure?patient=123&status=completed` | Procedury medyczne |
| `DiagnosticReport` | `/DiagnosticReport?subject=Patient/123` | Raporty diagnostyczne |


## 4. Przykłady

### Pobranie zasobu

```http
GET /Patient/123
Accept: application/fhir+json
```

```json
{
  "resourceType": "Patient",
  "id": "123",
  "active": true,
  "gender": "male"
}
```

### Wyszukiwanie

```http
GET /Observation?subject=Patient/123
Accept: application/fhir+json
```


### Utworzenie zasobu

```http
POST /Condition
Content-Type: application/fhir+json
```

```json
{
  "resourceType": "Condition",
  "subject": {
    "reference": "Patient/123"
  },
  "code": {
    "text": "Example condition"
  }
}
```

### Import danych

Do importu danych Synthea można użyć `Bundle` typu `transaction`:

```http
POST /
Content-Type: application/fhir+json
```

Wpis transakcji określa zasób oraz operację, np. `PUT Patient/123`. Dzięki temu powiązane dane można zaimportować w jednym żądaniu.

## 5. Błędy i odpowiedzi

Problemy z przetwarzaniem żądania mogą być zwracane jako zasób `OperationOutcome`. Backend powinien analizować zarówno status HTTP, jak i treść odpowiedzi.

| HTTP | Znaczenie |
|---|---|
| `200` | Operacja zakończona poprawnie |
| `201` | Zasób utworzony |
| `400` | Niepoprawne żądanie |
| `401` / `403` | Brak uwierzytelnienia lub uprawnień |
| `404` | Nie znaleziono zasobu |
| `409` / `412` | Konflikt lub niezgodność wersji |
| `422` | Niepoprawna treść zasobu |
| `429` | Przekroczony limit żądań |
| `500` | Błąd serwera |

W przypadku `429` lub wybranych błędów serwera backend może wykonać kontrolowaną ponowną próbę. Nie powinien jednak powtarzać operacji bez limitu.

## 6. Konfiguracja

W projekcie przyjmujemy:

- FHIR R4;
- PostgreSQL i bazę `hospital_fhir`;
- endpoint `/fhir`;
- komunikację backendu z HAPI przez sieć Docker Compose;
- brak bezpośredniego dostępu agenta do HAPI.

Wersję obrazu HAPI należy przypiąć do konkretnego wydania. Używanie `latest` utrudnia powtarzanie eksperymentów, ponieważ aktualizacja może zmienić zachowanie API.

## 7. Szybki test po uruchomieniu

Po uruchomieniu serwera warto sprawdzić:

1. `GET /metadata` — wersję FHIR i możliwości serwera;
2. `GET /Patient` — wyszukiwanie;
3. `GET /Patient/{id}` — odczyt konkretnego pacjenta;
4. `GET /Observation?subject=Patient/{id}` — dane powiązane z pacjentem;
5. `POST /` z małym Transaction Bundle — import;
6. `GET /Patient/{id}/_history` — historię wersji.

Wyniki testu należy dopisać do dokumentacji wdrożenia.

## 8. Dokumentacja referencyjna

- [HAPI FHIR JPA Server](https://hapifhir.io/hapi-fhir/docs/server_jpa/)
- [HAPI FHIR Search](https://hapifhir.io/hapi-fhir/docs/server_jpa/search.html)
- [REST Operations](https://hapifhir.io/hapi-fhir/docs/server_plain/rest_operations.html)
- [FHIR R4](https://hl7.org/fhir/R4/)
