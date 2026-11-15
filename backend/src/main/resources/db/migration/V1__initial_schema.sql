
CREATE SCHEMA IF NOT EXISTS benchmark;

-- 1. Zbiory danych, np. eksport Synthea
CREATE TABLE benchmark.datasets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(150) NOT NULL,
    description     TEXT,
    source          VARCHAR(50) NOT NULL DEFAULT 'Synthea',
    fhir_version    VARCHAR(10) NOT NULL DEFAULT 'R4',
    status          VARCHAR(20) NOT NULL DEFAULT 'CREATED'
                    CHECK (status IN ('CREATED', 'IMPORTED', 'VALIDATED', 'ARCHIVED')),
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Pacjenci należący do zbioru danych.
-- fhir_patient_id to logical FHIR id, NIE wewnętrzny PID HAPI.
CREATE TABLE benchmark.dataset_patients (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id          UUID NOT NULL REFERENCES benchmark.datasets(id) ON DELETE CASCADE,
    fhir_patient_id     VARCHAR(255) NOT NULL,
    external_patient_id VARCHAR(255),
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, fhir_patient_id)
);

-- 3. Scenariusze kliniczne / zadaniowe
CREATE TABLE benchmark.scenarios (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id      UUID REFERENCES benchmark.datasets(id),
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    category        VARCHAR(100),
    difficulty      VARCHAR(20) CHECK (
                        difficulty IN ('EASY', 'MEDIUM', 'HARD', 'EXPERT')
                    ),
    patient_ref     VARCHAR(255),
    initial_state   JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4. Zadania wykonywane przez agenta
CREATE TABLE benchmark.benchmark_tasks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scenario_id     UUID NOT NULL REFERENCES benchmark.scenarios(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    instructions    TEXT NOT NULL,
    task_type       VARCHAR(80) NOT NULL,
    expected_output JSONB NOT NULL DEFAULT '{}'::jsonb,
    constraints     JSONB NOT NULL DEFAULT '{}'::jsonb,
    timeout_seconds INTEGER NOT NULL DEFAULT 300,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 5. Oczekiwane wyniki. Tabela dostępna tylko dla ewaluatora.
CREATE TABLE benchmark.ground_truth (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id         UUID NOT NULL REFERENCES benchmark.benchmark_tasks(id) ON DELETE CASCADE,
    metric_key      VARCHAR(100) NOT NULL,
    expected_value  JSONB NOT NULL,
    weight          NUMERIC(8,4) NOT NULL DEFAULT 1.0,
    scoring_config  JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (task_id, metric_key)
);

-- 6. Konfiguracje agentów
CREATE TABLE benchmark.agents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(150) NOT NULL,
    provider        VARCHAR(100),
    model_name      VARCHAR(150),
    model_version   VARCHAR(100),
    system_prompt   TEXT,
    tool_config     JSONB NOT NULL DEFAULT '{}'::jsonb,
    parameters      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 7. Wykonania zadań przez agentów
CREATE TABLE benchmark.executions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id             UUID NOT NULL REFERENCES benchmark.benchmark_tasks(id),
    agent_id            UUID NOT NULL REFERENCES benchmark.agents(id),
    status              VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN (
                            'PENDING', 'RUNNING', 'COMPLETED',
                            'FAILED', 'TIMEOUT', 'CANCELLED'
                        )),
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ,
    duration_ms         BIGINT,
    input_context       JSONB NOT NULL DEFAULT '{}'::jsonb,
    final_output        JSONB,
    error_message       TEXT,
    random_seed         BIGINT,
    environment_version VARCHAR(100),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 8. Wywołania narzędzi przez agenta
CREATE TABLE benchmark.tool_calls (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    execution_id    UUID NOT NULL REFERENCES benchmark.executions(id) ON DELETE CASCADE,
    sequence_no     INTEGER NOT NULL,
    tool_name       VARCHAR(150) NOT NULL,
    arguments       JSONB NOT NULL DEFAULT '{}'::jsonb,
    result          JSONB,
    status          VARCHAR(20) NOT NULL DEFAULT 'SUCCESS'
                    CHECK (status IN ('SUCCESS', 'ERROR', 'TIMEOUT')),
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ,
    duration_ms     BIGINT,
    error_message   TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (execution_id, sequence_no)
);

-- 9. Wyniki ewaluacji
CREATE TABLE benchmark.evaluations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    execution_id    UUID NOT NULL REFERENCES benchmark.executions(id) ON DELETE CASCADE,
    task_id         UUID NOT NULL REFERENCES benchmark.benchmark_tasks(id),
    metric_key      VARCHAR(100) NOT NULL,
    score           NUMERIC(12,6),
    max_score       NUMERIC(12,6),
    passed          BOOLEAN,
    details         JSONB NOT NULL DEFAULT '{}'::jsonb,
    evaluator       VARCHAR(100) NOT NULL DEFAULT 'SYSTEM',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (execution_id, metric_key)
);

-- 10. Rejestr resetów / odtwarzania stanu środowiska.
-- Przydatny przy sekwencyjnym uruchamianiu agentów na jednej instancji HAPI.
CREATE TABLE benchmark.environment_resets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    execution_id    UUID REFERENCES benchmark.executions(id),
    dataset_id      UUID NOT NULL REFERENCES benchmark.datasets(id),
    patient_ref     VARCHAR(255),
    reset_method    VARCHAR(50) NOT NULL,
    status          VARCHAR(20) NOT NULL,
    details         JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ
);

-- Indeksy
CREATE INDEX idx_dataset_patients_dataset
    ON benchmark.dataset_patients(dataset_id);

CREATE INDEX idx_scenarios_dataset
    ON benchmark.scenarios(dataset_id);

CREATE INDEX idx_tasks_scenario
    ON benchmark.benchmark_tasks(scenario_id);

CREATE INDEX idx_executions_task
    ON benchmark.executions(task_id);

CREATE INDEX idx_executions_agent
    ON benchmark.executions(agent_id);

CREATE INDEX idx_executions_status
    ON benchmark.executions(status);

CREATE INDEX idx_tool_calls_execution
    ON benchmark.tool_calls(execution_id, sequence_no);

CREATE INDEX idx_evaluations_execution
    ON benchmark.evaluations(execution_id);

CREATE INDEX idx_resets_dataset
    ON benchmark.environment_resets(dataset_id);
