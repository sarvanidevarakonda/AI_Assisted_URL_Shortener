# Changelog

## [Unreleased] - 2026-12-01
### Added
- Redis Streams worker with XACK-after-commit (crash recovery)
- API key authentication (`X-API-Key`) with owner scoping
- Alembic migrations for PostgreSQL
- Real integration tests against Postgres + Redis
- `scripts/seed_key.py` for secure API key generation

### Changed
- Refactored `main.py` into `app/api`, `app/db`, `app/worker`, `app/security`
- Rate limiting now uses Redis (shared across instances)
- Database URL is now driven by the `DATABASE_URL` environment variable (PostgreSQL by default, SQLite for local demo)

### Fixed
- Click loss on cache-hit enqueue failure (falls back to DB)
- Over-broad URL validation (blocks private IPs, userinfo, control chars)
- Silent error handling replaced with explicit logging