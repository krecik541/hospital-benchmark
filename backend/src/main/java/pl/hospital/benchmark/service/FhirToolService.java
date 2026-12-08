package pl.hospital.benchmark.service;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.server.ResponseStatusException;
import pl.hospital.benchmark.dto.FhirToolRequest;

@Service
public class FhirToolService {
  private record SearchDefinition(
      String resourceType,
      String patientParameter,
      String dateParameter,
      String statusParameter,
      String codeParameter,
      String categoryParameter,
      String clinicalStatusParameter,
      String verificationStatusParameter,
      String intentParameter,
      String encounterClassParameter,
      String typeCodeParameter) {}

  private static final Map<String, SearchDefinition> SEARCH_TOOLS = Map.ofEntries(
      Map.entry("search_patients", new SearchDefinition(
          "Patient", null, null, null, null, null, null, null, null, null, null)),
      Map.entry("search_encounters", new SearchDefinition(
          "Encounter", "patient", "date", "status", null, null, null, null, null, "class", "type")),
      Map.entry("search_conditions", new SearchDefinition(
          "Condition", "patient", "onset-date", "clinical-status", "code", null,
          "clinical-status", "verification-status", null, null, null)),
      Map.entry("search_observations", new SearchDefinition(
          "Observation", "patient", "date", "status", "code", "category",
          null, null, null, null, null)),
      Map.entry("search_medicationrequests", new SearchDefinition(
          "MedicationRequest", "subject", "authoredon", "status", "medication", "category",
          null, null, "intent", null, null)),
      Map.entry("search_procedures", new SearchDefinition(
          "Procedure", "patient", "date", "status", "code", "category",
          null, null, null, null, null)),
      Map.entry("search_diagnosticreports", new SearchDefinition(
          "DiagnosticReport", "subject", "date", "status", "code", "category",
          null, null, null, null, null)),
      Map.entry("search_documentreferences", new SearchDefinition(
          "DocumentReference", "subject", "date", "status", null, "category",
          null, null, null, null, "type")),
      Map.entry("search_allergyintolerances", new SearchDefinition(
          "AllergyIntolerance", "patient", "date", "clinical-status", "code", null,
          "clinical-status", "verification-status", null, null, null)),
      Map.entry("search_careplans", new SearchDefinition(
          "CarePlan", "patient", "date", "status", null, "category",
          null, null, null, null, null)),
      Map.entry("search_medicationadministrations", new SearchDefinition(
          "MedicationAdministration", "subject", "effective-time", "status", "medication", null,
          null, null, null, null, null)),
      Map.entry("search_goals", new SearchDefinition(
          "Goal", "patient", "target-date", "lifecycle-status", null, "category",
          null, null, null, null, null)));

  private static final Map<String, String> CREATE_TOOLS = Map.of(
      "create_observation", "Observation",
      "create_medicationrequest", "MedicationRequest",
      "create_servicerequest", "ServiceRequest");

  private final RestClient fhirClient;
  private final boolean writesEnabled;
  private final Set<String> allowedPatientIds;

  public FhirToolService(RestClient fhirClient,
      @Value("${agent.fhir-writes-enabled:false}") boolean writesEnabled,
      @Value("${agent.allowed-patient-ids:}") String allowedPatientIds) {
    this.fhirClient = fhirClient;
    this.writesEnabled = writesEnabled;
    this.allowedPatientIds = Arrays.stream(allowedPatientIds.split(","))
        .map(String::trim)
        .filter(value -> !value.isEmpty())
        .collect(Collectors.toUnmodifiableSet());
    if (this.allowedPatientIds.size() > 500
        || this.allowedPatientIds.stream().anyMatch(id -> !id.matches("[A-Za-z0-9.-]{1,64}"))) {
      throw new IllegalArgumentException(
          "AGENT_ALLOWED_PATIENT_IDS must contain at most 500 valid FHIR logical IDs");
    }
  }

  public Map<String, Object> listTools() {
    Map<String, Object> result = new LinkedHashMap<>();
    SEARCH_TOOLS.forEach((name, definition) -> result.put(name, Map.of(
        "operation", "search",
        "resourceType", definition.resourceType(),
        "patientScoped", definition.patientParameter() != null)));
    CREATE_TOOLS.forEach((name, resourceType) -> result.put(name, Map.of(
        "operation", "create",
        "resourceType", resourceType,
        "enabled", writesEnabled)));
    return Map.copyOf(result);
  }

  public JsonNode search(String toolName, FhirToolRequest request) {
    SearchDefinition definition = SEARCH_TOOLS.get(toolName);
    if (definition == null) {
      throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Unknown FHIR search tool");
    }

    Map<String, List<String>> parameters = new LinkedHashMap<>();
    if (definition.patientParameter() == null) {
      addPatientSearchParameters(parameters, request);
    } else {
      if (request.name() != null || request.gender() != null || request.birthdate() != null) {
        throw new ResponseStatusException(
            HttpStatus.BAD_REQUEST, "Demographic filters are only supported for Patient search");
      }
      requirePatientId(request.patientId());
      addIfPresent(
          parameters, definition.patientParameter(), "Patient/" + request.patientId());
    }

    if (request.code() != null && definition.codeParameter() == null) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "Code filtering is not supported for this resource");
    }
    if (request.status() != null && request.clinicalStatus() != null
        && definition.statusParameter() != null
        && definition.statusParameter().equals(definition.clinicalStatusParameter())) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "Use either status or clinicalStatus, not both");
    }
    addIfPresent(parameters, definition.codeParameter(), request.code());
    addIfPresent(parameters, definition.statusParameter(), request.status());
    addIfPresent(parameters, definition.clinicalStatusParameter(), request.clinicalStatus());
    addIfPresent(
        parameters, definition.verificationStatusParameter(), request.verificationStatus());
    addIfPresent(parameters, definition.intentParameter(), request.intent());
    addIfPresent(parameters, definition.encounterClassParameter(), request.encounterClass());
    addIfPresent(parameters, definition.typeCodeParameter(), request.typeCode());
    if (request.category() != null && definition.categoryParameter() == null) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "Category filtering is not supported for this resource");
    }
    addIfPresent(parameters, definition.categoryParameter(), request.category());
    rejectUnsupportedFilter(request.clinicalStatus(), definition.clinicalStatusParameter(),
        "Clinical status");
    rejectUnsupportedFilter(request.verificationStatus(), definition.verificationStatusParameter(),
        "Verification status");
    rejectUnsupportedFilter(request.intent(), definition.intentParameter(), "Intent");
    rejectUnsupportedFilter(request.encounterClass(), definition.encounterClassParameter(),
        "Encounter class");
    rejectUnsupportedFilter(request.typeCode(), definition.typeCodeParameter(), "Type code");
    if (request.dateFrom() != null || request.dateTo() != null) {
      if (definition.dateParameter() == null) {
        throw new ResponseStatusException(
            HttpStatus.BAD_REQUEST, "Date filtering is not supported for this resource");
      }
      if (request.dateFrom() != null) {
        addIfPresent(parameters, definition.dateParameter(), "ge" + parseDate(request.dateFrom()));
      }
      if (request.dateTo() != null) {
        addIfPresent(parameters, definition.dateParameter(), "le" + parseDate(request.dateTo()));
      }
      if (request.dateFrom() != null && request.dateTo() != null
          && parseDate(request.dateFrom()).isAfter(parseDate(request.dateTo()))) {
        throw new ResponseStatusException(
            HttpStatus.BAD_REQUEST, "dateFrom must not be after dateTo");
      }
    }
    if (request.sort() != null) {
      if (definition.dateParameter() == null) {
        throw new ResponseStatusException(
            HttpStatus.BAD_REQUEST, "Date sorting is not supported for this resource");
      }
      String sortParameter = request.sort().equals("date_desc")
          ? "-" + definition.dateParameter()
          : definition.dateParameter();
      addIfPresent(parameters, "_sort", sortParameter);
    }
    addIfPresent(
        parameters, "_count", String.valueOf(request.count() == null ? 20 : request.count()));

    try {
      JsonNode response = fhirClient.get()
          .uri(uriBuilder -> {
            uriBuilder.path("/" + definition.resourceType());
            parameters.forEach((key, values) ->
                values.forEach(value -> uriBuilder.queryParam(key, value)));
            return uriBuilder.build();
          })
          .accept(MediaType.parseMediaType("application/fhir+json"))
          .retrieve()
          .body(JsonNode.class);
      if (response == null || !"Bundle".equals(response.path("resourceType").asText())) {
        throw new ResponseStatusException(
            HttpStatus.BAD_GATEWAY, "FHIR search returned an invalid response");
      }
      return response;
    } catch (RestClientResponseException exception) {
      throw new ResponseStatusException(
          HttpStatus.BAD_GATEWAY, "FHIR search failed with HTTP " + exception.getStatusCode().value(),
          exception);
    } catch (RestClientException exception) {
      throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "FHIR search could not reach HAPI",
          exception);
    }
  }

  public JsonNode create(String toolName, FhirToolRequest request) {
    String resourceType = CREATE_TOOLS.get(toolName);
    if (resourceType == null) {
      throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Unknown FHIR create tool");
    }
    if (!writesEnabled) {
      throw new ResponseStatusException(HttpStatus.FORBIDDEN, "FHIR write tools are disabled");
    }
    requirePatientId(request.patientId());
    JsonNode resource = request.resource();
    if (resource == null || !resourceType.equals(resource.path("resourceType").asText())) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Resource type does not match tool");
    }
    String subjectReference = resource.path("subject").path("reference").asText();
    if (!subjectReference.equals("Patient/" + request.patientId())) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "Resource subject must match patientId");
    }
    validateCreateResource(resourceType, resource);

    try {
      JsonNode response = fhirClient.post()
          .uri("/" + resourceType)
          .contentType(MediaType.parseMediaType("application/fhir+json"))
          .accept(MediaType.parseMediaType("application/fhir+json"))
          .body(resource)
          .retrieve()
          .body(JsonNode.class);
      if (response == null || !resourceType.equals(response.path("resourceType").asText())) {
        throw new ResponseStatusException(
            HttpStatus.BAD_GATEWAY, "FHIR create returned an invalid response");
      }
      return response;
    } catch (RestClientResponseException exception) {
      throw new ResponseStatusException(
          HttpStatus.BAD_GATEWAY, "FHIR create failed with HTTP " + exception.getStatusCode().value(),
          exception);
    } catch (RestClientException exception) {
      throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "FHIR create could not reach HAPI",
          exception);
    }
  }

  private void addPatientSearchParameters(
      Map<String, List<String>> parameters, FhirToolRequest request) {
    if (request.code() != null || request.status() != null || request.category() != null
        || request.dateFrom() != null || request.dateTo() != null
        || request.clinicalStatus() != null || request.verificationStatus() != null
        || request.intent() != null || request.encounterClass() != null
        || request.typeCode() != null || request.sort() != null) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "Unsupported filter for Patient search");
    }
    Set<String> allowedIds = getConfiguredPatientIds();
    if (request.patientId() != null) {
      requirePatientId(request.patientId());
      addIfPresent(parameters, "_id", request.patientId());
    } else {
      addIfPresent(parameters, "_id", String.join(",", allowedIds.stream().sorted().toList()));
    }
    addIfPresent(parameters, "name", request.name());
    addIfPresent(parameters, "gender", request.gender());
    addIfPresent(parameters, "birthdate", request.birthdate());
  }

  private static void addIfPresent(
      Map<String, List<String>> parameters, String name, String value) {
    if (name != null && value != null && !value.isBlank()) {
      parameters.computeIfAbsent(name, ignored -> new ArrayList<>()).add(value);
    }
  }

  private static void rejectUnsupportedFilter(
      String value, String parameter, String filterName) {
    if (value != null && parameter == null) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, filterName + " filtering is not supported for this resource");
    }
  }

  private static LocalDate parseDate(String value) {
    try {
      return LocalDate.parse(value);
    } catch (java.time.DateTimeException exception) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid ISO date", exception);
    }
  }

  private void requirePatientId(String patientId) {
    if (allowedPatientIds.isEmpty()) {
      throw new ResponseStatusException(
          HttpStatus.SERVICE_UNAVAILABLE, "No agent patient scope is configured");
    }
    if (patientId == null || patientId.isBlank()) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "patientId is required for this tool");
    }
    if (!allowedPatientIds.contains(patientId)) {
      throw new ResponseStatusException(
          HttpStatus.FORBIDDEN, "Patient is outside the configured agent scope");
    }
  }

  private Set<String> getConfiguredPatientIds() {
    if (allowedPatientIds.isEmpty()) {
      throw new ResponseStatusException(
          HttpStatus.SERVICE_UNAVAILABLE, "No agent patient scope is configured");
    }
    return allowedPatientIds;
  }

  private static void validateCreateResource(String resourceType, JsonNode resource) {
    if (!resource.hasNonNull("status") || !resource.hasNonNull("code")) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "Resource must include status and code");
    }
    if (("MedicationRequest".equals(resourceType) || "ServiceRequest".equals(resourceType))
        && !resource.hasNonNull("intent")) {
      throw new ResponseStatusException(
          HttpStatus.BAD_REQUEST, "MedicationRequest and ServiceRequest require intent");
    }
  }
}
