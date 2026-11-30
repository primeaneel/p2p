"""Compatibility entrypoint delegating to p2p_api.main:app.

Architectural Graceful Degradation Guarantees:
1. Lifespan Startup & Degradation:
   - OpenTelemetry: Tracing exporter errors are isolated; if unreachable, the service
     falls back gracefully to standard structured logging without crashing.
   - Database Bootstrap: Dynamic admin credentials generation failure is non-fatal
     during startup and surfaced in the readiness probe.
   - Redis & Bybit WebSocket: Redis connectivity is verified on startup; if Redis
     or Bybit WebSocket fails, the service starts in degraded mode with RateProvider
     falling back to REST provider and default exchange rates.
   - Graceful Shutdown: Background Bybit tasks, Redis connections, and DB connection
     pools are cleanly terminated in isolated try/except blocks to prevent resource leaks.
2. Runtime Degradation:
   - Global 500 handler captures unhandled server exceptions, prevents stack trace leakage,
     and formats standardized ErrorEnvelope with X-Trace-Id.
   - HTTP exceptions (e.g. 404, 403) are rendered into standardized ErrorEnvelope schemas.
   - Multi-tier exchange rate fallback: Redis Cache -> REST Provider -> Default Rate.
3. Health Probes:
   - /health/live: Returns 200 OK for basic process health.
   - /health/ready: Probes PostgreSQL, Redis, and Bybit streamer, reporting degraded
     status when non-critical components are impaired.
"""

from p2p_api.main import app, create_app, lifespan

__all__ = ["app", "create_app", "lifespan"]
