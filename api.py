
import hashlib
import json
import os
import uuid
import logging
from datetime import datetime, timezone

from flask import Flask, jsonify, request, g
from werkzeug.exceptions import RequestEntityTooLarge

from dispatcher import Dispatcher
from email_tool import EmailTool
from registry import Registry, UnknownOperationError
from storage import (
    SQLiteStorage,
    PostgresStorage,
    IdempotencyConflictError,
    JobNotFoundError,
)
from telegram_tool import TelegramTool
from tool import ValidationError
from job import InvalidTransitionError


logger = logging.getLogger("job_events")


def job_to_dict(job):
    return {
        "id": job.id,
        "status": job.state,
        "recipient": job.recipient,
        "channel": job.channel,
        "text": job.text,
        "result": job.result,
        "reason": job.reason,
    }


def error_response(code, message, status, details=None):
    return jsonify({
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
        }
    }), status


def create_app(storage=None, dispatcher=None, email_adapter=None):
    app = Flask(__name__)

    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

    @app.before_request
    def assign_correlation_id():
        g.correlation_id = str(uuid.uuid4())

    @app.after_request
    def add_correlation_id(response):
        response.headers["X-Correlation-ID"] = g.correlation_id
        return response

    # Если задан DATABASE_URL, используем PostgreSQL.
    # Иначе сохраняем SQLite для локального запуска и тестов.
    if storage is None:
        database_url = os.environ.get("DATABASE_URL")

        if database_url:
            storage = PostgresStorage(database_url)
        else:
            db_path = os.environ.get(
                "NOTIFICATIONS_DB",
                "notifications.db",
            )
            storage = SQLiteStorage(db_path)

    if dispatcher is None:
        registry = Registry()
        registry.register(EmailTool(adapter=email_adapter))
        registry.register(TelegramTool())
        dispatcher = Dispatcher(registry)

    app.config["storage"] = storage
    app.config["dispatcher"] = dispatcher

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(error):
        return error_response(
            "payload_too_large",
            "Размер запроса превышает допустимый",
            413,
        )

    @app.errorhandler(400)
    def bad_request(error):
        return error_response(
            "bad_request",
            "Некорректный запрос",
            400,
        )

    @app.errorhandler(500)
    def internal_error(error):
        return error_response(
            "internal_error",
            "Внутренняя ошибка сервера",
            500,
        )

    # Liveness: приложение запущено и отвечает на запросы.
    @app.route("/health/live", methods=["GET"])
    def health_live():
        return jsonify({"status": "ok"}), 200

    # Readiness: приложение готово принимать запросы,
    # а используемая база данных доступна.
    @app.route("/health/ready", methods=["GET"])
    def health_ready():
        try:
            storage.check_connection()
        except Exception:
            logger.warning(
                json.dumps({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "level": "WARNING",
                    "event": "database_readiness_check",
                    "correlation_id": g.correlation_id,
                    "operation": "check_connection",
                    "outcome": "failure",
                    "error_code": "database_unavailable",
                }, ensure_ascii=False)
            )

            return jsonify({
                "status": "not_ready",
                "reason": "database_unavailable",
            }), 503

        return jsonify({"status": "ready"}), 200

    # Старый endpoint оставлен для обратной совместимости.
    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"}), 200

    @app.route("/jobs", methods=["POST"])
    def create_job():
        key = request.headers.get("Idempotency-Key")

        if not key:
            return error_response(
                "validation_error",
                "Требуется заголовок Idempotency-Key",
                400,
                {"field": "Idempotency-Key"},
            )

        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            return error_response(
                "validation_error",
                "Тело запроса должно быть JSON-объектом",
                400,
            )

        required = ("recipient", "channel", "text")
        missing = [
            field for field in required
            if field not in data
        ]

        if missing:
            return error_response(
                "validation_error",
                "Не заполнены обязательные поля",
                400,
                {"fields": missing},
            )

        if not all(
            isinstance(data[field], str)
            for field in required
        ):
            return error_response(
                "validation_error",
                "Поля recipient, channel и text должны быть строками",
                400,
            )

        empty_fields = [
            field for field in required
            if not data[field].strip()
        ]

        if empty_fields:
            return error_response(
                "validation_error",
                "Поля recipient, channel и text не должны быть пустыми",
                400,
                {"fields": empty_fields},
            )

        canonical_body = json.dumps(
            data,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )

        request_hash = hashlib.sha256(
            canonical_body.encode("utf-8")
        ).hexdigest()

        try:
            job, repeated = storage.create_job_idempotent(
                key,
                request_hash,
                lambda: dispatcher.dispatch(
                    data["channel"],
                    data["recipient"],
                    data["text"],
                    correlation_id=g.correlation_id,
                ),
            )

        except ValidationError as error:
            return error_response(
                "validation_error",
                str(error),
                400,
                {"field": error.field},
            )

        except UnknownOperationError:
            return error_response(
                "unknown_operation",
                "Неизвестный канал отправки",
                400,
                {"field": "channel"},
            )

        except IdempotencyConflictError:
            return error_response(
                "idempotency_conflict",
                "Этот Idempotency-Key уже использован с другим запросом",
                422,
            )

        return jsonify(job_to_dict(job)), 200 if repeated else 201

    @app.route("/jobs/<job_id>", methods=["GET"])
    def get_job(job_id):
        job = storage.get_job(job_id)

        if job is None:
            record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": "WARNING",
                "event": "job_status_read",
                "job_id": job_id,
                "correlation_id": g.correlation_id,
                "operation": "get_status",
                "outcome": "not_found",
                "error_code": "not_found",
            }

            logger.warning(json.dumps(record, ensure_ascii=False))

            return error_response(
                "not_found",
                "Задание не найдено",
                404,
            )

        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": "INFO",
            "event": "job_status_read",
            "job_id": job.id,
            "correlation_id": g.correlation_id,
            "operation": "get_status",
            "outcome": "success",
            "error_code": None,
        }

        logger.info(json.dumps(record, ensure_ascii=False))

        return jsonify(job_to_dict(job)), 200

    @app.route("/jobs/<job_id>/result", methods=["GET"])
    def get_result(job_id):
        job = storage.get_job(job_id)

        if job is None:
            return error_response(
                "not_found",
                "Задание не найдено",
                404,
            )

        return jsonify({
            "id": job.id,
            "status": job.state,
            "result": job.result,
            "reason": job.reason,
        }), 200

    @app.route("/jobs", methods=["GET"])
    def list_jobs():
        status = request.args.get("status")
        limit_value = request.args.get("limit", "20")
        cursor_value = request.args.get("cursor", "0")

        try:
            limit = int(limit_value)
            offset = int(cursor_value)
        except ValueError:
            return error_response(
                "validation_error",
                "limit и cursor должны быть целыми числами",
                400,
            )

        if limit < 1 or limit > 100 or offset < 0:
            return error_response(
                "validation_error",
                "Недопустимые значения limit или cursor",
                400,
            )

        allowed_statuses = {
            "accepted",
            "sending",
            "delivered",
            "failed",
            "cancelled",
        }

        if status and status not in allowed_statuses:
            return error_response(
                "validation_error",
                "Неизвестный статус задания",
                400,
                {"field": "status"},
            )

        jobs = storage.list_jobs(
            status,
            limit,
            offset,
        )

        return jsonify({
            "items": [
                job_to_dict(job)
                for job in jobs
            ],
            "next_cursor": (
                str(offset + limit)
                if len(jobs) == limit
                else None
            ),
        }), 200

    @app.route("/jobs/<job_id>/cancel", methods=["POST"])
    def cancel_job(job_id):
        try:
            job = storage.transition_job(
                job_id,
                "cancel",
            )

        except JobNotFoundError:
            return error_response(
                "not_found",
                "Задание не найдено",
                404,
            )

        except InvalidTransitionError:
            return error_response(
                "invalid_transition",
                "Задание нельзя отменить в текущем состоянии",
                409,
            )

        return jsonify(job_to_dict(job)), 200

    return app


if __name__ == "__main__":
    create_app().run(debug=False)

