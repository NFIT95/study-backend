# Study Backend API

An asynchronous Python backend engineering study built to explore and practice production-grade patterns across **FastAPI**, **SQLAlchemy 2.0 (Core + `psycopg` v3)**, **Redis**, **PostgreSQL 16**, **Pydantic v2**, and containerized **TLS/mTLS** service security.

Modeled around a **commodity trading and logistics OLTP domain** (products, counterparties, carriers, locations, trades, shipments, and deliveries), the repository demonstrates end-to-end API design—including OAuth2/JWT authentication, read-through caching with dependency-aware invalidation, cursor-based pagination, Server-Sent Events (SSE) streaming, distributed rate limiting, structured JSON logging with correlation IDs, and split unit/integration test suites.

Coded with the help of Gemini Neon, Gemini Hydrogen, via Google Antigravity IDE.
Back-end engineering ideas include Udemy courses https://shorturl.at/FmYgW and https://shorturl.at/ZfbzT and book https://shorturl.at/0MDWu.

---

## Table of Contents

- [Project Structure](#project-structure)
- [Architecture & Request Flow](#architecture--request-flow)
- [Service & Transport Security (TLS / mTLS / RBAC)](#service--transport-security-tls--mtls--rbac)
- [Database Schema (ERD)](#database-schema-erd)
- [API Endpoints Overview](#api-endpoints-overview)
- [Tooling & Tech Stack](#tooling--tech-stack)
- [Testing Strategy](#testing-strategy)
- [Getting Started](#getting-started)
- [Design Trade-offs & Study Notes](#design-trade-offs--study-notes)
- [Potential Next Steps To Explore](#potential-next-steps-to-explore)

---

## Project Structure

```text
.
├── alembic/                              # Alembic async migration environment & revisions
│   ├── env.py                            # Online/offline async migration runner (partition-aware)
│   └── versions/                         # Versioned PostgreSQL schema & partition migrations
├── certs/                                # Local CA, PostgreSQL, and Redis mTLS certificates
├── data/                                 # Seed CSV files loaded idempotently by DatabaseSeeder
├── scripts/
│   └── init_roles_postgres_db.sh         # Bootstraps oltp schema, NOLOGIN groups, and least-privilege roles
├── src/
│   └── study_backend/
│       ├── main.py                       # FastAPI app factory, middleware stack, exception handlers, health probes
│       ├── settings.py                   # Pydantic Settings (DB, Redis URLs/mTLS paths, JWT, DB_ECHO)
│       ├── dependencies.py               # App lifespan (DB/Redis startup & teardown), rate limiter, DB/Redis DI
│       ├── logger.py                     # dictConfig JSON logging setup & CorrelationIdFilter
│       ├── middleware.py                 # CorrelationIdMiddleware (X-Correlation-ID + ContextVar)
│       ├── exceptions.py                 # Domain exception hierarchy
│       ├── exception_handlers.py         # Reusable correlation-aware JSON exception handler factory
│       ├── policies.py                   # Tenacity retry policy for transient DB OperationalErrors
│       ├── utils.py                      # Async PostgreSQL and Redis readiness health-check helpers
│       ├── database/
│       │   ├── engine.py                 # Async SQLAlchemy engine lifecycle manager (DbEngine)
│       │   ├── metadata.py               # Shared SQLAlchemy MetaData instance
│       │   ├── registry.py               # Central model import registry bound to MetaData
│       │   ├── configs.py                # FK-safe CSV load order & type converters for seeding
│       │   ├── seeder.py                 # Idempotent CSV database seeder (ON CONFLICT DO NOTHING)
│       │   ├── auth_models/
│       │   │   └── users.py              # oltp.users table definition
│       │   └── models/
│       │       ├── products.py           # commodities, units_of_measure, products tables
│       │       ├── parties.py            # counterparties, locations tables
│       │       ├── logistics.py          # transport_modes, transport_assets, carriers tables
│       │       └── transactions.py       # RANGE-partitioned trades, shipments, deliveries tables
│       └── routers/
│           └── v1/
│               ├── configs.py            # ALLOWED_TABLES, protected columns, enriched cache dependencies
│               ├── dependencies.py       # QueryService DI & Last-Event-ID header parser
│               ├── queries.py            # QueryMetadataInputsChecker & QueryService (CRUD, joins, SSE)
│               ├── queries_utils.py      # Cache keys, pagination, orjson helpers, SCAN/UNLINK invalidation
│               ├── router_generic.py     # Generic table CRUD & SSE streaming endpoints
│               ├── router_trades.py      # Enriched trades & deliveries query endpoints
│               ├── schemas.py            # Pydantic v2 query/payload schemas & field validators
│               ├── utils.py              # Table allowlist & pagination column validation helpers
│               └── auth/
│                   ├── configs.py        # AUTH_COLUMNS, Argon2 PasswordHash, DUMMY_HASH
│                   ├── dependencies.py   # OAuth2 bearer scheme, JWT decoder, active-user check
│                   ├── queries.py        # AuthQueryService (read-through Redis DB 0 + PostgreSQL)
│                   ├── router.py         # /v1/auth/login and /v1/auth/me endpoints
│                   ├── schemas.py        # Token, TokenData, UserInDB, UserRecord models
│                   └── utils.py          # Password verify/hash, JWT creation, auth cache keys
├── tests/
│   ├── conftest.py                       # Global pytest fixtures (caplog propagation, mock factories)
│   ├── unit/                             # Fast, offline unit tests mirroring src/study_backend/
│   │   ├── conftest.py                   # Autospec mocks for DB, Redis, and SSE streams
│   │   ├── test_db_engine.py
│   │   ├── test_dependencies.py
│   │   ├── test_exception_handlers.py
│   │   ├── test_middleware.py
│   │   ├── test_utils.py
│   │   └── routers/v1/
│   │       ├── test_dependencies.py
│   │       ├── test_queries.py
│   │       ├── test_queries_utils.py
│   │       ├── test_router_generic.py
│   │       ├── test_router_trades.py
│   │       ├── test_utils.py
│   │       └── auth/
│   │           ├── test_dependencies.py
│   │           ├── test_queries.py
│   │           ├── test_router.py
│   │           └── test_utils.py
│   └── integration/                      # Live Docker PostgreSQL + Redis end-to-end tests
│       ├── conftest.py                   # pytest-docker setup, Alembic migration, seeder, httpx client
│       ├── test_auth_e2e_flow.py
│       ├── test_auth_rejection_and_headers.py
│       ├── test_cache_cold_miss_warm_hit.py
│       ├── test_cache_key_isolation.py
│       ├── test_crud_lifecycle.py
│       ├── test_lifespan_and_readiness.py
│       ├── test_migration_schema_parity.py
│       ├── test_redis_db_isolation.py
│       ├── test_sse_cursor_streaming.py
│       └── test_write_after_read.py
├── Dockerfile                            # Python 3.13 + Poetry image running seeder then Uvicorn
├── docker-compose.yml                    # Full stack: db (TLS), redis (mTLS), migrate, backend
├── docker-compose.test.yml               # Override for integration tests (tmpfs PG + ephemeral ports)
├── confs/
│   ├── pg_hba.conf                       # PostgreSQL SSL-only + SCRAM-SHA-256 access rules
│   ├── redis.conf                        # Redis 8 mTLS-only + volatile-lru + ACL configuration
│   └── users.acl                         # Least-privilege Redis ACL definitions
├── pyproject.toml                        # Dependencies, pytest, ruff, pyright, pylint, bandit, alembic config
├── poetry.lock                           # Locked dependency graph
└── .pre-commit-config.yaml               # Local pre-commit hooks (bandit, ruff, pyright, pylint)
```

---

## Architecture & Request Flow

The application consists of three core runtime services orchestrated via Docker Compose—plus a one-shot migration container (`migrate`) that applies Alembic schema migrations before the API server starts.

```mermaid
flowchart TD
    Client["HTTP / SSE Client"] -->|"HTTP/HTTPS + Bearer JWT + X-Correlation-ID"| CorrMW["CorrelationIdMiddleware"]
    CorrMW --> RateMW["SlowAPIMiddleware (Rate Limiter)"]
    RateMW -->|"mTLS (rediss://) · ACL: rate_limiter"| RedisDB2["Redis DB 2 (Rate Limit Counters)"]
    RateMW --> Routers["FastAPI Routers (/health, /v1/auth, /v1/*)"]

    Routers --> AuthDep["Auth Dependencies (JWT Verify + Active User Check)"]
    AuthDep --> AuthSvc["AuthQueryService"]
    AuthSvc -->|"Read-Through Cache (mTLS · ACL: cache_client)"| RedisDB0["Redis DB 0 (Auth Cache)"]
    AuthSvc -->|"Cache Miss · TLS 1.3 · Role: fastapi_app"| PGAuth["PostgreSQL 16 (oltp.users)"]

    Routers --> QuerySvc["QueryService (CRUD · Enriched Joins · SSE Stream)"]
    QuerySvc -->|"Read-Through / SCAN+UNLINK Invalidation (mTLS)"| RedisDB1["Redis DB 1 (Query Cache)"]
    QuerySvc -->|"Cache Miss / Mutations · TLS 1.3 · Tenacity Retries"| PGDomain["PostgreSQL 16 (oltp.* Domain Tables)"]

    Migrate["Migrate Init Container (Alembic)"] -->|"TLS 1.3 · Role: oltp_migrator"| PGDomain
```

### Request / Response Lifecycle

1. **Correlation ID Propagation (`CorrelationIdMiddleware`)**: Reads `X-Correlation-ID` from incoming request headers (or generates a UUID4), binds it to a `ContextVar` (`request_id_context`) so every structured JSON log emitted during the async request includes `correlation_id`, echoes it back on the response header, and resets the context on exit.
2. **Distributed Rate Limiting (`SlowAPIMiddleware` + `slowapi`)**: Enforces global (`1000/day`, `100/minute`) and per-endpoint limits (`5/minute` on login, `30/minute` on writes, `60/minute` on reads; health probes exempt) backed by **Redis DB 2**, with `in_memory_fallback_enabled=True` so transient Redis outages do not block API traffic.
3. **Authentication & Validation**:
   - Protected routes resolve the caller via `get_current_user_token` (JWT signature, `exp`, and `sub` UUID verification) and `get_current_active_user` (read-through lookup in `AuthQueryService`).
   - Query parameters and JSON bodies are validated with **Pydantic v2** schemas (column name regex constraints, duplicate rejection, server-managed column protection), table allowlists (`ALLOWED_TABLES`), and SQLAlchemy `MetaData` validation (`QueryMetadataInputsChecker`).
4. **Read-Through Caching & Database Execution**:
   - Read endpoints check Redis first using deterministic SHA-256 fingerprints of `(table, selected columns, filters, limit, cursor)`.
   - On a cache miss (or Redis error), `QueryService` / `AuthQueryService` executes async SQLAlchemy Core queries against PostgreSQL—wrapped in a `tenacity` exponential-backoff retry policy (`db_retry_policy`) for transient `OperationalError`s—and populates Redis asynchronously.
   - Write operations (`POST`, `PUT`, `DELETE`) execute inside committed transactions with rollback on `IntegrityError` / `DataError` / `StatementError`, then trigger dependency-aware cache invalidation.
5. **Centralized Error Handling**: Domain and database exceptions (`ResourceNotFoundError`, `InvalidQueryError`, `RecordConflictError`, `InvalidRecordDataError`, `RecordNotFoundError`, `SQLAlchemyError`) map to unified JSON responses containing `detail` and `correlation_id`, masking internal SQL details on `500` errors while logging full tracebacks server-side.

### Database & Cache Organization

#### Redis Logical Database Isolation (Soft Dependency)

Redis is treated as a **soft dependency** across the application: the API can start without waiting for Redis to pass its health check (`condition: service_started` in `docker-compose.yml`), `/health/ready` reports `200 OK` with `"status": "degraded"` when only Redis is unreachable, cache clients fail fast with 2-second connect/read timeouts (`socket_connect_timeout=2`, `socket_timeout=2`), and both caching and rate limiting degrade gracefully (falling back to PostgreSQL and in-memory counters, respectively).

A single Redis 8 instance is configured with `databases 4`, `maxmemory 512mb`, `maxmemory-policy volatile-lru`, and persistence disabled (`save ""`, `appendonly no` — pure ephemeral cache/counter store):

| Redis DB | Purpose | ACL User | Key Pattern | TTL / Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **DB 0** | Auth user lookup cache | `cache_client` | `auth:study_backend:v1:auth:users:<sha256[:16]>` | 180s TTL; 2s socket timeouts; JSON via Pydantic; falls back to PostgreSQL on failure |
| **DB 1** | Generic & enriched query cache | `cache_client` | `non_auth:study_backend:v1:records:<table>:<sha256[:16]>` | 180s TTL; 2s socket timeouts; `orjson` serialized; **1 MB payload cap**; invalidated via `SCAN` + `UNLINK` on mutations |
| **DB 2** | SlowAPI rate-limit counters | `rate_limiter` | `study_backend:ratelimiter:*` / `LIMITS:LIMITER/...` | Managed by `limits[async-redis]`; 1s socket timeouts; automatic in-memory fallback |

**Dependency-Aware Cache Invalidation**: Mutating a base table (e.g., `oltp.trades`, `oltp.products`, `oltp.locations`) automatically invalidates both that table's cached reads and any dependent enriched-join cache namespaces defined in `ENRICHED_CACHE_DEPENDENCIES` using non-blocking `SCAN` + `UNLINK`. Redis errors during reads, writes, or invalidations are logged and swallowed so database writes and API availability are never disrupted.

#### PostgreSQL Organization (`oltp` Schema)

- All tables reside in a dedicated `oltp` schema owned by `oltp_migrator` (`PUBLIC` privileges on both database and `public` schema are revoked).
- **Master data tables** (`commodities`, `units_of_measure`, `products`, `counterparties`, `carriers`, `locations`, `transport_modes`, `transport_assets`) store reference entities with `created_at` / `updated_at` timestamps.
- **Transactional event tables** (`trades`, `shipments`, `deliveries`) are append-oriented and use **native PostgreSQL `RANGE` partitioning** (`RANGE (trade_date)`, `RANGE (actual_arrival)`, `RANGE (delivery_date)`) with composite primary/foreign keys. Alembic's `include_object` hook ignores reflected child partitions so autogenerate never drops them.
- **Pagination & Streaming**: Standard list endpoints use keyset cursor pagination on `created_at` (`limit + 1` lookahead to compute `next_cursor`). Streaming endpoints (`/v1/get_records/{table_name}/stream`) stream rows via `AsyncConnection.stream()` over SSE with `Last-Event-ID` resumption and client disconnect detection.

---

## Service & Transport Security (TLS / mTLS / RBAC)

Security is enforced across every service hop rather than treated as an afterthought:

| Traffic Hop | Transport Encryption | Authentication / Identity | Authorization / Scope |
| :--- | :--- | :--- | :--- |
| **Client → FastAPI** | Reverse-proxy TLS in prod; HTTP locally | OAuth2 Password Flow → HS256 Bearer JWT (`sub` = `user_uuid`) | Active-user DB/cache check; `ALLOWED_TABLES` & `PROTECTED_COLUMNS_FOR_INSERT` |
| **Migrate Container → PostgreSQL** | **TLS 1.3** (`sslmode=verify-ca` + CA cert) | `SCRAM-SHA-256` as `oltp_migrator` (`CONNECTION LIMIT 5`) | Schema owner of `oltp` (DDL + migrations only) |
| **FastAPI → PostgreSQL** | **TLS 1.3** (`sslmode=verify-ca` + CA cert) | `SCRAM-SHA-256` as `fastapi_app` (`CONNECTION LIMIT 20`) | Member of `oltp_readwrite` NOLOGIN group (DML & sequences only; **no DDL**) |
| **FastAPI → Redis (DB 0 & 1)** | **mTLS** (`rediss://`, CA + client cert/key) | Redis ACL user `cache_client` | Restricted to `~auth:study_backend:*` & `~non_auth:study_backend:*` and cache commands only |
| **FastAPI → Redis (DB 2)** | **mTLS** (`rediss://`, CA + client cert/key) | Redis ACL user `rate_limiter` | Restricted to rate-limiter key prefixes and counter/script commands only |
| **Docker Healthcheck → Redis** | **mTLS** (`redis-cli --tls` + client cert/key) | Redis ACL user `healthcheck` | Restricted to `+ping` only (zero key access) |

### Key Security Controls

- **PostgreSQL Transport Hardening (`confs/pg_hba.conf` + `docker-compose.yml`)**:
  - `hostnossl all all 0.0.0.0/0 reject` and `::/0 reject` block all unencrypted TCP connections.
  - `hostssl` mandates TLS with `ssl_min_protocol_version=TLSv1.3` and `scram-sha-256` authentication.
  - `scripts/init_roles_postgres_db.sh` enforces least privilege via `NOLOGIN` role groups (`oltp_readonly`, `oltp_readwrite`) and `ALTER DEFAULT PRIVILEGES FOR ROLE oltp_migrator`.
- **Redis mTLS & ACL Isolation (`confs/redis.conf` + `confs/users.acl`)**:
  - Plaintext port is completely disabled (`port 0`); only `tls-port 6379` is open with mandatory client certificate authentication (`tls-auth-clients yes`).
  - The built-in `default` user is disabled (`user default off`), and every application role is scoped by both command allowlist and keyspace pattern.
- **API & Auth Hardening**:
  - Passwords are hashed with **Argon2** (`pwdlib[argon2]`), and login runs constant-time verification against a precomputed `DUMMY_HASH` when a username does not exist to prevent user-enumeration timing attacks.
  - JWT payloads carry the external `user_uuid` (`sub` claim) instead of internal integer primary keys, and require both `exp` and `sub` claims on decode.
  - `/v1/auth/login` sets `Cache-Control: no-store` and `Pragma: no-cache`; `/v1/auth/me` sets `Cache-Control: private, no-store`.
  - Dynamic table endpoints strictly validate table names against `ALLOWED_TABLES`, reject duplicate or malformed column names (`^[a-z_][a-z0-9_]*$`), and block client writes to server-managed columns (`id`, `created_at`, `updated_at`).

---

## Database Schema (ERD)

The PostgreSQL `oltp` schema is logically separated into **Authentication & Security** and **Non-Auth Domain (Master Data & Partitioned Transactional Events)**.

### 1. Auth Schema (`oltp.users`)

Stores authentication identities independently from domain records. Internal `id` is kept database-local while `user_uuid` serves as the external identifier embedded in JWT `sub` claims.

```mermaid
erDiagram
    USERS {
        int id PK
        uuid user_uuid UK
        string username UK
        string hashed_password
        boolean is_active
        datetime created_at
        datetime updated_at
    }
```

### 2. Non-Auth Domain OLTP Schema

Master data tables (`COMMODITY`, `UNIT_OF_MEASURE`, `PRODUCT`, `COUNTERPARTY`, `CARRIER`, `LOCATION`, `TRANSPORT_MODE`, `TRANSPORT_ASSET`) support three `RANGE`-partitioned transactional event tables (`TRADE`, `SHIPMENT`, `DELIVERY`).

```mermaid
erDiagram
    %% 1. PRODUCT & MEASUREMENT MASTER DATA
    COMMODITY {
        int id PK
        string name UK
        datetime created_at
        datetime updated_at
    }
    UNIT_OF_MEASURE {
        int id PK
        string code UK
        string description
        datetime created_at
        datetime updated_at
    }
    PRODUCT {
        int id PK
        int commodity_id FK
        int default_unit_id FK
        string name
        string grade_code
        string ticker UK
        datetime created_at
        datetime updated_at
    }

    %% 2. PARTIES & LOCATIONS MASTER DATA
    COUNTERPARTY {
        int id PK
        string name UK
        string type
        string status
        datetime created_at
        datetime updated_at
    }
    CARRIER {
        int id PK
        string name UK
        string contact_info
        datetime created_at
        datetime updated_at
    }
    LOCATION {
        int id PK
        string name UK
        string region
        numeric capacity
        datetime created_at
        datetime updated_at
    }

    %% 3. TRANSPORT MASTER DATA
    TRANSPORT_MODE {
        int id PK
        string name UK
        datetime created_at
        datetime updated_at
    }
    TRANSPORT_ASSET {
        int id PK
        int transport_mode_id FK
        string name
        string registration_number UK
        numeric capacity
        jsonb specifications
        datetime created_at
        datetime updated_at
    }

    %% 4. TRANSACTIONAL DATA (RANGE-PARTITIONED EVENTS)
    TRADE {
        int id PK
        date trade_date PK "RANGE partition key"
        int product_id FK
        int counterparty_id FK
        string direction
        numeric quantity
        numeric price_per_unit
        datetime created_at
    }
    SHIPMENT {
        int id PK
        date actual_arrival PK "RANGE partition key"
        int transport_asset_id FK
        int carrier_id FK
        int origin_location_id FK
        int destination_location_id FK
        date estimated_arrival
        datetime created_at
    }
    DELIVERY {
        int id PK
        date delivery_date PK "RANGE partition key"
        int trade_id FK
        date trade_date FK
        int location_id FK
        int shipment_id FK
        date actual_arrival FK
        numeric delivered_quantity
        string status
        datetime created_at
    }

    %% RELATIONSHIPS
    COMMODITY ||--o{ PRODUCT : "contains"
    UNIT_OF_MEASURE ||--o{ PRODUCT : "measures"

    PRODUCT ||--o{ TRADE : "traded in"
    COUNTERPARTY ||--o{ TRADE : "executes"
    TRADE ||--o{ DELIVERY : "fulfilled by"

    TRANSPORT_MODE ||--o{ TRANSPORT_ASSET : "categorizes"
    TRANSPORT_ASSET ||--o{ SHIPMENT : "performs"
    CARRIER ||--o{ SHIPMENT : "operates"
    LOCATION ||--o{ SHIPMENT : "originates at"
    LOCATION ||--o{ SHIPMENT : "destined for"

    SHIPMENT ||--o{ DELIVERY : "transports"
    LOCATION ||--o{ DELIVERY : "delivered to"
```

---

## API Endpoints Overview

| Method | Endpoint | Auth | Rate Limit | Description |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/` | None | Default | Welcome banner confirming server status |
| `GET` | `/health/live` | None | Exempt | Liveness probe (returns `200` while process is alive) |
| `GET` | `/health/ready` | None | Exempt | Readiness probe checking PostgreSQL (5s timeout) and auth/non-auth Redis (2s timeout) concurrently; returns `503` if PostgreSQL is down, or `200` (`"status": "degraded"`) if only Redis is down |
| `POST` | `/v1/auth/login` | OAuth2 Form | `5/minute` | Authenticates user credentials and issues a 60-minute Bearer JWT |
| `GET` | `/v1/auth/me` | Bearer JWT | `60/minute` | Returns the currently authenticated active user profile |
| `GET` | `/v1/get_records/{table_name}` | Bearer JWT | `60/minute` | Dynamic single-table query with column selection, cursor pagination, and Redis caching |
| `GET` | `/v1/get_records/{table_name}/stream` | Bearer JWT | `60/minute` | Server-Sent Events (SSE) stream of table rows with `Last-Event-ID` resumption |
| `POST` | `/v1/create_records/{table_name}` | Bearer JWT | `30/minute` | Batch insert records (`RETURNING`) with uniform-key validation and cache invalidation |
| `PUT` | `/v1/update_records/{table_name}/{record_id}` | Bearer JWT | `30/minute` | Updates a single record by ID, refreshes `updated_at`, and invalidates caches |
| `DELETE` | `/v1/delete_records/{table_name}/{record_id}` | Bearer JWT | `30/minute` | Deletes a single record by ID and invalidates caches |
| `GET` | `/v1/get_trades_records_enriched` | Bearer JWT | `60/minute` | Multi-table join (`trades` + `products` + `counterparties`) with filters, cursor pagination, and caching |
| `GET` | `/v1/get_deliveries_records_enriched` | Bearer JWT | `60/minute` | Multi-table join (`deliveries` + `trades` + `locations` + `shipments`) with filters, cursor pagination, and caching |

---

## Tooling & Tech Stack

### Core Application Stack

| Library / Tool | Role | Why It Was Chosen |
| :--- | :--- | :--- |
| **FastAPI** + **Starlette** + **Uvicorn** | Async ASGI web framework & server | Native async I/O, OpenAPI generation, clean dependency injection, and SSE streaming support |
| **SQLAlchemy 2.0 (Async Core)** + **`psycopg` v3** | Async database access & SQL builder | Explicit SQL control without ORM overhead; native async pooling (`pool_pre_ping`), server-side streaming, and PostgreSQL partitioning support |
| **Alembic** | Database schema migrations | Versioned async migrations bound to `study_backend.database.registry.metadata`, with custom partition-aware `include_object` filtering |
| **Pydantic v2** + **`pydantic-settings`** | Request validation & configuration | High-performance Rust-backed validation (`StringConstraints`, custom `@field_validator`s) and typed `.env` config loading |
| **Redis 8** + **`redis-py` (`redis.asyncio`)** | Distributed cache & rate-limit store | Non-blocking async client with mTLS support, ACL isolation, and `SCAN`/`UNLINK` invalidation |
| **`orjson`** | High-speed JSON serialization | Fast `bytes` serialization for Redis cache payloads and SSE chunks, with custom `Decimal` handling |
| **`slowapi`** + **`limits[async-redis]`** | API rate limiting | Per-route and global throttling backed by Redis DB 2 with automatic in-memory fallback |
| **`pwdlib[argon2]`** + **`pyjwt`** | Password hashing & JWT tokens | Modern Argon2 password hashing and lightweight standards-compliant JWT encoding/verification |
| **`tenacity`** | Transient failure retries | Declarative exponential backoff with jitter (`wait_random_exponential`) on transient SQLAlchemy `OperationalError`s |
| **`python-json-logger`** | Structured logging | Emits machine-parseable JSON logs enriched with `correlation_id` via `CorrelationIdFilter` |

### Testing Tooling

| Library / Tool | Role | Benefit |
| :--- | :--- | :--- |
| **`pytest`** | Test runner & fixture framework | Parametrized test matrices, scoped fixtures, `caplog` log assertions, and strict marker enforcement (`--strict-markers`) |
| **`pytest-asyncio`** | Async test execution (`asyncio_mode = "auto"`) | First-class testing of async FastAPI endpoints, SQLAlchemy coroutines, and async generators |
| **`pytest-xdist`** | Parallel test execution (`-n auto --dist loadscope`) | Distributes test scopes across CPU cores while preserving fixture scope locality |
| **`pytest-docker`** | Ephemeral container orchestration | Spins up real TLS-enabled PostgreSQL and mTLS-enabled Redis containers for integration tests via `docker-compose.test.yml` |
| **`httpx`** (`ASGITransport`) | Async HTTP test client | Exercises the full FastAPI ASGI stack (middleware, routing, auth, exception handlers, SSE) in-process |
| **`pytest-cov`** | Code coverage reporting | Reports line coverage and missing lines across `src/study_backend` |

### Code Quality & Security Tooling

Configured via [pyproject.toml](pyproject.toml) and [.pre-commit-config.yaml](.pre-commit-config.yaml):

- **`ruff`** (formatter + linter with Google docstring convention and import/upgrade/performance rules)
- **`pyright`** (static type checking targeting Python 3.13 on Linux)
- **`pylint`** (code quality and design complexity checks)
- **`bandit`** (static security analysis for Python)
- **`pip-audit`** (dependency vulnerability auditing)
- **`pre-commit`** (automated local git-hook enforcement)

---

## Testing Strategy

The test suite is split into two layers with clear boundaries (configured in `[tool.pytest.ini_options]` inside [pyproject.toml](pyproject.toml)):

### 1. Unit Tests (`tests/unit/`)
- **Completely offline & deterministic**: No Docker, PostgreSQL, or Redis required.
- Uses **spec-enforced mocks** (`unittest.mock.create_autospec` for `AsyncEngine`, `AsyncConnection`, `Redis`, `Request`, and `AuthQueryService`) so tests fail immediately if production interfaces drift.
- Covers `DbEngine` lifecycle, `lifespan` startup/shutdown resilience, health checks, `CorrelationIdMiddleware`, global exception handlers, JWT/Argon2 auth utilities and dependencies, `QueryMetadataInputsChecker`, `QueryService` (pagination, joins, CRUD, SSE streaming, rollback paths), and cache helpers.
- An `autouse` fixture in `tests/conftest.py` temporarily enables `propagate = True` on the `study_backend` logger so `caplog` can verify emitted log levels and messages.

### 2. Integration Tests (`tests/integration/`, `@pytest.mark.integration`)
- Uses **`pytest-docker`** with `docker-compose.yml` + `docker-compose.test.yml` to launch **only `db` (PostgreSQL 16 on `tmpfs` with TLS 1.3)** and **`redis` (Redis 8 with mTLS + ACLs)** on ephemeral host ports.
- Runs real **Alembic migrations** (`alembic upgrade head` as `oltp_migrator`) and populates seed CSVs via `DatabaseSeeder` once per session.
- Rebinds application settings and SlowAPI's `limiter` to the ephemeral containers, executes FastAPI **in-process inside its real `lifespan`** via `httpx.AsyncClient(transport=ASGITransport(app=app))`, and flushes all three Redis DBs before and after every test for isolation.

---

## Getting Started

### Prerequisites

- **Python 3.13+** and **Poetry**
- **Docker** and **Docker Compose**
- Local TLS certificates placed in `./certs/` (`ca.crt`, `postgres.crt`, `postgres.key`, `redis.crt`, `redis.key`, `client.crt`, `client.key`)

### 1. Configure Environment Variables

Create a `.env` file in the repository root with your credentials and settings:

```dotenv
# PostgreSQL (Docker init & runtime)
POSTGRES_USER=postgres
POSTGRES_PASSWORD=change_me_superuser
POSTGRES_DB=study_backend
POSTGRES_MIGRATOR_PASSWORD=change_me_migrator
POSTGRES_APP_PASSWORD=change_me_app

# Redis ACL passwords (matching confs/users.acl)
REDIS_HEALTHCHECK_PASSWORD=change_me_healthcheck
REDIS_CACHE_PASSWORD=change_me_cache
REDIS_RATE_LIMIT_PASSWORD=change_me_ratelimit
REDIS_ADMIN_PASSWORD=change_me_admin

# Application settings (optional overrides)
JWT_SECRET_KEY=replace_with_a_strong_random_secret_at_least_32_bytes
JWT_ALGORITHM=HS256
DB_ECHO=false
```

### 2. Run the Full Stack with Docker Compose

```bash
docker compose up --build
```

Startup sequence:
1. `db` (PostgreSQL 16 + TLS 1.3) initializes roles via `scripts/init_roles_postgres_db.sh` and becomes healthy.
2. `redis` (Redis 8 + mTLS + ACLs) starts alongside the stack (`condition: service_started`, reflecting Redis as a soft dependency).
3. `migrate` runs `alembic upgrade head` as `oltp_migrator` and exits cleanly.
4. `backend` runs the idempotent CSV seeder (`python -m study_backend.database.seeder`) and launches `uvicorn study_backend.main:app` on `http://localhost:8000`.

### 3. Use the API via FastAPI Swagger UI

Once the stack is running, open **`http://localhost:8000/docs`** in your browser to explore and interact with all endpoints through FastAPI's built-in **Swagger UI**:

- Click **Authorize** and log in with a seeded account from `data/users.csv` to obtain a Bearer JWT via `/v1/auth/login` automatically.
- Execute authenticated `GET`, `POST`, `PUT`, `DELETE`, enriched join, and health-probe requests directly from the browser.

### 4. Local Development & Testing

Install dependencies with Poetry:

```bash
poetry install
```

Run **unit tests only** (fast, no Docker required):

```bash
poetry run pytest -m "not integration"
```

Run **integration tests** (requires Docker + `.env` + `./certs/`):

```bash
poetry run pytest -m integration
```

Run the **full quality & security checks**:

```bash
poetry run pre-commit run --all-files
poetry run pip-audit
```

---

## Design Trade-offs & Study Notes

- **Redis as a Soft Dependency (Bounded Staleness & Fail-Fast Timeouts)**: Treating Redis as a soft dependency keeps the API serving traffic if Redis becomes unavailable (readiness reports `200 degraded`, queries fall back to PostgreSQL, and rate limiting falls back to in-memory counters). Cache client timeouts are capped at `2s` (`socket_connect_timeout=2`, `socket_timeout=2`) and cache TTLs at `180s` to bound both request latency and worst-case staleness if a transient Redis blip causes a `SCAN`/`UNLINK` invalidation to be skipped.
- **PostgreSQL Connection Pool Sizing Under Cache Outage**: When Redis is unavailable, 100% of auth lookups and domain read traffic falls through to PostgreSQL (`pool_size=10`, `max_overflow=10`, `fastapi_app` `CONNECTION LIMIT 20`). Sizing PostgreSQL connection pooling and adding a Redis circuit breaker to protect against cache-stampede load spikes were considered as part of this design, but are intentionally not addressed in this study.
- **Generic Dynamic CRUD vs. Per-Resource Routers**: `router_generic.py` intentionally demonstrates dynamic SQLAlchemy Core table querying and CRUD protected by `ALLOWED_TABLES`, `QueryMetadataInputsChecker`, and Pydantic column validators. In a large domain-heavy production service, resource-specific routers and typed response schemas would typically replace generic endpoints.
- **Cache Invalidation via `SCAN` + `UNLINK`**: Dependency-aware invalidation (`ENRICHED_CACHE_DEPENDENCIES`) keeps reads consistent without coupling writes to specific query fingerprints. At very high key counts, Redis tag sets or versioned key namespaces (`epoch` counters) would avoid scanning.
- **Rate Limiter Fallback**: Enabling `in_memory_fallback_enabled=True` favors API availability over strict cross-instance rate-limit consistency when Redis DB 2 is unreachable.
- **Startup Seeder**: `src/study_backend/database/seeder.py` runs idempotently on container startup for convenient local demos; production deployments would separate seed/fixture loading from the API container entrypoint.

---

## Potential Next Steps to explore

Potential architectural and operational enhancements to evolve this project further:

- **Multi-Worker Single-Node Deployment (Gunicorn + Uvicorn Workers)**: Run FastAPI behind **Gunicorn** with `uvicorn.workers.UvicornWorker` to utilize multiple CPU cores on a single host, tuning SQLAlchemy's per-worker pool settings so `workers × (pool_size + max_overflow)` stays within PostgreSQL's `fastapi_app` connection limit.
- **Reverse Proxy & Load Balancing (NGINX)**: Place **NGINX** in front of the FastAPI server(s) for external TLS termination, load balancing across API instances, request timeout/size enforcement, and SSE streaming passthrough (leveraging the existing `X-Accel-Buffering: no` header on `/stream`).
- **Multi-Node Orchestration with Kubernetes (Minikube / Kind)**: Deploy horizontally scaled API replicas and multi-node PostgreSQL (e.g., **CloudNativePG** primary + read replicas) alongside Redis Sentinel on a local cluster such as **Minikube**, wiring Kubernetes liveness/readiness probes to `/health/live` and `/health/ready`, adding `HPA` autoscaling, and using `cert-manager` for automated mTLS certificate rotation.
- **More Robust Rate Limiting**: Explore alternatives to `slowapi`—such as edge rate limiting in **NGINX/Envoy** or a native async Redis Lua token-bucket/sliding-window limiter—and key rate limits by authenticated `user_uuid` (falling back to client IP for `/v1/auth/login`) rather than relying solely on `get_remote_address`.
- **Database Connection Pooling (`PgBouncer`)**: Introduce **PgBouncer** (transaction pooling) in front of PostgreSQL so scaling to multiple Gunicorn workers or Kubernetes pods does not exhaust `fastapi_app` database connections during traffic spikes or Redis outages.
- **Observability (OpenTelemetry + Prometheus / Grafana)**: Build on the existing JSON logging and `X-Correlation-ID` propagation by adding **OpenTelemetry** distributed tracing across FastAPI → Redis → PostgreSQL and **Prometheus** metrics (request latency percentiles, cache hit/miss ratio, DB pool utilization, and `429` counts).
- **Auth Maturity (Refresh Tokens, Revocation & RBAC)**: Extend the stateless JWT flow with short-lived access tokens, rotating refresh tokens, Redis-backed token revocation/logout, and **Role-Based Access Control (RBAC)** enforcing per-route permissions (e.g., read-only for `analyst`, read-write for `trader` and `admin`).
- **Cache Resilience & O(1) Invalidation**: Add a **circuit breaker** around Redis to avoid paying timeout penalties on every request during an outage, **single-flight request coalescing** to prevent cache stampedes, and **versioned namespace keys (epoch counters)** to replace `SCAN` + `UNLINK` at high key counts.
- **Automated Partition Lifecycle Management**: Use **`pg_partman`** (or a scheduled Kubernetes `CronJob`) to automatically pre-create future partitions and archive or drop expired ones for the partitioned `trades`, `shipments`, and `deliveries` tables.
