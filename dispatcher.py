import unittest

from dispatcher import Dispatcher
from registry import Registry, UnknownOperationError
from tool import ToolResult, ValidationError, TimeoutError


class Dispatcher:
    """Управляет отправкой уведомлений через зарегистрированные Tool."""

    def __init__(self, registry):
        self.registry = registry

    def dispatch(self, operation: str, recipient: str, text: str) -> Job:
        # Сначала находим инструмент.
        tool = self.registry.get(operation)

        # Проверяем параметры до создания Job.
        tool.validate(recipient, text)

        # Создаём задание и запускаем отправку.
        job = Job.create()
        job.transition("start")

        try:
            result = tool.send(recipient, text)

            if result.ok:
                job.transition("finish")
            else:
                job.transition("fail")

        except (TimeoutError, UnavailableError):
            job.transition("fail")

        except Exception:
            # Любая неожиданная ошибка инструмента
            # также переводит задание в failed.
            job.transition("fail")

        return job
