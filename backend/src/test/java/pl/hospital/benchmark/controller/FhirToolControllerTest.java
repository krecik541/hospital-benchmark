package pl.hospital.benchmark.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.web.server.ResponseStatusException;
import pl.hospital.benchmark.service.FhirToolService;

class FhirToolControllerTest {
  @Test
  void requiresConfiguredApiKeyBeforeListingTools() {
    FhirToolController controller = new FhirToolController(mock(FhirToolService.class), "secret");

    ResponseStatusException exception = assertThrows(
        ResponseStatusException.class, () -> controller.listTools("wrong"));

    assertEquals(401, exception.getStatusCode().value());
  }

  @Test
  void refusesToolRequestsWhenApiKeyIsNotConfigured() {
    FhirToolController controller = new FhirToolController(mock(FhirToolService.class), "");

    ResponseStatusException exception = assertThrows(
        ResponseStatusException.class, () -> controller.listTools(null));

    assertEquals(503, exception.getStatusCode().value());
  }

  @Test
  void returnsToolCatalogueForValidApiKey() {
    FhirToolService service = mock(FhirToolService.class);
    when(service.listTools()).thenReturn(Map.of("search_patients", Map.of("operation", "search")));
    FhirToolController controller = new FhirToolController(service, "secret");

    Map<String, Object> tools = controller.listTools("secret");

    assertEquals(true, tools.containsKey("search_patients"));
  }
}
