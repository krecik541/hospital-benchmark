package pl.hospital.benchmark.controller;

import jakarta.validation.Valid;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import pl.hospital.benchmark.dto.DatasetDto;
import pl.hospital.benchmark.service.DatasetService;

@RestController
@RequestMapping("/datasets")
public class DatasetController {
  private final DatasetService datasetService;

  public DatasetController(DatasetService datasetService) {
    this.datasetService = datasetService;
  }

  @PostMapping
  public Map<String, UUID> register(@Valid @RequestBody DatasetDto dataset) {
    try {
      return Map.of("id", datasetService.register(dataset));
    } catch (RuntimeException exception) {
      throw new ResponseStatusException(
          HttpStatus.INTERNAL_SERVER_ERROR, "Dataset registration failed", exception);
    }
  }
}
