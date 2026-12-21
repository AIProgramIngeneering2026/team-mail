from tool import ToolResult, ValidationError


class EmailTool:
    """Инструмент отправки уведомлений по email."""

    name = "email"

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
        # Реальную отправку подключим позже.
        # Сейчас имитируем успешную отправку.
        return ToolResult(
            ok=True,
            provider_message_id="email-demo-001",
        )
