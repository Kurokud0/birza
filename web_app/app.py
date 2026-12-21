"""Страницы и небольшой API. Финансовые расчёты выполняет отдельный процесс."""

import csv
import io
import secrets
from urllib.parse import urlsplit

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException

from portfolio_app import service
from portfolio_app.db import WEB_ROLES, web_account
from portfolio_app.settings import PORTFOLIO_DEFAULTS, PRESETS, load_settings

from . import data

ROLE_LABELS = {"analyst": "Аналитик", "admin": "Администратор"}
ADMIN_ACTIONS = {"start_update", "cancel_update", "release_update"}
AUTH_FORMS = {"login", "logout"}


def create_app():
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secrets.token_bytes(32),
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        ROLE_PASSWORDS=load_settings().get("web_access", {}),
    )
    app.json.ensure_ascii = False

    @app.before_request
    def local_access():
        if request.host.split(":")[0] not in {"127.0.0.1", "localhost"}:
            abort(403, description="Интерфейс доступен только локально")
        endpoint = request.endpoint
        role = session.get("role")
        password = app.config["ROLE_PASSWORDS"].get(role)
        authenticated = role in WEB_ROLES and bool(password)
        if endpoint not in {"login", "static"}:
            if not authenticated:
                if request.path.startswith("/api/"):
                    abort(401, description="Войдите в систему")
                return redirect(url_for("login"))
            if endpoint in ADMIN_ACTIONS and role != "admin":
                abort(403, description="Операция доступна администратору")
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("Origin")
            if origin and urlsplit(origin).netloc != request.host:
                abort(403, description="Запрос с другого сайта отклонён")
            expected = session.get("csrf", "")
            supplied = (
                request.form.get("csrf", "")
                if endpoint in AUTH_FORMS
                else request.headers.get("X-CSRF-Token", "")
            )
            if (
                not expected
                or not supplied.isascii()
                or not secrets.compare_digest(supplied, expected)
            ):
                abort(403, description="Обновите страницу и повторите действие")
            if endpoint not in AUTH_FORMS and not request.is_json:
                abort(415, description="Ожидается запрос JSON")
        if authenticated and endpoint not in {"login", "logout", "static"}:
            g.web_account = web_account.set((role, password))

    @app.teardown_request
    def close_access(error):
        token = g.pop("web_account", None)
        if token is not None:
            web_account.reset(token)

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(ValueError)
    def validation_error(error):
        return jsonify(error=str(error)), 422

    @app.errorhandler(HTTPException)
    def http_error(error):
        messages = {
            400: "Некорректный запрос",
            404: "Страница или запись не найдена",
            405: "Метод не поддерживается",
            413: "Слишком большой запрос",
        }
        message = messages.get(error.code, error.description)
        return jsonify(error=message), error.code

    @app.errorhandler(Exception)
    def server_error(error):
        app.logger.exception("Ошибка веб-запроса")
        return jsonify(
            error="Не удалось выполнить действие. Проверьте подключение к БД и журнал сервера."
        ), 500

    @app.route("/login", methods=["GET", "POST"])
    def login():
        csrf = session.setdefault("csrf", secrets.token_urlsafe(32))
        if request.method == "GET":
            return render_template("login.html", csrf=csrf, roles=ROLE_LABELS)

        role = request.form.get("role")
        password = request.form.get("password", "")
        expected = app.config["ROLE_PASSWORDS"].get(role)
        if (
            role in WEB_ROLES
            and expected
            and secrets.compare_digest(
                password.encode("utf-8"), expected.encode("utf-8")
            )
        ):
            session.clear()
            session.update(role=role, csrf=secrets.token_urlsafe(32))
            return redirect(url_for("index"))
        return render_template(
            "login.html", csrf=csrf, roles=ROLE_LABELS, error="Неверная роль или пароль"
        ), 401

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    def index():
        session.setdefault("csrf", secrets.token_urlsafe(32))
        return render_template("index.html", role_label=ROLE_LABELS[session["role"]])

    @app.get("/api/bootstrap")
    def bootstrap():
        session.setdefault("csrf", secrets.token_urlsafe(32))
        choices = data.snapshots()
        selected = request.args.get("snapshot_id") or (
            choices[0]["snapshot_id"] if choices else None
        )
        source = data.catalog(selected) if selected else None
        return jsonify(
            csrf=session["csrf"],
            can_manage_updates=session["role"] == "admin",
            snapshots=choices,
            source=source,
            portfolios=service.list_portfolios(),
            defaults=PORTFOLIO_DEFAULTS,
            presets=PRESETS,
        )

    @app.get("/api/portfolios/<portfolio_id>")
    def portfolio(portfolio_id):
        return jsonify(data.portfolio_details(portfolio_id))

    @app.post("/api/portfolios")
    def create_portfolio():
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError("Укажите настройки портфеля")  # noqa: TRY004 — ошибка входного JSON
        name = body.get("name", "Портфель")
        if not isinstance(name, str):
            raise ValueError("Некорректное название портфеля")  # noqa: TRY004 — ошибка входного JSON
        source = data.catalog(body.get("snapshot_id"))
        config = data.validated_config(body.get("config"), source)
        try:
            name.encode("cp1251")
        except UnicodeEncodeError:
            raise ValueError(
                "В названии используйте русские и латинские буквы без эмодзи"
            ) from None
        return jsonify(service.create_portfolio(name, config)), 201

    @app.post("/api/portfolios/<portfolio_id>/versions")
    def add_version(portfolio_id):
        data.portfolio_details(portfolio_id)
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError("Ожидаются настройки портфеля")  # noqa: TRY004 — ошибка входного JSON
        config = data.validated_config(
            body.get("config"), data.catalog(body.get("snapshot_id"))
        )
        return jsonify(version_id=service.add_version(portfolio_id, config)), 201

    @app.post("/api/portfolios/<portfolio_id>/delete")
    def delete_portfolio(portfolio_id):
        return jsonify(data.delete_portfolio(portfolio_id))

    @app.post("/api/versions/<version_id>/jobs")
    def calculate(version_id):
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError("Укажите снимок данных")  # noqa: TRY004 — ошибка входного JSON
        version = service.get_version(data.identifier(version_id))
        source = data.catalog(body.get("snapshot_id"))
        data.validated_config(version["config"], source)
        job_id = service.enqueue(
            version_id, source["snapshot_id"], register_on_disk=False
        )
        return jsonify(job_id=job_id), 202

    @app.get("/api/jobs")
    def jobs():
        return jsonify(jobs=service.list_jobs(100))

    @app.get("/api/data-updates")
    def data_updates():
        from portfolio_app import updates

        return jsonify(updates=updates.list_updates())

    @app.post("/api/data-updates")
    def start_update():
        from portfolio_app import updates

        return jsonify(update_id=updates.enqueue()), 202

    @app.get("/api/data-updates/<update_id>")
    def update_details(update_id):
        from portfolio_app import updates

        return jsonify(updates.details(update_id))

    @app.post("/api/data-updates/<update_id>/cancel")
    def cancel_update(update_id):
        from portfolio_app import updates

        return jsonify(cancelled=updates.cancel(update_id))

    @app.post("/api/data-updates/<update_id>/release")
    def release_update(update_id):
        from portfolio_app import updates

        return jsonify(released=updates.release_stale(update_id))

    @app.get("/api/jobs/<job_id>")
    def job(job_id):
        job_id = data.identifier(job_id)
        return jsonify(job=service.get_job(job_id), logs=service.read_logs(job_id))

    @app.post("/api/jobs/<job_id>/cancel")
    def cancel(job_id):
        return jsonify(cancelled=service.cancel_queued(data.identifier(job_id)))

    @app.get("/api/runs/<run_id>")
    def run(run_id):
        run_id = data.identifier(run_id)
        dataset = request.args.get("dataset", "metrics")
        if dataset not in {"daily", "metrics", "weights", "trades"}:
            raise ValueError("Неизвестный набор результатов")
        info = service.get_run(run_id)
        if info["experiment"] != "application_portfolio":
            abort(404)
        try:
            offset = int(request.args.get("offset", 0))
        except ValueError:
            raise ValueError("Некорректная страница результатов") from None
        return jsonify(
            rows=service.read_results(run_id, dataset, offset, 1000),
            config=info["config"]["parameters"].get("portfolio", {}),
        )

    @app.get("/api/runs/<run_id>/history.csv")
    def export_history(run_id):
        run_id = data.identifier(run_id)
        if service.get_run(run_id)["experiment"] != "application_portfolio":
            abort(404)
        columns = [
            "date",
            "nav",
            "net_return",
            "cash",
            "dividend_receivable",
            "cost",
            "traded_notional",
        ]
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer, fieldnames=columns, extrasaction="ignore", delimiter=";"
        )
        writer.writeheader()
        offset = 0
        while True:
            rows = service.read_results(run_id, "daily", offset, 1000)
            writer.writerows(rows)
            if len(rows) < 1000:
                break
            offset += 1000
        return Response(
            "\ufeff" + buffer.getvalue(),
            mimetype="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="portfolio-{run_id}.csv"'
            },
        )

    @app.post("/api/runs/<run_id>/forecast")
    def model_forecast(run_id):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

        from portfolio_app import forecast

        run_id = data.identifier(run_id)
        info = service.get_run(run_id)
        if info["experiment"] != "application_portfolio":
            abort(404)
        config = info["config"]["parameters"]["portfolio"]
        anchor = config["end"]
        latest = data.snapshots()
        if latest and anchor < data.catalog(latest[0]["snapshot_id"])["end"]:
            raise ValueError("Пересчитайте портфель по последней доступной дате")
        lag = (
            datetime.now(ZoneInfo("Europe/Moscow")).date() - date.fromisoformat(anchor)
        ).days
        if lag < 0 or lag > 7:
            raise ValueError("Сначала обновите данные и расчёт портфеля")
        job = forecast.enqueue(run_id)
        return jsonify(job), 200 if job["status"] == "succeeded" else 202

    @app.get("/api/forecasts/<forecast_id>")
    def forecast_details(forecast_id):
        from portfolio_app import forecast

        return jsonify(forecast.details(data.identifier(forecast_id)))

    return app
