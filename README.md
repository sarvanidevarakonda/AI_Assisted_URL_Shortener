# AI-Assisted URL Shortener

[![tests](https://github.com/sarvanidevarakonda/AI_Assisted_URL_Shortener/actions/workflows/tests.yml/badge.svg)](https://github.com/sarvanidevarakonda/AI_Assisted_URL_Shortener/actions/workflows/tests.yml)

A production-style URL shortener service built as a demonstration of
AI-assisted software engineering. The project shows how GitHub Copilot
was used as a development accelerator while the engineer retained full
ownership of design, validation, and code quality.

## Features

- **Secure Creation**: Create short URLs from long URLs via `POST /shorten` (Requires `X-API-Key`).
- **Idempotent**: Submitting the same URL twice from the same owner returns the same short code.
- **Reliable Click Tracking**: Uses Redis Streams with `XACK`-after-commit to ensure clicks are never lost, even if the worker crashes.
- **Owner-Scoped Analytics**: `GET /analytics/{short_code}` (Requires `X-API-Key`) only returns data if you own the URL.
- **Strict URL Validation**: Blocks SSRF attacks (private IPs, localhost), userinfo (`user:pass@`), control characters, and overly long URLs.
- **Shared Rate Limiting**: Redis-backed `slowapi` ensures rate limits work across multiple server instances.
- **Production-Ready DB**: PostgreSQL with Alembic migrations. SQLite remains available as a local fallback.
- **Full Test Suite**: 28 tests total (26 fast unit tests with SQLite/FakeRedis, 2 integration tests running against real Postgres + Redis).

## Tech Stack

| Layer | Choice |
|-------|--------|
| Language | Python 3.12 |
| Web framework | FastAPI |
| ORM | SQLAlchemy 2.x |
| Validation | Pydantic v2 |
| Database | PostgreSQL (production), SQLite (local fallback) |
| Migrations | Alembic |
| Queue / Cache | Redis Streams |
| Testing | pytest, Docker Compose, Postgres, Redis |
| AI tooling | GitHub Copilot (Agent Mode) |

## Project Structure

```text
AI_Assisted_URL_Shortener/
├── app/
│   ├── api/            # Routes (urls, analytics, health)
│   ├── db/             # Database session and models wrapper
│   ├── repositories/   # Data access (idempotency ledger)
│   ├── security/       # Auth, redaction, validation
│   ├── worker/         # Redis Streams background worker
│   └── main.py         # FastAPI app initialization (minimal)
├── alembic/            # Database migrations
├── scripts/
│   └── seed_key.py     # CLI tool to generate secure API keys
├── tests/
│   ├── unit/           # Fast tests (SQLite + FakeRedis)
│   └── integration/    # Real Postgres + Real Redis tests
├── docker-compose.yml  # Spins up Postgres and Redis
├── requirements.txt
├── .env.example
├── main.py             # App entry point
└── README.md