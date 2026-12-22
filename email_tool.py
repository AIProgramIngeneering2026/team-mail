
from email_provider import (
    EmailProviderAdapter,
    ProviderContractError,
)
from tool import (
    ToolResult,
    ValidationError,
)


class EmailTool:
    """Инструмент отправки уведомлений по email."""

    name = "email"

    def __init__(self, adapter=None):
        self.adapter = adapter or EmailProviderAdapter()

    def validate(self, recipient: str, text: str) -> None:
        if not recipient or "@" not in recipient:
            raise ValidationError(
                "recipient",
                "Укажите корректный email-адрес",
            )

        if len(text) > 10000:
            raise ValidationError(
                "text",
                "Текст email не должен превышать 10000 символов",
            )

        if not text:
            raise ValidationError(
                "text",
                "Текст уведомления не должен быть пустым",
            )

    def send(self, recipient: str, text: str) -> ToolResult:
        try:
            message_id = self.adapter.send(recipient, text)

            return ToolResult(
                ok=True,
                provider_message_id=message_id,
            )

        except ProviderContractError:
            return ToolResult(
                ok=False,
                reason="provider_contract_error",
            )
