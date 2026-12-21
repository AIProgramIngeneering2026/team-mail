from tool import ToolResult, ValidationError, UnavailableError


class TelegramTool:
    """Инструмент отправки уведомлений через Telegram."""

    name = "telegram"

    def validate(self, recipient: str, text: str) -> None:
        if not recipient:
            raise ValidationError(
                "recipient",
                "Укажите chat_id получателя",
            )

        if not text:
            raise ValidationError(
                "text",
                "Текст уведомления не должен быть пустым",
            )

        if len(text) > 4096:
            raise ValidationError(
                "text",
                "Текст Telegram не должен превышать 4096 символов",
            )

    def send(self, recipient: str, text: str) -> ToolResult:
        # Реальную отправку подключим позже.
        # Сейчас имитируем успешную отправку.
        return ToolResult(
            ok=True,
            provider_message_id="telegram-demo-001",
        )
