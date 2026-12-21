"""Сервис БД для командной строки и веб-интерфейса."""

import base64
import hashlib
import zlib
from pathlib import Path
from uuid import UUID, uuid4

from psycopg2.errors import CheckViolation
from psycopg2.extras import Json, RealDictCursor

from portfolio_app.db import get_connection

from .config import PortfolioConfig

DATA_ROOT = Path(__file__).resolve().parents[1] / "data_snapshots"
SCHEMA = """
CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE IF NOT EXISTS app.portfolios (
    portfolio_id UUID PRIMARY KEY, name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS app.portfolio_versions (
    version_id UUID PRIMARY KEY, portfolio_id UUID NOT NULL REFERENCES app.portfolios,
    config JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS app.jobs (
    job_id UUID PRIMARY KEY, version_id UUID NOT NULL REFERENCES app.portfolio_versions,
    snapshot_id UUID NOT NULL, status TEXT NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','succeeded','failed','cancelled')),
    progress DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 1),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ, heartbeat TIMESTAMPTZ, worker_id UUID,
    run_id UUID, error TEXT
);
ALTER TABLE app.jobs ADD COLUMN IF NOT EXISTS manifest_sha256 TEXT;
CREATE INDEX IF NOT EXISTS jobs_queue_idx ON app.jobs(created_at) WHERE status='queued';
CREATE INDEX IF NOT EXISTS jobs_version_idx ON app.jobs(version_id);
CREATE INDEX IF NOT EXISTS portfolio_versions_portfolio_idx ON app.portfolio_versions(portfolio_id,created_at);
CREATE TABLE IF NOT EXISTS app.job_logs (
    log_id BIGSERIAL PRIMARY KEY, job_id UUID NOT NULL REFERENCES app.jobs,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), level TEXT NOT NULL, message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS job_logs_job_idx ON app.job_logs(job_id,log_id);
"""


def transaction(action):
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            result = action(cur)
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize():
    from portfolio_app.store import CREATE_CODE_SQL, CREATE_RESULTS_SQL, CREATE_RUNS_SQL

    from .forecast import SCHEMA as FORECAST_SCHEMA
    from .input_store import SCHEMA as INPUT_SCHEMA
    from .updates import SCHEMA as UPDATE_SCHEMA

    def action(cur):
        cur.execute("CREATE SCHEMA IF NOT EXISTS mart")
        cur.execute(CREATE_RUNS_SQL)
        cur.execute(CREATE_RESULTS_SQL)
        cur.execute(CREATE_CODE_SQL)
        cur.execute(SCHEMA)
        cur.execute(INPUT_SCHEMA)
        cur.execute(UPDATE_SCHEMA)

        cur.execute(FORECAST_SCHEMA)
        cur.execute(
            Path(__file__).with_name("database.sql").read_text(encoding="utf-8")
        )
        cur.execute("""DO $$ BEGIN
            IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='app.jobs'::regclass AND conname='jobs_input_snapshot_fk') THEN
                ALTER TABLE app.jobs ADD CONSTRAINT jobs_input_snapshot_fk FOREIGN KEY(snapshot_id) REFERENCES app.input_snapshots;
            END IF;
            IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='app.jobs'::regclass AND conname='jobs_result_fk') THEN
                ALTER TABLE app.jobs ADD CONSTRAINT jobs_result_fk FOREIGN KEY(run_id) REFERENCES mart.experiment_runs;
            END IF;
        END $$""")

    transaction(action)


def create_portfolio(name, config):
    if not isinstance(config, PortfolioConfig) or not isinstance(name, str):
        raise ValueError("Ожидаются корректная конфигурация и название портфеля")
    portfolio_id, version_id = str(uuid4()), str(uuid4())

    def action(cur):
        cur.execute(
            "CALL app.create_portfolio(%s::uuid,%s::uuid,%s,%s::jsonb)",
            (portfolio_id, version_id, name.strip(), Json(config.to_dict())),
        )

    try:
        transaction(action)
    except CheckViolation as error:
        raise ValueError(error.diag.message_primary) from None
    return {"portfolio_id": portfolio_id, "version_id": version_id}


def add_version(portfolio_id, config):
    if not isinstance(config, PortfolioConfig):
        raise ValueError("Ожидается проверенная конфигурация PortfolioConfig")  # noqa: TRY004 — ошибка параметров сервиса
    version = str(uuid4())
    transaction(
        lambda cur: cur.execute(
            "INSERT INTO app.portfolio_versions(version_id,portfolio_id,config) VALUES(%s,%s,%s)",
            (version, str(UUID(portfolio_id)), Json(config.to_dict())),
        )
    )
    return version


def snapshot_path(snapshot_id):
    return DATA_ROOT / str(UUID(snapshot_id))


def enqueue(version_id, snapshot_id, *, register_on_disk=True):
    manifest = snapshot_path(snapshot_id) / "manifest.json"
    if register_on_disk and manifest.is_file():
        from .input_store import register_snapshot

        register_snapshot(snapshot_path(snapshot_id))
        manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
    else:
        from .input_store import database_manifest_hash

        manifest_hash = database_manifest_hash(snapshot_id)
    version_id = str(UUID(version_id))
    snapshot_id = str(UUID(snapshot_id))

    def create(cur):
        cur.execute(
            "SELECT app.enqueue_calculation(%s,%s,%s,%s) AS job_id",
            (str(uuid4()), version_id, snapshot_id, manifest_hash),
        )
        return str(cur.fetchone()["job_id"])

    try:
        return transaction(create)
    except CheckViolation as error:
        raise ValueError(error.diag.message_primary) from None


def get_job(job_id):
    def action(cur):
        cur.execute("SELECT * FROM app.jobs WHERE job_id=%s", (str(UUID(job_id)),))
        row = cur.fetchone()
        if row is None:
            raise ValueError("Задание не найдено")
        return dict(row)

    return transaction(action)


def list_portfolios(limit=100):
    def action(cur):
        cur.execute(
            "SELECT * FROM app.portfolio_list ORDER BY created_at DESC LIMIT %s",
            (min(max(int(limit), 1), 1000),),
        )
        return [dict(row) for row in cur.fetchall()]

    return transaction(action)


def read_results(run_id, dataset="daily", offset=0, limit=1000):
    if offset < 0 or not 1 <= limit <= 1000:
        raise ValueError("Некорректные параметры постраничного чтения")

    def action(cur):
        cur.execute(
            "SELECT payload FROM app.read_run_results(%s::uuid,%s,%s,%s)",
            (str(UUID(run_id)), dataset, offset, limit),
        )
        return [row["payload"] for row in cur.fetchall()]

    return transaction(action)


def get_run(run_id):
    def action(cur):
        cur.execute(
            "SELECT * FROM mart.experiment_runs WHERE run_id=%s", (str(UUID(run_id)),)
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Расчёт не найден")
        return dict(row)

    return transaction(action)


def get_code_version(code_version):
    if len(code_version) != 64 or any(
        char not in "0123456789abcdef" for char in code_version
    ):
        raise ValueError("Некорректная версия кода")

    def action(cur):
        cur.execute(
            "SELECT files,encoding FROM mart.code_versions WHERE code_version=%s",
            (code_version,),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Версия кода не найдена")
        if row["encoding"] == "utf8":
            return row["files"]
        if row["encoding"] != "zlib+base64":
            raise ValueError("Неподдерживаемый формат архива исходников")
        return {
            name: zlib.decompress(base64.b64decode(content)).decode("utf-8")
            for name, content in row["files"].items()
        }

    return transaction(action)


def read_logs(job_id, after=0, limit=100):
    if after < 0 or not 1 <= limit <= 1000:
        raise ValueError("Некорректные параметры постраничного чтения журнала")

    def action(cur):
        cur.execute(
            "SELECT * FROM app.job_logs WHERE job_id=%s AND log_id>%s ORDER BY log_id LIMIT %s",
            (str(UUID(job_id)), after, limit),
        )
        return [dict(row) for row in cur.fetchall()]

    return transaction(action)


def cancel_queued(job_id):
    def action(cur):
        cur.execute(
            "SELECT app.cancel_calculation(%s) AS cancelled", (str(UUID(job_id)),)
        )
        return cur.fetchone()["cancelled"]

    return transaction(action)


def get_version(version_id):
    def action(cur):
        cur.execute(
            "SELECT * FROM app.portfolio_versions WHERE version_id=%s",
            (str(UUID(version_id)),),
        )
        result = cur.fetchone()
        if result is None:
            raise ValueError("Версия портфеля не найдена")
        return dict(result)

    return transaction(action)


def list_jobs(limit=100):
    def action(cur):
        cur.execute(
            "SELECT * FROM app.jobs ORDER BY created_at DESC LIMIT %s",
            (min(max(int(limit), 1), 1000),),
        )
        return [dict(row) for row in cur.fetchall()]

    return transaction(action)
