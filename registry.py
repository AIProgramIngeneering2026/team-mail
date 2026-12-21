
class UnknownOperationError(Exception):
    """Неизвестная операция или канал."""

    code = "unknown_operation"

    def __init__(self, operation: str):
        self.operation = operation
        super().__init__(f"Неизвестная операция: {operation}")


class Registry:
    """Реестр инструментов отправки уведомлений."""

    def __init__(self):
        self._tools = {}

    def register(self, tool):
        """Зарегистрировать инструмент по его имени."""
        if not getattr(tool, "name", None):
            raise ValueError("У Tool должно быть имя")

        if tool.name in self._tools:
            raise ValueError(f"Tool уже зарегистрирован: {tool.name}")

        self._tools[tool.name] = tool

    def get(self, operation: str):
        """Получить инструмент по имени операции."""
        tool = self._tools.get(operation)

        if tool is None:
            raise UnknownOperationError(operation)

        return tool
