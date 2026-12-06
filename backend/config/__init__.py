# Importing the Celery app here makes sure @shared_task decorators bind to it
# whenever Django starts (standard Celery + Django pattern).
from .celery import app as celery_app

__all__ = ("celery_app",)
