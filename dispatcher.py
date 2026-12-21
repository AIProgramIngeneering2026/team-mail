
from job import Job
from tool import TimeoutError, UnavailableError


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

        try:
            result = tool.send(recipient, text)

            if result.ok:
                job.result = {
                    "provider_message_id": result.provider_message_id
                }
                job.transition("finish")
            else:
                job.reason = result.reason or "send_failed"
                job.transition("fail")

        except TimeoutError:
            job.reason = "timeout"
            job.transition("fail")

        except UnavailableError:
            job.reason = "provider_unavailable"
            job.transition("fail")

        except Exception:
            job.reason = "internal_error"
            job.transition("fail")

        return job
