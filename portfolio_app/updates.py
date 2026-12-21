"""Очередь обновления входных данных. Публикация снимка и итог задания атомарны."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg2.errors import CheckViolation

from . import service

SCHEMA = """
CREATE TABLE IF NOT EXISTS app.data_updates (
    update_id UUID PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','succeeded','needs_review','failed','cancelled')),
    progress DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 1),
    base_snapshot_id UUID NOT NULL REFERENCES app.input_snapshots,
    snapshot_id UUID REFERENCES app.input_snapshots,
    target_date DATE NOT NULL, data_end DATE, candidate_path TEXT,
    message TEXT NOT NULL DEFAULT 'В очереди', worker_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ, heartbeat TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_data_update
    ON app.data_updates ((1)) WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS app.data_update_logs (
    log_id BIGSERIAL PRIMARY KEY, update_id UUID NOT NULL REFERENCES app.data_updates,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS data_update_logs_update_idx ON app.data_update_logs(update_id,log_id);
"""


def enqueue():
    target = datetime.now(ZoneInfo("Europe/Moscow")).date() - timedelta(days=1)

    def create(cur):
        cur.execute(
            "SELECT app.enqueue_data_update(%s,%s) AS update_id", (str(uuid4()), target)
        )
        return str(cur.fetchone()["update_id"])

    try:
        return service.transaction(create)
    except CheckViolation as error:
        raise ValueError(error.diag.message_primary) from None


def list_updates():
    def read(cur):
        cur.execute("SELECT * FROM app.data_updates ORDER BY created_at DESC LIMIT 50")
        return [dict(row) for row in cur.fetchall()]

    return service.transaction(read)


def details(update_id):
    update_id = str(UUID(update_id))

    def read(cur):
        cur.execute("SELECT * FROM app.data_updates WHERE update_id=%s", (update_id,))
        row = cur.fetchone()
        if row is None:
            raise ValueError("Обновление не найдено")
        cur.execute(
            "SELECT * FROM app.data_update_logs WHERE update_id=%s ORDER BY log_id LIMIT 1000",
            (update_id,),
        )
        return {"update": dict(row), "logs": [dict(item) for item in cur.fetchall()]}

    return service.transaction(read)


def cancel(update_id):
    def change(cur):
        cur.execute(
            "SELECT app.cancel_data_update(%s) AS cancelled", (str(UUID(update_id)),)
        )
        return cur.fetchone()["cancelled"]

    return service.transaction(change)


def release_stale(update_id):
    """Администратор завершает зависшее обновление."""

    def change(cur):
        cur.execute(
            "SELECT app.release_data_update(%s) AS released", (str(UUID(update_id)),)
        )
        if not cur.fetchone()["released"]:
            raise ValueError("Задание ещё активно или его статус уже изменился")
        return True

    return service.transaction(change)


def work_once():
    worker_id = str(uuid4())

    def claim(cur):
        cur.execute(
            """UPDATE app.data_updates SET status='running',worker_id=%s,started_at=now(),heartbeat=now()
                       WHERE update_id=(SELECT update_id FROM app.data_updates WHERE status='queued'
                       ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
            (worker_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    job = service.transaction(claim)
    if job is None:
        return None
    update_id = str(job["update_id"])

    def progress(fraction, message):
        def write(cur):
            cur.execute(
                """UPDATE app.data_updates SET progress=%s,message=%s,heartbeat=now()
                           WHERE update_id=%s AND status='running' AND worker_id=%s""",
                (fraction, message, update_id, worker_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError("Worker потерял право на обновление")
            cur.execute(
                "INSERT INTO app.data_update_logs(update_id,message) VALUES(%s,%s)",
                (update_id, message),
            )

        service.transaction(write)

    try:
        from data_pipeline.refresh import refresh_snapshot

        from .input_store import register_snapshot

        progress(0, "Начало обновления данных")
        result = refresh_snapshot(
            str(job["base_snapshot_id"]), job["target_date"], progress, update_id
        )

        def finish(cur):
            cur.execute(
                "SELECT status,worker_id FROM app.data_updates WHERE update_id=%s FOR UPDATE",
                (update_id,),
            )
            current = cur.fetchone()
            if current["status"] != "running" or str(current["worker_id"]) != worker_id:
                raise RuntimeError("Worker потерял право публикации снимка")
            snapshot_id = None
            if result["status"] == "succeeded":
                snapshot_id = result.get("existing_snapshot_id") or register_snapshot(
                    result["path"], connection=cur.connection
                )
            cur.execute(
                """UPDATE app.data_updates SET status=%s,progress=1,message=%s,snapshot_id=%s,
                           data_end=%s,candidate_path=%s,finished_at=now(),heartbeat=now() WHERE update_id=%s""",
                (
                    result["status"],
                    result["message"],
                    snapshot_id,
                    result["data_end"],
                    str(result["path"]),
                    update_id,
                ),
            )
            cur.execute(
                "INSERT INTO app.data_update_logs(update_id,message) VALUES(%s,%s)",
                (update_id, result["message"]),
            )

        service.transaction(finish)
    except Exception as error:  # noqa: BLE001 — фоновое задание должно сохранить итог любого сбоя
        message = f"{type(error).__name__}: {error}"[:3000]

        def fail(cur):
            cur.execute(
                """UPDATE app.data_updates SET status='failed',message=%s,finished_at=now(),heartbeat=now()
                           WHERE update_id=%s AND status='running' AND worker_id=%s RETURNING update_id""",
                (message, update_id, worker_id),
            )
            if cur.fetchone():
                cur.execute(
                    "INSERT INTO app.data_update_logs(update_id,message) VALUES(%s,%s)",
                    (update_id, message),
                )

        service.transaction(fail)
    return update_id
