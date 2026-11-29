from uuid import UUID

from celery import Celery  # type: ignore[import-untyped]

from app.core.config import settings

PROCESS_DOCUMENT_TASK = "adpp.process_document"
celery_app = Celery(
    "adpp",
    broker=settings.REDIS_URL,
    include=["app.worker"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_publish_retry=False,
    task_soft_time_limit=75,
    task_time_limit=90,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 3},
)


def publish_processing_task(
    task_id: UUID, celery_id: UUID, *, attempt: int = 0, countdown: int = 0
) -> None:
    celery_app.send_task(
        PROCESS_DOCUMENT_TASK,
        args=[str(task_id), attempt],
        task_id=str(celery_id),
        countdown=countdown,
        retry=False,
    )
