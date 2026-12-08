package pl.hospital.benchmark.dto;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record FhirToolRequest(
    @Pattern(regexp = "[A-Za-z0-9.-]{1,64}") String patientId,
    @Size(max = 100) String name,
    @Pattern(regexp = "male|female|other|unknown") String gender,
    @Pattern(regexp = "\\d{4}-\\d{2}-\\d{2}") String birthdate,
    @Pattern(regexp = "\\d{4}-\\d{2}-\\d{2}") String dateFrom,
    @Pattern(regexp = "\\d{4}-\\d{2}-\\d{2}") String dateTo,
    @Size(max = 100) String category,
    @Size(max = 200) String code,
    @Size(max = 40) String status,
    @Size(max = 40) String clinicalStatus,
    @Size(max = 40) String verificationStatus,
    @Size(max = 40) String intent,
    @Size(max = 100) String encounterClass,
    @Size(max = 200) String typeCode,
    @Pattern(regexp = "date_asc|date_desc") String sort,
    @Min(1) @Max(100) Integer count,
    JsonNode resource) {}
