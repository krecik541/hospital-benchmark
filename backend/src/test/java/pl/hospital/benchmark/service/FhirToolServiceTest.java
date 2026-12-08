package pl.hospital.benchmark.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.queryParam;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;
import pl.hospital.benchmark.dto.FhirToolRequest;

class FhirToolServiceTest {
  private MockRestServiceServer server;
  private FhirToolService service;

  @BeforeEach
  void setUp() {
    RestClient.Builder builder = RestClient.builder().baseUrl("http://hapi.test/fhir");
    server = MockRestServiceServer.bindTo(builder).build();
    service = new FhirToolService(builder.build(), false, "p-1,p-2");
  }

  @Test
  void searchesObservationsWithinAllowedPatientAndDateRange() {
    server.expect(request -> assertEquals("/fhir/Observation", request.getURI().getPath()))
        .andExpect(method(HttpMethod.GET))
        .andExpect(queryParam("patient", "Patient/p-1"))
        .andExpect(queryParam("code", "http://loinc.org%7C718-7"))
        .andExpect(queryParam("category", "laboratory"))
        .andExpect(queryParam("date", "ge2024-01-01", "le2024-12-31"))
        .andExpect(queryParam("_sort", "-date"))
        .andExpect(queryParam("_count", "20"))
        .andRespond(withSuccess(
            "{\"resourceType\":\"Bundle\",\"type\":\"searchset\",\"entry\":[]}",
            MediaType.parseMediaType("application/fhir+json")));

    var result = service.search(
        "search_observations",
        request("{\"patientId\":\"p-1\",\"dateFrom\":\"2024-01-01\","
            + "\"dateTo\":\"2024-12-31\",\"category\":\"laboratory\","
            + "\"code\":\"http://loinc.org|718-7\",\"sort\":\"date_desc\"}"));

    assertEquals("Bundle", result.path("resourceType").asText());
    server.verify();
  }

  @Test
  void rejectsPatientOutsideConfiguredScopeBeforeCallingHapi() {
    ResponseStatusException exception = assertThrows(
        ResponseStatusException.class,
        () -> service.search(
            "search_conditions",
            request("{\"patientId\":\"p-3\"}")));

    assertEquals(403, exception.getStatusCode().value());
    server.verify();
  }

  @Test
  void patientSearchIsRestrictedToConfiguredIds() {
    server.expect(request -> assertEquals("/fhir/Patient", request.getURI().getPath()))
        .andExpect(method(HttpMethod.GET))
        .andExpect(queryParam("_id", "p-1,p-2"))
        .andRespond(withSuccess(
            "{\"resourceType\":\"Bundle\",\"type\":\"searchset\",\"entry\":[]}",
            MediaType.parseMediaType("application/fhir+json")));

    service.search(
        "search_patients",
        request("{\"name\":\"Ada\"}"));

    server.verify();
  }

  @Test
  void searchesMedicationRequestsWithResourceSpecificFilters() {
    server.expect(request -> assertEquals("/fhir/MedicationRequest", request.getURI().getPath()))
        .andExpect(method(HttpMethod.GET))
        .andExpect(queryParam("subject", "Patient/p-1"))
        .andExpect(queryParam("authoredon", "ge2024-01-01", "le2024-01-31"))
        .andExpect(queryParam("medication", "http://www.nlm.nih.gov/research/umls/rxnorm%7C860975"))
        .andExpect(queryParam("category", "community"))
        .andExpect(queryParam("intent", "order"))
        .andRespond(withSuccess(
            "{\"resourceType\":\"Bundle\",\"type\":\"searchset\",\"entry\":[]}",
            MediaType.parseMediaType("application/fhir+json")));

    service.search("search_medicationrequests", request(
        "{\"patientId\":\"p-1\",\"dateFrom\":\"2024-01-01\",\"dateTo\":\"2024-01-31\","
            + "\"code\":\"http://www.nlm.nih.gov/research/umls/rxnorm|860975\","
            + "\"category\":\"community\",\"intent\":\"order\"}"));

    server.verify();
  }

  @Test
  void mapsConditionClinicalAndVerificationStatusSeparately() {
    server.expect(request -> assertEquals("/fhir/Condition", request.getURI().getPath()))
        .andExpect(queryParam("patient", "Patient/p-1"))
        .andExpect(queryParam("clinical-status", "active"))
        .andExpect(queryParam("verification-status", "confirmed"))
        .andRespond(withSuccess(
            "{\"resourceType\":\"Bundle\",\"type\":\"searchset\",\"entry\":[]}",
            MediaType.parseMediaType("application/fhir+json")));

    service.search("search_conditions", request(
        "{\"patientId\":\"p-1\",\"clinicalStatus\":\"active\","
            + "\"verificationStatus\":\"confirmed\"}"));

    server.verify();
  }

  @Test
  void searchesMedicationAdministrationsByEffectiveTime() {
    server.expect(request ->
            assertEquals("/fhir/MedicationAdministration", request.getURI().getPath()))
        .andExpect(queryParam("subject", "Patient/p-1"))
        .andExpect(queryParam("effective-time", "ge2024-01-01", "le2024-01-31"))
        .andExpect(queryParam("medication", "rxnorm%7C860975"))
        .andRespond(withSuccess(
            "{\"resourceType\":\"Bundle\",\"type\":\"searchset\",\"entry\":[]}",
            MediaType.parseMediaType("application/fhir+json")));

    service.search("search_medicationadministrations", request(
        "{\"patientId\":\"p-1\",\"dateFrom\":\"2024-01-01\",\"dateTo\":\"2024-01-31\","
            + "\"code\":\"rxnorm|860975\"}"));

    server.verify();
  }

  @Test
  void searchesGoalsByTargetDateAndLifecycleStatus() {
    server.expect(request -> assertEquals("/fhir/Goal", request.getURI().getPath()))
        .andExpect(queryParam("patient", "Patient/p-1"))
        .andExpect(queryParam("target-date", "ge2024-01-01", "le2024-12-31"))
        .andExpect(queryParam("lifecycle-status", "active"))
        .andRespond(withSuccess(
            "{\"resourceType\":\"Bundle\",\"type\":\"searchset\",\"entry\":[]}",
            MediaType.parseMediaType("application/fhir+json")));

    service.search("search_goals", request(
        "{\"patientId\":\"p-1\",\"dateFrom\":\"2024-01-01\",\"dateTo\":\"2024-12-31\","
            + "\"status\":\"active\"}"));

    server.verify();
  }

  @Test
  void rejectsFiltersNotSupportedForTheSelectedResource() {
    ResponseStatusException exception = assertThrows(
        ResponseStatusException.class,
        () -> service.search("search_careplans", request(
            "{\"patientId\":\"p-1\",\"code\":\"123\"}")));

    assertEquals(400, exception.getStatusCode().value());
    server.verify();
  }

  @Test
  void rejectsWritesWhenDisabled() throws Exception {
    var resource = new ObjectMapper().readTree(
        "{\"resourceType\":\"Observation\",\"status\":\"final\",\"code\":{\"text\":\"x\"},"
            + "\"subject\":{\"reference\":\"Patient/p-1\"}}");
    ResponseStatusException exception = assertThrows(
        ResponseStatusException.class,
        () -> service.create(
            "create_observation",
            request("{\"patientId\":\"p-1\",\"resource\":"
                + "{\"resourceType\":\"Observation\",\"status\":\"final\","
                + "\"code\":{\"text\":\"x\"},"
                + "\"subject\":{\"reference\":\"Patient/p-1\"}}}")));

    assertEquals(403, exception.getStatusCode().value());
    server.verify();
  }

  private static FhirToolRequest request(String json) {
    try {
      return new ObjectMapper().readValue(json, FhirToolRequest.class);
    } catch (Exception exception) {
      throw new AssertionError("Invalid test request JSON", exception);
    }
  }
}
