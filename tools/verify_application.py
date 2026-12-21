"""Сквозные проверки приложения. Создают отдельные тестовые записи в БД."""

import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from portfolio_app import service, worker
from portfolio_app.cli import RussianArgumentParser
from portfolio_app.config import PortfolioConfig
from portfolio_app.data import load_snapshot
from portfolio_app.engine import calculate
from portfolio_app.input_store import load_database_snapshot
from portfolio_app.settings import TICKERS
from portfolio_app.store import save_experiment
from research.baselines import compare_baselines


def check_concurrent_workers(snapshot_id):
    service.initialize()
    config = PortfolioConfig(
        **{
            **json.loads((ROOT / "examples/portfolio.json").read_text()),
            "tickers": TICKERS,
            "return_mode": "price_only",
        }
    )
    portfolio = service.create_portfolio(
        "Проверка одновременных работников: ценовой режим", config
    )
    second_config = PortfolioConfig(**{**config.to_dict(), "exposure": 0.2})
    new_version = service.add_version(portfolio["portfolio_id"], second_config)
    assert (
        service.get_version(portfolio["version_id"])["config"]["return_mode"]
        == "price_only"
    )
    jobs = [
        service.enqueue(portfolio["version_id"], snapshot_id),
        service.enqueue(new_version, snapshot_id),
    ]
    processes = [
        subprocess.Popen(
            [sys.executable, "-m", "portfolio_app", "work-once"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    claims = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=60)
        if process.returncode:
            raise RuntimeError(stderr)
        claims.append(json.loads(stdout)["job_id"])
    assert len(set(claims)) == 2 and set(claims) == set(jobs), claims
    success, second = [service.get_job(job) for job in jobs]
    assert success["status"] == "succeeded", success
    assert second["status"] == "succeeded", second
    assert service.read_results(str(success["run_id"]), "metrics")
    cancelled = service.enqueue(portfolio["version_id"], snapshot_id)
    assert service.cancel_queued(cancelled)
    assert service.get_job(cancelled)["status"] == "cancelled"
    output = {
        "concurrent_jobs": jobs,
        "claimed_once": claims,
        "states": [success["status"], second["status"]],
        "run_id": str(success["run_id"]),
        "cancelled": cancelled,
    }
    (ROOT / "research_runs/application_integration.json").write_text(
        json.dumps(output, indent=2), encoding="utf-8"
    )
    print(json.dumps(output, indent=2))


def check_full_history(snapshot_id):
    service.initialize()
    raw = json.loads((ROOT / "examples/portfolio.json").read_text())
    config = PortfolioConfig(
        **{
            **raw,
            "tickers": TICKERS,
            "start": "2020-01-10",
            "end": "2026-09-21",
            "return_mode": "total_return",
        }
    )
    portfolio = service.create_portfolio(
        "Проверка полной доходности на согласованных входных данных", config
    )
    job = service.enqueue(portfolio["version_id"], snapshot_id)
    assert worker.work_once() == job
    state = service.get_job(job)
    assert state["status"] == "succeeded", state
    print(
        "Полная доходность за всю историю:",
        service.read_results(str(state["run_id"]), "metrics"),
        flush=True,
    )
    run = service.get_run(str(state["run_id"]))
    sources = service.get_code_version(run["config"]["code_version"])
    assert "local_db.json" not in sources
    assert {
        name: hashlib.sha256(content.encode("utf-8")).hexdigest()
        for name, content in sources.items()
    } == run["config"]["code_sha256"]
    file_frames = calculate(config, load_snapshot(service.snapshot_path(snapshot_id)))
    db_frames = calculate(config, load_database_snapshot(snapshot_id))
    pd.testing.assert_frame_equal(
        file_frames["daily"],
        db_frames["daily"],
        check_exact=False,
        rtol=1e-12,
        atol=1e-8,
    )
    fallback_job = service.enqueue(portfolio["version_id"], snapshot_id)
    with patch.object(
        worker, "snapshot_path", return_value=ROOT / "__missing_input_cache__"
    ):
        assert worker.work_once() == fallback_job
    assert service.get_job(fallback_job)["status"] == "succeeded"
    print("Хеши архива исходников и входы только из БД: проверка пройдена", flush=True)
    # Намеренно вызываем сбой после вставки строк, но до сохранения статуса.
    fault_config = replace(config, start="2023-01-03", end="2023-12-29")
    version = service.add_version(portfolio["portfolio_id"], fault_config)
    fault_job = service.enqueue(version, snapshot_id)
    original = worker.save_experiment

    def fault(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("Искусственный сбой перед атомарным сохранением")

    with patch.object(worker, "save_experiment", side_effect=fault):
        assert worker.work_once() == fault_job
    failed = service.get_job(fault_job)
    assert failed["status"] == "failed" and "Искусственный сбой" in failed["error"], (
        failed
    )

    def count_results(cur):
        cur.execute(
            "SELECT count(*) AS n FROM mart.experiment_runs WHERE config->'parameters'->>'job_id'=%s",
            (fault_job,),
        )
        return cur.fetchone()["n"]

    assert service.transaction(count_results) == 0, (
        "После сбоя транзакции остался частично сохранённый результат"
    )
    print("Атомарный откат после искусственного сбоя: проверка пройдена", flush=True)
    windows = [
        ("2020-05-04", "2020-12-30"),
        ("2021-01-04", "2021-12-30"),
        ("2022-01-03", "2022-12-30"),
        ("2023-01-03", "2023-12-29"),
        ("2024-01-03", "2024-12-30"),
        ("2025-01-03", "2025-12-30"),
        ("2026-01-05", "2026-09-21"),
    ]
    results, directory = compare_baselines(
        service.snapshot_path(snapshot_id),
        config.tickers,
        windows,
        return_mode="total_return",
    )
    protocol = json.loads((directory / "protocol.json").read_text(encoding="utf-8"))
    validation_run_id = save_experiment(
        "baseline_validation_total_return", {"metrics": results}, protocol
    )
    print(
        results[["start", "strategy", "total_return", "max_drawdown"]].to_string(
            index=False
        ),
        flush=True,
    )
    output = {
        "snapshot_id": snapshot_id,
        "portfolio": portfolio,
        "job_id": job,
        "run_id": str(state["run_id"]),
        "fault_job": fault_job,
        "atomic_rollback": True,
        "comparison": str(directory),
        "strategy_periods": len(results),
        "validation_run_id": validation_run_id,
        "code_artifact_verified": True,
        "database_inputs_verified": True,
        "database_only_job": fallback_job,
    }
    (ROOT / "research_runs/full_foundation_verification.json").write_text(
        json.dumps(output, indent=2), encoding="utf-8"
    )
    print(json.dumps(output, indent=2), flush=True)


if __name__ == "__main__":
    parser = RussianArgumentParser(description=__doc__)
    parser.add_argument("snapshot_id", help="Проверенный снимок входных данных")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Также проверить откат, архив исходников и контрольные стратегии",
    )
    args = parser.parse_args()
    check_concurrent_workers(args.snapshot_id)
    if args.full:
        check_full_history(args.snapshot_id)
