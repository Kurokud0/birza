"""Очередь модельного прогноза. Torch и LightGBM загружаются только в worker."""

import hashlib
import io
import json
from pathlib import Path
from uuid import UUID, uuid4

from psycopg2.extras import Json

from . import service

SCHEMA = """
CREATE TABLE IF NOT EXISTS app.forecast_models (
    model_version TEXT PRIMARY KEY, metadata JSONB NOT NULL,
    weights BYTEA NOT NULL, risk_model TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_forecast_model ON app.forecast_models((1)) WHERE active;
CREATE TABLE IF NOT EXISTS app.model_forecasts (
    forecast_id UUID PRIMARY KEY, source_run_id UUID NOT NULL REFERENCES mart.experiment_runs,
    snapshot_id UUID NOT NULL REFERENCES app.input_snapshots,
    model_version TEXT NOT NULL REFERENCES app.forecast_models,
    signature TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','succeeded','failed')),
    progress DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 1),
    message TEXT NOT NULL DEFAULT 'В очереди', result JSONB, worker_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ, heartbeat TIMESTAMPTZ,
    UNIQUE(source_run_id,signature)
);
CREATE INDEX IF NOT EXISTS model_forecasts_queue ON app.model_forecasts(created_at) WHERE status='queued';
"""


def model_info():
    def read(cur):
        cur.execute(
            "SELECT model_version,metadata FROM app.forecast_models WHERE active"
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Модель ещё не зарегистрирована")
        return dict(row)

    return service.transaction(read)


def load_model(version):
    def read(cur):
        cur.execute(
            "SELECT * FROM app.forecast_models WHERE model_version=%s", (version,)
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Артефакты модели не найдены")
        return dict(row)

    return service.transaction(read)


def register(directory):
    """Однократный импорт собственных исследовательских весов в переносимый NPZ."""
    import numpy as np
    import torch

    from research.features import FEATURES

    root = Path(directory)
    selection = json.loads((root / "selection.json").read_text(encoding="utf-8"))
    if selection["selected"]["TFT"] != "TFT_b2048_scale1.0":
        raise ValueError("Артефакты не соответствуют выбранной конфигурации TFT")
    arrays, hashes = {}, {}
    for seed in [42, 7, 123]:
        file = root / f"TFT_2048_{seed}.pt"
        hashes[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
        # Только собственные фиксированные артефакты исследования; путь не принимается от HTTP-клиента.
        checkpoint = torch.load(file, map_location="cpu", weights_only=False)
        for key, value in checkpoint["state_dict"].items():
            arrays[f"s{seed}_state_{key}"] = value.numpy()
        for key in ["mean", "std", "y_mean", "y_std"]:
            arrays[f"s{seed}_{key}"] = np.asarray(checkpoint[key])
    risk = root / "volatility_80_7.txt"
    chosen = json.loads(
        (root / "volatility_selection.json").read_text(encoding="utf-8")
    )["chosen"]
    if chosen != "LightGBM_80_7_shrink0.5":
        raise ValueError("Не совпала выбранная модель риска")
    hashes[risk.name] = hashlib.sha256(risk.read_bytes()).hexdigest()
    metadata = {
        "name": "TFT-lite · ансамбль 3",
        "risk_name": chosen,
        "seeds": [42, 7, 123],
        "features": FEATURES,
        "sequence_length": 20,
        "horizon_sessions": 21,
        "train_end": "2022-12-30",
        "selection_period": "2023",
        "training_tickers": json.loads(
            (root / "protocol.json").read_text(encoding="utf-8")
        )["tickers"],
        "feature_sha256": hashlib.sha256(
            (Path(__file__).resolve().parents[1] / "research/features.py").read_bytes()
        ).hexdigest(),
        "artifact_sha256": hashes,
        "status": "Экспериментальная модель, подключена по запросу пользователя",
        "validation_note": "Выбрана по портфелю на валидации 2023. Устойчивое превосходство не доказано; ошибка прогноза доходности OOS немного хуже zero-excess.",
    }
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **arrays)
    blob = buffer.getvalue()
    version = hashlib.sha256(
        json.dumps(metadata, sort_keys=True).encode() + blob
    ).hexdigest()

    def write(cur):
        cur.execute("SELECT pg_advisory_xact_lock(28311908)")
        cur.execute("UPDATE app.forecast_models SET active=false WHERE active")
        cur.execute(
            """INSERT INTO app.forecast_models(model_version,metadata,weights,risk_model,active)
                       VALUES(%s,%s,%s,%s,true) ON CONFLICT(model_version) DO UPDATE SET active=true""",
            (version, Json(metadata), blob, risk.read_text(encoding="utf-8")),
        )

    service.transaction(write)
    return version


def enqueue(run_id):
    run_id = str(UUID(run_id))
    run = service.get_run(run_id)
    if run["experiment"] != "application_portfolio":
        raise ValueError("Прогноз доступен для расчёта портфеля")
    model = model_info()
    snapshot = run["config"]["parameters"]["snapshot"]["snapshot_id"]
    code = Path(__file__).with_name("inference.py").read_bytes()
    signature = hashlib.sha256(model["model_version"].encode() + code).hexdigest()
    forecast_id = str(uuid4())

    def write(cur):
        cur.execute(
            """INSERT INTO app.model_forecasts(forecast_id,source_run_id,snapshot_id,model_version,signature)
                       VALUES(%s,%s,%s,%s,%s) ON CONFLICT(source_run_id,signature) DO NOTHING""",
            (forecast_id, run_id, snapshot, model["model_version"], signature),
        )
        cur.execute("SELECT app.retry_forecast(%s,%s)", (run_id, signature))
        cur.execute(
            "SELECT * FROM app.model_forecasts WHERE source_run_id=%s AND signature=%s",
            (run_id, signature),
        )
        return dict(cur.fetchone())

    return service.transaction(write)


def details(forecast_id):
    def read(cur):
        cur.execute(
            "SELECT * FROM app.model_forecasts WHERE forecast_id=%s",
            (str(UUID(forecast_id)),),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Прогноз не найден")
        return dict(row)

    return service.transaction(read)


def work_once():
    worker_id = str(uuid4())

    def claim(cur):
        cur.execute(
            """UPDATE app.model_forecasts SET status='running',worker_id=%s,started_at=now(),heartbeat=now()
                       WHERE forecast_id=(SELECT forecast_id FROM app.model_forecasts WHERE status='queued'
                       ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
            (worker_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    job = service.transaction(claim)
    if job is None:
        return None

    def progress(fraction, message):
        def update(cur):
            cur.execute(
                """UPDATE app.model_forecasts SET progress=%s,message=%s,heartbeat=now()
                           WHERE forecast_id=%s AND worker_id=%s AND status='running' """,
                (fraction, message, job["forecast_id"], worker_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError("Worker потерял право на прогноз")

        service.transaction(update)

    try:
        from .inference import predict_portfolio

        progress(0.05, "Подготовка признаков и загрузка TFT/LightGBM")
        result = predict_portfolio(
            str(job["source_run_id"]),
            str(job["snapshot_id"]),
            str(job["model_version"]),
            progress,
        )

        def finish(cur):
            cur.execute(
                """UPDATE app.model_forecasts SET status='succeeded',progress=1,message='Модельный прогноз готов',
                           result=%s,finished_at=now(),heartbeat=now() WHERE forecast_id=%s AND worker_id=%s AND status='running' """,
                (Json(result), job["forecast_id"], worker_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError("Worker потерял право сохранения прогноза")

        service.transaction(finish)
    except Exception as error:  # noqa: BLE001 — сохраняем любой сбой фонового инференса
        message = str(error)[:3000]

        def fail(cur):
            cur.execute(
                """UPDATE app.model_forecasts SET status='failed',message=%s,finished_at=now(),heartbeat=now()
                           WHERE forecast_id=%s AND worker_id=%s AND status='running' """,
                (message, job["forecast_id"], worker_id),
            )

        service.transaction(fail)
    return str(job["forecast_id"])


if __name__ == "__main__":
    from portfolio_app.cli import RussianArgumentParser

    parser = RussianArgumentParser(
        description="Регистрация проверенных локальных моделей"
    )
    parser.add_argument(
        "directory", help="Каталог артефактов завершённого исследования"
    )
    service.initialize()
    print(register(parser.parse_args().directory))
