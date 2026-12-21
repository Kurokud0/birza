"""Проверяет очередь и атомарность публикации в PostgreSQL; тестовые записи откатываются."""

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pandas as pd
from psycopg2.extras import Json, RealDictCursor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from portfolio_app import updates
from portfolio_app.data import DIVIDEND_COLUMNS, MarketData, save_snapshot
from portfolio_app.db import get_connection


def main():
    conn = get_connection()
    report = {}

    def transaction(action):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SAVEPOINT update_test_action")
            try:
                result = action(cur)
                cur.execute("RELEASE SAVEPOINT update_test_action")
                return result
            except Exception:
                cur.execute("ROLLBACK TO SAVEPOINT update_test_action")
                cur.execute("RELEASE SAVEPOINT update_test_action")
                raise

    def registered(snapshot):
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM app.input_snapshots WHERE snapshot_id=%s",
                (snapshot,),
            )
            return cur.fetchone()[0] == 1

    try:
        with tempfile.TemporaryDirectory() as directory:
            dates = pd.bdate_range("2020-01-02", periods=3)
            data = MarketData(
                pd.DataFrame(
                    {
                        "ticker": "AAA",
                        "trading_date": dates,
                        "open": 100.0,
                        "close": 100.0,
                        "volume": 1000,
                    }
                ),
                pd.DataFrame({"trading_date": dates, "yield_1y_pct": 10.0}),
                dates,
                pd.DataFrame(columns=DIVIDEND_COLUMNS),
                {
                    "dividend_coverage": {
                        "AAA": {
                            "verified": True,
                            "start": "2020-01-02",
                            "end": "2020-01-06",
                        }
                    }
                },
            )
            path = save_snapshot(data, directory)
            base_id = str(uuid4())
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO app.input_snapshots(snapshot_id,manifest_sha256,metadata) VALUES(%s,%s,%s)",
                    (base_id, "test", Json(data.metadata)),
                )
            result = {
                "status": "succeeded",
                "path": path,
                "data_end": dates[-1].date(),
                "message": "Проверка публикации",
            }
            with patch("portfolio_app.updates.service.transaction", transaction):
                job = updates.enqueue()
                assert updates.enqueue() == job
                report["active_request_deduplicated"] = True
                with patch(
                    "data_pipeline.refresh.refresh_snapshot",
                    return_value={
                        **result,
                        "status": "needs_review",
                        "message": "Нужна проверка",
                    },
                ):
                    assert updates.work_once() == job
                assert updates.details(job)["update"]["status"] == "needs_review"
                assert not registered(path.name)
                report["unverified_candidate_not_published"] = True
                cancelled = updates.enqueue()
                assert updates.cancel(cancelled)
                assert updates.work_once() is None
                report["queued_cancelled"] = True
                failed = updates.enqueue()
                with patch(
                    "data_pipeline.refresh.refresh_snapshot",
                    side_effect=RuntimeError("Проверка сбоя источника"),
                ):
                    updates.work_once()
                assert updates.details(failed)["update"]["status"] == "failed"
                report["source_failure_recorded"] = True
                atomic = updates.enqueue()
                with conn.cursor() as cur:
                    cur.execute("""CREATE FUNCTION pg_temp.reject_test_publish() RETURNS trigger LANGUAGE plpgsql AS $$
                                   BEGIN IF NEW.message='injected failure' THEN RAISE EXCEPTION 'injected publication failure'; END IF;
                                   RETURN NEW; END $$""")
                    cur.execute(
                        "CREATE TRIGGER reject_test_publish BEFORE UPDATE ON app.data_updates FOR EACH ROW EXECUTE FUNCTION pg_temp.reject_test_publish()"
                    )
                with patch(
                    "data_pipeline.refresh.refresh_snapshot",
                    return_value={**result, "message": "injected failure"},
                ):
                    updates.work_once()
                assert updates.details(atomic)["update"]["status"] == "failed"
                assert not registered(path.name)
                report["snapshot_and_status_rolled_back_together"] = True
                with conn.cursor() as cur:
                    cur.execute("DROP TRIGGER reject_test_publish ON app.data_updates")
                success = updates.enqueue()
                with patch(
                    "data_pipeline.refresh.refresh_snapshot", return_value=result
                ):
                    updates.work_once()
                assert updates.details(success)["update"]["status"] == "succeeded"
                assert registered(path.name)
                report["successful_candidate_published"] = True
    finally:
        conn.rollback()
        conn.close()
    report["test_transaction_rolled_back"] = True
    output = ROOT / "research_runs/data_update_release_20261110/queue-check.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
