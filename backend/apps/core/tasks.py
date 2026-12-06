from celery import shared_task


@shared_task(name="core.ping")
def ping(value: str = "pong") -> str:
    """Sample task proving the Celery wiring works (Phase 1 deliverable)."""
    return value
