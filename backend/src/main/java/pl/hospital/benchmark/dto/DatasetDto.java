package pl.hospital.benchmark.dto;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;

public record DatasetDto(
    @NotBlank String name,
    @NotBlank String source,
    @NotBlank String fhirVersion,
    @Min(0) int patientCount,
    String metadata) {}
