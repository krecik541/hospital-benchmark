package pl.hospital.benchmark.controller;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.Valid;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import pl.hospital.benchmark.dto.FhirToolRequest;
import pl.hospital.benchmark.service.FhirToolService;

@RestController
@RequestMapping("/tools")
public class FhirToolController {
  private final FhirToolService fhirToolService;
  private final String apiKey;

  public FhirToolController(
      FhirToolService fhirToolService,
      @Value("${agent.api-key:}") String apiKey) {
    this.fhirToolService = fhirToolService;
    this.apiKey = apiKey;
  }

  @GetMapping
  public Map<String, Object> listTools(
      @RequestHeader(name = "X-Agent-Api-Key", required = false) String providedKey) {
    authorize(providedKey);
    return fhirToolService.listTools();
  }

  @PostMapping("/{toolName}")
  public JsonNode invoke(
      @PathVariable String toolName,
      @Valid @RequestBody FhirToolRequest request,
      @RequestHeader(name = "X-Agent-Api-Key", required = false) String providedKey) {
    authorize(providedKey);
    if (toolName.startsWith("search_")) {
      return fhirToolService.search(toolName, request);
    }
    if (toolName.startsWith("create_")) {
      return fhirToolService.create(toolName, request);
    }
    throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Unknown FHIR tool");
  }

  private void authorize(String providedKey) {
    if (apiKey.isBlank()) {
      throw new ResponseStatusException(
          HttpStatus.SERVICE_UNAVAILABLE, "Agent API key is not configured");
    }
    if (providedKey == null || !MessageDigest.isEqual(
        apiKey.getBytes(StandardCharsets.UTF_8),
        providedKey.getBytes(StandardCharsets.UTF_8))) {
      throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Invalid agent API key");
    }
  }
}
