from dataclasses import dataclass
from typing import Protocol


@dataclass
class ToolResult:
    """Результат попытки отправки сообщения."""
    ok: bool
    provider_message_id: str | None = None
    reason: str | None = None


class ValidationError(Exception):
    """Ошибка проверки данных перед отправкой."""

    def __init__(self, field: str, message: str):
        self.field = field
        super().__init__(message)


class TimeoutError(Exception):
    """Истекло время ожидания ответа от провайдера."""


class UnavailableError(Exception):
    """Канал отправки временно недоступен."""


class Tool(Protocol):
    """Общий контракт инструмента отправки."""

    name: str

    def validate(self, recipient: str, text: str) -> None:
        ...

    def send(self, recipient: str, text: str) -> ToolResult:
        ...
