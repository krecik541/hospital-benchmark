CREATE TABLE dataset (
    id UUID PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    source VARCHAR(100) NOT NULL,
    fhir_version VARCHAR(20) NOT NULL,
    patient_count INTEGER NOT NULL CHECK (patient_count >= 0),
    imported_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX idx_dataset_imported_at ON dataset (imported_at DESC);

CREATE TABLE benchmark_task (
    id UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES dataset(id),
    task_type VARCHAR(80) NOT NULL,
    prompt TEXT NOT NULL,
    expected_result JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_benchmark_task_dataset_id ON benchmark_task (dataset_id);
