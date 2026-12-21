"""Новый производный снимок по официальным свечам с сохранением исходной истории БД."""

import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data_pipeline.moex import load_data_moex
from portfolio_app.data import load_snapshot, save_snapshot
from portfolio_app.math import validate_price_jumps
from portfolio_app.reconciliation import verify_calendar


def refresh_official_fx(data):
    directory = ROOT / "research_runs/fx_verification_20261104"
    directory.mkdir(exist_ok=True)
    frames, report = [], []
    for currency, code in [("USD", "R01235"), ("EUR", "R01239")]:
        file = directory / (currency + ".xml")
        if not file.exists():
            response = requests.get(
                "https://www.cbr.ru/scripts/XML_dynamic.asp",
                params={
                    "date_req1": "01/12/2019",
                    "date_req2": "21/09/2026",
                    "VAL_NM_RQ": code,
                },
                timeout=30,
            )
            response.raise_for_status()
            file.write_bytes(response.content)
        rows = [
            {
                "currency": currency,
                "trading_date": pd.to_datetime(item.attrib["Date"], format="%d.%m.%Y"),
                "rate": float(item.findtext("Value").replace(",", "."))
                / int(item.findtext("Nominal")),
            }
            for item in ET.fromstring(file.read_bytes()).findall("Record")
        ]
        if not rows:
            raise ValueError("Официальный ответ по валютам не содержит наблюдений")
        frame = pd.DataFrame(rows)
        old = data.fx[data.fx.currency == currency].set_index("trading_date").rate
        current = frame.set_index("trading_date").rate
        aligned = (
            current.reindex(current.index.union(old.index)).ffill().reindex(old.index)
        )
        difference = (aligned - old).abs()
        report.append(
            {
                "currency": currency,
                "source": "https://www.cbr.ru/scripts/XML_dynamic.asp",
                "rows": len(frame),
                "changed_observations": int((difference > 1e-8).sum()),
                "max_difference": float(difference.max()),
                "source_sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            }
        )
        frames.append(frame)
    data.fx = pd.concat(frames, ignore_index=True)
    data.metadata["official_fx_verification"] = {
        "sources": report,
        "units": "Рубли за одну единицу валюты; даты действия курсов по правилам ЦБ",
    }
    (directory / "comparison.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )


def main(snapshot):
    data = load_snapshot(snapshot)
    output = ROOT / "research_runs/market_verification_20261104"
    output.mkdir(exist_ok=True)

    def fetch(ticker):
        file = output / (ticker + ".csv")
        if not file.is_file():
            frame = load_data_moex(ticker, "2020-01-01", "2026-09-21")
            frame.to_csv(file, index=False)
        frame = pd.read_csv(file, parse_dates=["begin"])
        frame["trading_date"] = frame["begin"].dt.normalize()
        if ticker == "TCSG":
            factor = next(
                a["price_factor"]
                for a in data.metadata["adjustments"]
                if a["ticker"] == "TCSG"
            )
            frame.loc[frame.trading_date < "2024-11-28", ["open", "close"]] *= factor
        return (
            ticker,
            frame[["ticker", "trading_date", "open", "close", "volume"]],
            hashlib.sha256(file.read_bytes()).hexdigest(),
        )

    frames, report = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for ticker, frame, digest in pool.map(
            fetch, sorted(data.prices.ticker.unique())
        ):
            previous = data.prices[data.prices.ticker == ticker]
            joined = previous.merge(
                frame,
                on=["ticker", "trading_date"],
                suffixes=("_old", "_official"),
                how="outer",
                indicator=True,
            )
            both = joined[joined["_merge"] == "both"]
            changed = (
                ~np.isclose(both.close_old, both.close_official, rtol=1e-10, atol=1e-8)
            ).sum()
            item = {
                "ticker": ticker,
                "rows": len(frame),
                "changed_close_rows": int(changed),
                "added_dates": int((joined["_merge"] == "right_only").sum()),
                "removed_dates": int((joined["_merge"] == "left_only").sum()),
                "max_close_difference": float(
                    (both.close_old - both.close_official).abs().max()
                ),
                "source_sha256": digest,
            }
            print(json.dumps(item), flush=True)
            frames.append(frame)
            report.append(item)
    data.prices = (
        pd.concat(frames, ignore_index=True)
        .sort_values(["ticker", "trading_date"])
        .reset_index(drop=True)
    )
    validate_price_jumps(data.prices)
    verify_calendar(data, ROOT / "research_runs/calendar_verification_20261104")
    data.metadata["official_market_verification"] = {
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "source": "Дневные свечи MOEX ISS, агрегированные справочные цены рынка акций",
        "comparison": report,
        "note": "Единицы цен согласованы с корпоративными действиями; объём из источника; брокерские отчёты об исполнении не используются",
    }
    if "--fx" in sys.argv:
        refresh_official_fx(data)
    result = save_snapshot(data, ROOT / "data_snapshots")
    (output / "comparison.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    (ROOT / "research_runs/final_input_snapshot.txt").write_text(
        str(result), encoding="utf-8"
    )
    print("Снимок с проверенными официальными ценами:", result, flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
