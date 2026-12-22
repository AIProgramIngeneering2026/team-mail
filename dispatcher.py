
import json
import logging
from datetime import datetime, timezone

from job import Job
from tool import TimeoutError, UnavailableError


logger = logging.getLogger("job_events")


def log_job_event(
    event,
    level,
    job,
    operation,
    outcome,
    error_code=None,
):
    """Записывает структурированное событие Job."""

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "event": event,
        "job_id": job.id,
        "operation": operation,
        "outcome": outcome,
        "error_code": error_code,
    }

    logger.log(
        getattr(logging, level),
        json.dumps(record, ensure_ascii=False),
    )


class Dispatcher:
    """Управляет отправкой уведомлений через зарегистрированные Tool."""

    def __init__(self, registry):
        self.registry = registry

    def dispatch(
        self,
        operation: str,
        recipient: str,
        text: str,
    ) -> Job:
        tool = self.registry.get(operation)
        tool.validate(recipient, text)

        job = Job.create(
            recipient=recipient,
            channel=operation,
            text=text,
        )
        job.transition("start")

        log_job_event(
            "job_started",
            "INFO",
            job,
            operation,
            "started",
        )

        try:
            result = tool.send(recipient, text)

            if result.ok:
                job.result = {
                    "provider_message_id": result.provider_message_id
                }
                job.transition("finish")

                log_job_event(
                    "job_succeeded",
                    "INFO",
                    job,
                    operation,
                    "delivered",
                )
            else:
                job.reason = result.reason or "send_failed"
                job.transition("fail")

                log_job_event(
                    "job_failed",
                    "WARNING",
                    job,
                    operation,
                    "failed",
                    job.reason,
                )

        except TimeoutError:
            job.reason = "timeout"
            job.transition("fail")

            log_job_event(
                "job_failed",
                "WARNING",
                job,
                operation,
                "failed",
                job.reason,
            )

        except UnavailableError:
            job.reason = "provider_unavailable"
            job.transition("fail")

            log_job_event(
                "job_failed",
                "WARNING",
                job,
                operation,
                "failed",
                job.reason,
            )

        except Exception:
            job.reason = "internal_error"
            job.transition("fail")

            log_job_event(
                "job_failed",
                "ERROR",
                job,
                operation,
                "failed",
                job.reason,
            )

        return job

