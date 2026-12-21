
from dataclasses import dataclass, field
from uuid import uuid4


class InvalidTransitionError(Exception):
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
    def create(cls, recipient=None, channel=None, text=None):
        job = cls(
            recipient=recipient,
            channel=channel,
            text=text,
        )
        job.history.append(("create", "accepted"))
        return job

    def transition(self, command: str) -> str:
        key = (self.state, command)

        if key not in self.TRANSITIONS:
            raise InvalidTransitionError(self.state, command)

        new_state = self.TRANSITIONS[key]
        self.state = new_state
        self.history.append((command, new_state))
        return self.state


