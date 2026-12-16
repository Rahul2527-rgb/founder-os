"""Celery application with physically separated IO and ML queues to prevent worker starvation."""

from __future__ import annotations

from celery import Celery
from kombu import Queue

from ..config import get_settings

settings = get_settings()

celery_app = Celery(
    "founderos",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["backend.src.worker.tasks"],
)

celery_app.conf.update(
    task_always_eager=settings.celery_task_always_eager,
    task_eager_propagates=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="io_queue",
    task_queues=(
        Queue("io_queue"),
        Queue("ml_queue"),
    ),
    task_routes={
        "founderos.tasks.aa_sandbox_sync": {"queue": "io_queue"},
        "founderos.tasks.run_forecast_pipeline": {"queue": "ml_queue"},
        "founderos.tasks.dispatch_daily_whatsapp_reports": {"queue": "io_queue"},
    },
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
)
