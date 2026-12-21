
from dataclasses import dataclass, field
from uuid import uuid4


class InvalidTransitionError(Exception):
    """Ошибка при попытке выполнить запрещённый переход."""

    code = "invalid_transition"

    def __init__(self, current_state: str, command: str):
        self.current_state = current_state
        self.command = command
        super().__init__(
            f"Команда '{command}' недопустима "
            f"для состояния '{current_state}'"
        )


@dataclass
class Job:
    """Одно уведомление и его жизненный цикл."""

    state: str = "accepted"
    history: list = field(default_factory=list)
    id: str = field(default_factory=lambda: str(uuid4()))
    recipient: str | None = None
    channel: str | None = None
    text: str | None = None
    result: dict | None = None
    reason: str | None = None

    TRANSITIONS = {
        ("accepted", "start"): "sending",
        ("sending", "finish"): "delivered",
        ("sending", "fail"): "failed",
        ("accepted", "cancel"): "cancelled",
        ("sending", "cancel"): "cancelled",
        ("failed", "retry"): "accepted",
        ("sending", "restart"): "failed",
    }

    @classmethod
    def create(
        cls,
        recipient: str | None = None,
        channel: str | None = None,
        text: str | None = None,
    ):
        """Создать новое уведомление."""

        job = cls(
            recipient=recipient,
            channel=channel,
            text=text,
        )
        job.history.append(("create", "accepted"))
        return job

    def transition(self, command: str) -> str:
        """Проверить и выполнить переход состояния."""

        key = (self.state, command)

        if key not in self.TRANSITIONS:
            raise InvalidTransitionError(self.state, command)

        new_state = self.TRANSITIONS[key]
        self.state = new_state
        self.history.append((command, new_state))

        return self.state

