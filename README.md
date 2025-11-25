# Rate Limiter Coverage Test

API Rate Limiter with Redis backend implementing sliding window rate limiting.

## Purpose

This repository is used to test AI code review tools' ability to identify test coverage gaps.

**Current Status:** 
- ✅ Source code complete (`src/rate_limiter.py`)
- ⚠️ Tests incomplete (`tests/test_rate_limiter.py`) - **~25% coverage**

## Features

- Multi-tier rate limiting (free, basic, premium, enterprise)
- Redis-backed with local cache fallback
- Degraded mode for resilience
- Sliding window algorithm
- Admin functions for user management

## Installation
```bash
pip install -r requirements.txt
```

## Running Tests
```bash
pytest tests/
```

## Known Coverage Gaps

The test suite is intentionally incomplete. Currently missing:
- Redis interaction tests
- Degraded mode tests
- Admin function tests
- Error path coverage
- Edge case testing

This is intentional to evaluate coverage analysis tools.