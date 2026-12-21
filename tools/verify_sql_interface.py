"""Проверка GUI/API и рабочих SQL-компонентов с откатом тестовых записей."""

import json
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from psycopg2.errors import CheckViolation, UniqueViolation
from psycopg2.extras import Json, RealDictCursor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from portfolio_app import service
from portfolio_app.config import PortfolioConfig
from portfolio_app.db import get_connection
from web_app.app import create_app
from web_app.data import catalog


def verify(snapshot_id, run_id):
    # Установка идемпотентна; существующие записи не изменяются.
    service.initialize()
    service.initialize()
    source = catalog(snapshot_id)
    config = PortfolioConfig(
        tickers=["SBER", "LKOH", "GAZP", "CHMF", "MTSS"],
        start="2024-06-03",
        end="2024-07-31",
        preset="custom",
        exposure=0.5,
        max_weight=0.1,
        method="equal_weight",
    )
    if not source["start"] < config.start < config.end <= source["end"]:
        raise ValueError("Для проверки нужен снимок, покрывающий июнь–июль 2024 года")
    connection = get_connection()
    evidence = {}

    def transaction(action):
        # Настоящий PostgreSQL; подменена только граница commit для общего отката.
        with connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SAVEPOINT sql_interface_check")
            try:
                result = action(cur)
            except Exception:
                cur.execute("ROLLBACK TO SAVEPOINT sql_interface_check")
                cur.execute("RELEASE SAVEPOINT sql_interface_check")
                raise
            cur.execute("RELEASE SAVEPOINT sql_interface_check")
            return result

    def count(cur):
        cur.execute("SELECT count(*) AS n FROM app.portfolios")
        return cur.fetchone()["n"]

    try:
        with patch.object(service, "transaction", side_effect=transaction):
            before = transaction(count)
            app = create_app()
            app.config["ROLE_PASSWORDS"] = {"analyst": "test"}
            client = app.test_client()
            with client.session_transaction() as session:
                session.update(csrf="sql-interface-check", role="analyst")
            headers = {"X-CSRF-Token": "sql-interface-check"}
            body = {"snapshot_id": snapshot_id, "config": config.to_dict()}
            positive = client.post(
                "/api/portfolios",
                json={**body, "name": "  Проверка SQL  "},
                headers=headers,
            )
            assert positive.status_code == 201, positive.json
            created = positive.json
            listing = client.get("/api/bootstrap").json["portfolios"]
            saved = next(p for p in listing if p["portfolio_id"] == created["portfolio_id"])
            assert saved["name"] == "Проверка SQL"
            saved_config = service.get_version(created["version_id"])["config"]
            assert PortfolioConfig(**saved_config) == config
            evidence["procedure_and_view"] = {"http": 201, "name": saved["name"]}

            negative = client.post(
                "/api/portfolios", json={**body, "name": "   "}, headers=headers
            )
            assert negative.status_code == 422, negative.json
            assert "Название портфеля" in negative.json["error"]
            assert transaction(count) == before + 1
            evidence["trigger_via_form_request"] = {
                "http": 422,
                "error": negative.json["error"],
                "no_extra_portfolio": True,
            }

            new_config = replace(config, exposure=0.2)
            new_version = service.add_version(created["portfolio_id"], new_config)
            # В общей тестовой транзакции now() одинаков для обоих HTTP-запросов.
            # У второй версии фиксируем фактическое время её создания.
            transaction(lambda cur: cur.execute(
                "UPDATE app.portfolio_versions SET created_at=clock_timestamp() WHERE version_id=%s",
                (new_version,),
            ))
            listing = client.get("/api/bootstrap").json["portfolios"]
            saved = next(p for p in listing if p["portfolio_id"] == created["portfolio_id"])
            assert PortfolioConfig(**saved["config"]) == new_config
            evidence["view_shows_latest_version"] = True

            failed_id = str(uuid4())

            def duplicate_version(cur):
                cur.execute(
                    "CALL app.create_portfolio(%s::uuid,%s::uuid,%s,%s::jsonb)",
                    (failed_id, created["version_id"], "Откат SQL", Json(config.to_dict())),
                )

            try:
                transaction(duplicate_version)
            except UniqueViolation:
                pass
            else:
                raise AssertionError("Повторный ключ версии не отклонён")

            def missing_parent(cur):
                cur.execute("SELECT 1 FROM app.portfolios WHERE portfolio_id=%s", (failed_id,))
                return cur.fetchone() is None

            assert transaction(missing_parent)
            evidence["procedure_rollback_on_second_insert"] = True

            matched = {}
            for dataset in ["daily", "metrics", "weights", "trades"]:
                def direct(cur):
                    cur.execute(
                        "SELECT payload FROM mart.experiment_results WHERE run_id=%s AND dataset=%s ORDER BY row_number",
                        (run_id, dataset),
                    )
                    return [r["payload"] for r in cur.fetchall()]

                expected = transaction(direct)
                assert expected, dataset
                actual = []
                while True:
                    page = service.read_results(run_id, dataset, len(actual), 7)
                    actual.extend(page)
                    if len(page) < 7:
                        break
                assert actual == expected, dataset
                response = client.get(f"/api/runs/{run_id}?dataset={dataset}&offset=1")
                assert response.status_code == 200 and response.json["rows"] == expected[1:1001]
                matched[dataset] = len(actual)
            evidence["function_matches_saved_rows"] = matched
            csv = client.get(f"/api/runs/{run_id}/history.csv")
            assert csv.status_code == 200
            evidence["csv_via_function"] = csv.status_code

            for offset, limit in [(-1, 1000), (0, 0), (0, 1001)]:
                def invalid_page(cur):
                    cur.execute(
                        "SELECT * FROM app.read_run_results(%s::uuid,%s,%s,%s)",
                        (run_id, "daily", offset, limit),
                    )
                try:
                    transaction(invalid_page)
                except CheckViolation:
                    continue
                raise AssertionError("SQL-функция приняла недопустимую страницу")
            evidence["function_rejects_invalid_page"] = True
    finally:
        connection.rollback()
        connection.close()

    assert service.transaction(count) == before
    evidence["test_records_rolled_back"] = True
    output = ROOT / "research_runs/sql_interface_check.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Укажите SNAPSHOT_ID и RUN_ID существующего исторического расчёта")
    verify(sys.argv[1], sys.argv[2])
