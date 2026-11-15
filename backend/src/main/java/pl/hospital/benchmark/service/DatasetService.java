package pl.hospital.benchmark.service;

import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import pl.hospital.benchmark.dto.DatasetDto;

@Service
public class DatasetService {
  private final JdbcTemplate jdbcTemplate;

  public DatasetService(JdbcTemplate jdbcTemplate) {
    this.jdbcTemplate = jdbcTemplate;
  }

  public UUID register(DatasetDto dataset) {
    UUID id = UUID.randomUUID();
    String metadata = dataset.metadata() == null ? "{}" : dataset.metadata();
    jdbcTemplate.update(
        "INSERT INTO dataset (id, name, source, fhir_version, patient_count, metadata) "
            + "VALUES (?, ?, ?, ?, ?, ?::jsonb)",
        id, dataset.name(), dataset.source(), dataset.fhirVersion(), dataset.patientCount(),
        metadata);
    return id;
  }
}
