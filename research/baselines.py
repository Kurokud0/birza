"""Сравнение простых стратегий по последовательным календарным периодам."""

import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pandas as pd

from portfolio_app.config import PortfolioConfig
from portfolio_app.data import load_snapshot
from portfolio_app.engine import calculate


def compare_baselines(
    snapshot_directory,
    tickers,
    windows,
    output_root="research_runs",
    return_mode="price_only",
):
    data = load_snapshot(snapshot_directory)
    rows = []
    for start, end in windows:
        base = PortfolioConfig(tuple(tickers), start, end, return_mode=return_mode)
        variants = [
            ("RF", "rf_only", 0),
            ("equal_20", "equal_weight", 0.2),
            ("equal_50", "equal_weight", 0.5),
            ("equal_80", "equal_weight", 0.8),
            ("min_variance_50", "min_variance", 0.5),
        ]
        for name, method, exposure in variants:
            config = replace(base, method=method, preset="custom", exposure=exposure)
            frames = calculate(config, data)
            rows.append(
                {
                    "start": start,
                    "end": end,
                    "strategy": name,
                    **frames["metrics"].iloc[0].to_dict(),
                }
            )
    directory = Path(output_root) / str(uuid4())
    directory.mkdir(parents=True)
    result = pd.DataFrame(rows)
    result.to_csv(directory / "baseline_comparison.csv", index=False)
    (directory / "protocol.json").write_text(
        json.dumps(
            {
                "snapshot": data.metadata,
                "windows": windows,
                "tickers": list(tickers),
                "parameters": base.to_dict(),
                "mode": return_mode,
                "selection": "Без подбора и внедрения стратегий; общий движок, издержки и календарь для всех вариантов",
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    return result, directory.resolve()
