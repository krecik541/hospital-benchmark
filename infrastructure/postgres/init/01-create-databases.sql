\set hapi_password `printf %s "$HAPI_DB_PASSWORD"`
\set benchmark_password `printf %s "$BENCHMARK_DB_PASSWORD"`

CREATE USER hapi_user WITH PASSWORD :'hapi_password';
CREATE USER benchmark_user WITH PASSWORD :'benchmark_password';

CREATE DATABASE hospital_fhir OWNER hapi_user;
CREATE DATABASE hospital_benchmark OWNER benchmark_user;

\connect hospital_fhir
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO hapi_user;

\connect hospital_benchmark
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO benchmark_user;
