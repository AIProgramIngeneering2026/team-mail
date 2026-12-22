
import json
import os
import socket
import time
import uuid

from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from tool import TimeoutError, UnavailableError


class ProviderContractError(Exception):
    """Внешний сервис нарушил контракт ответа."""


class EmailProviderAdapter:
    """HTTP-адаптер внешнего почтового сервиса."""

    RETRY_STATUSES = (429, 500, 502, 503, 504)

    def __init__(
        self,
        base_url=None,
        attempt_timeout=2.0,
        total_timeout=5.0,
        max_retries=2,
    ):
        self.base_url = (
            base_url
            or os.getenv(
                "EMAIL_PROVIDER_URL",
                "http://127.0.0.1:8081",
            )
        ).rstrip("/")
        self.attempt_timeout = attempt_timeout
        self.total_timeout = total_timeout
        self.max_retries = max_retries

    def send(self, recipient, text):
        request_id = str(uuid.uuid4())
        deadline = time.monotonic() + self.total_timeout

        payload = json.dumps({
            "recipient": recipient,
            "text": text,
        }).encode("utf-8")

        for attempt in range(self.max_retries + 1):
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise TimeoutError()

            request = Request(
                self.base_url + "/send",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Idempotency-Key": request_id,
                },
                method="POST",
            )

            try:
                with urlopen(
                    request,
                    timeout=min(self.attempt_timeout, remaining),
                ) as response:
                    status = response.status
                    content_type = response.headers.get(
                        "Content-Type", ""
                    ).split(";")[0].strip().lower()
                    body = response.read()

            except HTTPError as exc:
                if exc.code in self.RETRY_STATUSES:
                    if time.monotonic() >= deadline:
                        raise TimeoutError() from exc
                    if attempt < self.max_retries:
                        continue
                    raise UnavailableError() from exc

                raise ProviderContractError(
                    f"Unexpected HTTP status: {exc.code}"
                ) from exc

            except socket.timeout as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError() from exc
                if attempt < self.max_retries:
                    continue
                raise TimeoutError() from exc

            except (URLError, OSError) as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError() from exc
                if attempt < self.max_retries:
                    continue
                raise UnavailableError() from exc

            if status != 202:
                raise ProviderContractError(
                    f"Unexpected HTTP status: {status}"
                )

            if content_type != "application/json":
                raise ProviderContractError(
                    "Unexpected Content-Type"
                )

            try:
                data = json.loads(body)
            except (ValueError, UnicodeDecodeError) as exc:
                raise ProviderContractError(
                    "Invalid JSON response"
                ) from exc

            if (
                not isinstance(data, dict)
                or not isinstance(data.get("message_id"), str)
                or not data["message_id"].strip()
            ):
                raise ProviderContractError(
                    "Missing or invalid message_id"
                )

            return data["message_id"]

        raise UnavailableError()

