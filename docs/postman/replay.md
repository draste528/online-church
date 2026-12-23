# PostgreSQL 16 HTTP replay

Collection from 0a23ec8, integration tree 3d55bda, FastAPI TestClient with PostgreSQL 16.
On e6e926e the original Compose init omitted 04_user_sessions_schema.sql, leaving API-073 and API-075
without analytics_user_sessions (500). Apply that migration before testing existing volumes.
API-060 used demo mode. All 47 HTTP statuses matched. Postman JavaScript assertions were not executed.

| Case | Expected | Actual |
|---|---|---|
| API-001 | 200 | 200 |
| API-002 | 200 | 200 |
| API-003 | 200 | 200 |
| API-010 | 200 | 200 |
| API-011 | 200 | 200 |
| API-012 | 200 | 200 |
| API-013 | 200 | 200 |
| API-014 | 200 | 200 |
| API-015 | 422 | 422 |
| API-016 | 422 | 422 |
| API-017 | 200 | 200 |
| API-018 | 200 | 200 |
| API-019 | 404 | 404 |
| API-020 | 422 | 422 |
| API-030 | 201 | 201 |
| API-031 | 201 | 201 |
| API-032 | 404 | 404 |
| API-033 | 409 | 409 |
| API-034 | 409 | 409 |
| API-035 | 422 | 422 |
| API-036 | 422 | 422 |
| API-037 | 422 | 422 |
| API-038 | 422 | 422 |
| API-040 | 201 | 201 |
| API-041 | 201 | 201 |
| API-042 | 201 | 201 |
| API-043 | 201 | 201 |
| API-044 | 422 | 422 |
| API-045 | 422 | 422 |
| API-046 | 422 | 422 |
| API-047 | 422 | 422 |
| API-048 | 422 | 422 |
| API-049 | 422 | 422 |
| API-050 | 422 | 422 |
| API-051 | 422 | 422 |
| API-052 | 422 | 422 |
| API-053 | 422 | 422 |
| API-060 | 200 | 200 |
| API-061 | 422 | 422 |
| API-062 | 422 | 422 |
| API-063 | 422 | 422 |
| API-070 | 200 | 200 |
| API-071 | 200 | 200 |
| API-072 | 422 | 422 |
| API-073 | 201 | 201 |
| API-074 | 422 | 422 |
| API-075 | 200 | 200 |
