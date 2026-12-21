"""Обновление входов приложения с сохранением проверенного исторического участка."""

import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import pandas as pd
import requests

from portfolio_app import service
from portfolio_app.config import PortfolioConfig
from portfolio_app.data import save_snapshot, validate_dividends
from portfolio_app.input_store import load_database_snapshot
from portfolio_app.settings import TICKERS
from portfolio_app.sources import download_tbank_dividends

from .moex import load_data_index, load_data_moex, save_index_to_raw, save_to_raw
from .rf_history import UPSERT_SQL, fetch_month, month_chunks

ROOT = Path(__file__).resolve().parents[1]


def append_history(old, fresh, keys, values, cutoff):
    """Сравнивает пересечение; проверенный участок не перезаписывается."""
    if fresh.duplicated(keys).any():
        raise ValueError("В новом ответе источника повторяются даты")
    for column in values:
        fresh[column] = pd.to_numeric(fresh[column], errors="raise")
        if not np.isfinite(fresh[column]).all():
            raise ValueError("Источник вернул нечисловое значение")
    overlap = old.merge(fresh, on=keys, suffixes=("_old", "_new"))
    for column in values:
        if not np.allclose(
            overlap[column + "_old"], overlap[column + "_new"], rtol=1e-8, atol=1e-8
        ):
            raise ValueError(
                f"Источник пересмотрел проверенную историю: {column}. Нужна сверка"
            )
    added = fresh[fresh.trading_date > pd.Timestamp(cutoff)]
    return (
        pd.concat([old, added], ignore_index=True)
        .sort_values(keys)
        .reset_index(drop=True)
    )


def fetch_fx(start, end, directory):
    rows = []
    for currency, code in [("USD", "R01235"), ("EUR", "R01239")]:
        response = requests.get(
            "https://www.cbr.ru/scripts/XML_dynamic.asp",
            params={
                "date_req1": start.strftime("%d/%m/%Y"),
                "date_req2": end.strftime("%d/%m/%Y"),
                "VAL_NM_RQ": code,
            },
            timeout=30,
        )
        response.raise_for_status()
        (directory / f"fx_{currency}.xml").write_bytes(response.content)
        root = ET.fromstring(response.content)
        if root.tag != "ValCurs":
            raise ValueError("ЦБ вернул неожиданный ответ по валюте")
        for item in root.findall("Record"):
            rows.append(
                {
                    "currency": currency,
                    "trading_date": pd.to_datetime(
                        item.attrib["Date"], format="%d.%m.%Y"
                    ),
                    "rate": float(item.findtext("Value").replace(",", "."))
                    / int(item.findtext("Nominal")),
                }
            )
    if not rows:
        raise ValueError("Не получены новые официальные курсы валют")
    return pd.DataFrame(rows)


def provider_dividends(data, directory, end, progress, cutoff):
    """Сверяет историческое пересечение API и добавляет новые события.

    Новый участок имеет уровень проверки одного провайдера, а не независимого реестра.
    Пустой или некорректный ответ вместо явного массива событий не принимается.
    """
    start = data.calendar.min().date().isoformat()
    query_end = (end + timedelta(days=31)).isoformat()
    tickers = sorted(data.prices.ticker.unique())
    source = download_tbank_dividends(tickers, start, query_end, directory)
    expected = data.dividends.copy()
    if not expected.empty and "record_date" not in expected:
        raise ValueError("Для сверки старых дивидендов нужны даты реестра")
    all_groups, fresh_rows, source_hashes = {}, [], {}
    for ticker in tickers:
        file = source / f"{ticker}.json"
        document = json.loads(file.read_text(encoding="utf-8"))
        events = document["response"].get("dividends")
        if not isinstance(events, list):
            raise ValueError(f"Не получен явный массив дивидендов для {ticker}")  # noqa: TRY004 — ошибка внешнего источника
        source_hashes[ticker] = hashlib.sha256(file.read_bytes()).hexdigest()
        for event in events:
            record = pd.Timestamp(event["recordDate"][:10])
            money = event["dividendNet"]
            amount = int(money["units"]) + int(money.get("nano", 0)) / 1e9
            currency = money["currency"].upper()
            if amount <= 0 or not np.isfinite(amount):
                raise ValueError(f"Некорректная сумма дивиденда {ticker}")
            key = (ticker, record.date().isoformat(), currency)
            all_groups[key] = all_groups.get(key, 0) + amount
            if record <= cutoff:
                continue
            if not event.get("lastBuyDate") or not event.get("paymentDate"):
                raise ValueError(f"Неизвестны даты права или выплаты для {ticker}")
            last_buy = pd.Timestamp(event["lastBuyDate"][:10])
            if last_buy <= cutoff and record > cutoff:
                # Такие начисления должны уже присутствовать в исходном снимке.
                if (
                    expected.empty
                    or not (
                        (expected.ticker == ticker)
                        & (pd.to_datetime(expected.record_date) == record)
                    ).any()
                ):
                    raise ValueError(
                        f"Обнаружено пропущенное событие на границе снимка: {ticker}"
                    )
                continue
            if last_buy > pd.Timestamp(end):
                continue
            if last_buy not in data.calendar:
                raise ValueError(
                    f"Последний день покупки {ticker} отсутствует в календаре"
                )
            position = data.calendar.searchsorted(last_buy, side="right")
            if position == len(data.calendar):
                continue  # Дата без дивиденда ещё не наступила в снимке.
            ex_date = data.calendar[position]
            if ex_date <= cutoff:
                continue
            payment = pd.Timestamp(event["paymentDate"][:10])
            fresh_rows.append(
                {
                    "event_id": str(
                        uuid5(
                            NAMESPACE_URL,
                            f"Birza:{key}:{ex_date.date()}:{payment.date()}:{amount}",
                        )
                    ),
                    "ticker": ticker,
                    "record_date": record,
                    "ex_date": ex_date,
                    "payment_date": payment,
                    "amount": amount,
                    "currency": currency,
                    "source": document["source"],
                    "payment_convention": "Дата выплаты провайдера; брокерское зачисление не моделируется",
                }
            )
    if not expected.empty:
        expected["record_date"] = pd.to_datetime(expected.record_date).dt.strftime(
            "%Y-%m-%d"
        )
        expected_groups = (
            expected.groupby(["ticker", "record_date", "currency"])
            .amount.sum()
            .to_dict()
        )
        for key, amount in expected_groups.items():
            tolerance = 0.00500001 if key[2] == "RUB" else 0.000001
            if key not in all_groups or abs(all_groups[key] - amount) > tolerance:
                raise ValueError(
                    f"Пересмотрены исторические дивиденды {key[0]} за {key[1]}"
                )
        for key in all_groups:
            if (
                start <= key[1] <= cutoff.date().isoformat()
                and key not in expected_groups
            ):
                raise ValueError(
                    f"Найдено ранее отсутствовавшее историческое событие {key[0]} за {key[1]}"
                )
    appended = pd.DataFrame(fresh_rows)
    dividends = (
        pd.concat([data.dividends, appended], ignore_index=True)
        if fresh_rows
        else data.dividends.copy()
    )
    validate_dividends(dividends)
    if dividends.event_id.duplicated().any():
        raise ValueError("Повторяющиеся дивидендные события в ответе провайдера")
    coverage = {}
    for ticker in tickers:
        previous = data.metadata["dividend_coverage"][ticker]
        if not previous.get("verified") or previous["end"] < cutoff.date().isoformat():
            raise ValueError("Не подтверждён исторический участок дивидендов")
        coverage[ticker] = {
            **previous,
            "end": end.isoformat(),
            "level": "API Т-Банка; историческое пересечение сверено с исходным проверенным снимком",
            "source_sha256": source_hashes[ticker],
        }
    progress(
        0.85,
        f"Дивиденды проверены: {len(tickers)} компаний, новых событий {len(fresh_rows)}",
    )
    return dividends, coverage, source_hashes


def refresh_snapshot(base_id, target, progress, update_id):
    data = load_database_snapshot(base_id)
    cutoff = data.calendar.max()
    missing = sorted(set(TICKERS) - set(data.prices.ticker.unique()))
    if missing:
        raise ValueError(
            "Для новых компаний сначала нужен снимок с проверенной историей цен и дивидендов: "
            + ", ".join(missing)
        )
    if pd.Timestamp(target) <= cutoff:
        return {
            "status": "succeeded",
            "path": service.snapshot_path(base_id),
            "existing_snapshot_id": base_id,
            "data_end": cutoff.date(),
            "message": "Данные уже обновлены до последней завершённой сессии",
        }
    directory = ROOT / "research_runs" / "data_updates" / update_id
    directory.mkdir(parents=True, exist_ok=True)
    start = (cutoff - timedelta(days=14)).date()
    fresh_prices, raw_prices = [], []
    tickers = sorted(data.prices.ticker.unique())
    for index, ticker in enumerate(tickers):
        frame = load_data_moex(ticker, str(start), str(target))
        if not frame.empty:
            if (frame.high < frame[["open", "close", "low"]].max(axis=1)).any() or (
                frame.low > frame[["open", "close", "high"]].min(axis=1)
            ).any():
                raise ValueError(f"Некорректный диапазон OHLC для {ticker}")
            frame.to_csv(directory / f"{ticker}.csv", index=False)
            raw_prices.append(frame)
            frame = frame.rename(columns={"begin": "trading_date"})
            frame.trading_date = pd.to_datetime(frame.trading_date).dt.normalize()
            fresh_prices.append(
                frame[["ticker", "trading_date", "open", "close", "volume"]]
            )
        progress(0.05 + 0.4 * (index + 1) / len(tickers), f"Котировки: {ticker}")
    if not fresh_prices:
        raise ValueError("MOEX не вернула котировки")
    fresh = pd.concat(fresh_prices, ignore_index=True)
    index_frame = load_data_index("IMOEX", str(start), str(target))
    if index_frame.empty:
        raise ValueError("Не получен календарь по индексу MOEX")
    index_frame.to_csv(directory / "IMOEX.csv", index=False)
    sessions = (
        pd.DatetimeIndex(pd.to_datetime(index_frame.trading_date))
        .union(pd.DatetimeIndex(fresh.loc[fresh.ticker == "SBER", "trading_date"]))
        .unique()
        .sort_values()
    )
    new_sessions = sessions[sessions > cutoff]
    if new_sessions.empty:
        return {
            "status": "succeeded",
            "path": service.snapshot_path(base_id),
            "existing_snapshot_id": base_id,
            "data_end": cutoff.date(),
            "message": "Новых завершённых торговых сессий нет",
        }
    end = new_sessions.max().date()
    if (pd.Timestamp(target) - new_sessions.max()).days > 7:
        raise ValueError(
            "Источник вернул устаревший календарь; новый снимок не опубликован"
        )
    data.prices = append_history(
        data.prices,
        fresh,
        ["ticker", "trading_date"],
        ["open", "close", "volume"],
        cutoff,
    )
    # Участок из исходного снимка сохраняется без повторной нормализации.
    data.calendar = data.calendar.union(new_sessions).sort_values()
    if not data.prices.trading_date.isin(data.calendar).all():
        raise ValueError("Свечи выходят за пределы официального календаря SBER/IMOEX")
    progress(0.5, "Календарь сессий проверен; загрузка ставки ЦБ")
    rate_parts = []
    with requests.Session() as session:
        for left, right in month_chunks(start, end):
            part = fetch_month(session, left, right)
            if not part.empty:
                rate_parts.append(part)
    if not rate_parts:
        raise ValueError("ЦБ не вернул ставку на один год")
    fresh_rates = pd.concat(rate_parts, ignore_index=True)
    fresh_rates.trading_date = pd.to_datetime(fresh_rates.trading_date)
    if (fresh_rates.yield_1y_pct <= -100).any() or (
        pd.Timestamp(end) - fresh_rates.trading_date.max()
    ).days > 7:
        raise ValueError("Ставки некорректны или устарели")
    fresh_rates.to_csv(directory / "rates.csv", index=False)
    data.rates = append_history(
        data.rates,
        fresh_rates,
        ["trading_date"],
        ["yield_1y_pct"],
        data.rates.trading_date.max(),
    )
    progress(0.6, "Ставка загружена; загрузка официальных курсов валют")
    fresh_fx = fetch_fx(start, end, directory)
    if data.fx is None:
        raise ValueError("Нет исходной проверенной истории валют")
    data.fx = append_history(
        data.fx, fresh_fx, ["currency", "trading_date"], ["rate"], cutoff
    )
    for currency in ["USD", "EUR"]:
        frame = data.fx[data.fx.currency == currency]
        if (
            frame.empty
            or (frame.rate <= 0).any()
            or (pd.Timestamp(end) - frame.trading_date.max()).days > 7
        ):
            raise ValueError(f"Некорректный или устаревший курс {currency}")
    progress(0.65, "Загрузка и сверка дивидендов Т-Банка")
    warning = None
    try:
        dividends, coverage, hashes = provider_dividends(
            data, directory, end, progress, cutoff
        )
        data.dividends = dividends
        data.metadata["dividend_coverage"] = coverage
        data.metadata["dividend_update"] = {
            "source": "Т-Банк API",
            "sha256": hashes,
            "scope": "Новый участок — данные одного провайдера; историческое пересечение проверено по исходному снимку",
        }
    except (ValueError, RuntimeError, KeyError, requests.RequestException) as error:
        warning = "Нужна проверка дивидендов: " + str(error)
    data.metadata = {
        **data.metadata,
        "parent_snapshot_id": base_id,
        "refresh_status": "needs_review" if warning else "ready",
        "updated_at": datetime.now(UTC).isoformat(),
        "available_through": end.isoformat(),
        "calendar_verification": {
            "method": "Сохранённый календарь плюс официальные новые свечи SBER/IMOEX"
        },
        "update_sources": {
            "prices": "MOEX ISS",
            "rates": "ЦБ, бескупонная доходность 1 год",
            "fx": "ЦБ XML_dynamic",
        },
        "update_id": update_id,
        "incremental_update": {
            "start": (cutoff + timedelta(days=1)).date().isoformat(),
            "end": end.isoformat(),
            "historical_verification": base_id,
            "source_files": {
                str(path.relative_to(directory)): hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                for path in directory.rglob("*")
                if path.is_file()
            },
        },
    }
    # Проверка цены, размерностей, календаря, дивидендов и денежной кривой до публикации.
    from portfolio_app.cash import CashCurve

    config = PortfolioConfig(
        tuple(tickers),
        str(data.calendar[1].date()),
        str(end),
        return_mode="price_only" if warning else "total_return",
    )
    data.validate(config)
    CashCurve(
        cutoff, pd.Timestamp(end), data.rates.set_index("trading_date").yield_1y_pct
    ).growth(cutoff, pd.Timestamp(end))
    progress(0.9, "Проверки завершены; сохранение источников в БД")
    # Загрузка исходников повторяема; прежние снимки и результаты не меняются.
    for frame in raw_prices:
        save_to_raw(frame)
    save_index_to_raw(index_frame)
    from .cbr import save_currency_to_raw, save_zcyc_to_raw

    # Курс действует до следующей публикации ЦБ, в том числе в выходные.
    for currency, code in [("USD", "R01235"), ("EUR", "R01239")]:
        series = data.fx[data.fx.currency == currency].set_index("trading_date").rate
        dates = pd.date_range(start, end)
        effective = (
            series.reindex(series.index.union(dates))
            .sort_index()
            .ffill()
            .reindex(dates)
        )
        if effective.isna().any():
            raise ValueError(f"Нет известного курса {currency} на начало периода")
        save_currency_to_raw(
            pd.DataFrame(
                {
                    "date": dates,
                    "currency": currency,
                    "currency_id": code,
                    "value": effective.to_numpy(),
                }
            )
        )
    curve_rows = fresh_rates.rename(
        columns={"trading_date": "date", "yield_1y_pct": "yield_percent"}
    ).copy()
    curve_rows["maturity_years"] = 1.0
    save_zcyc_to_raw(curve_rows)
    from data_pipeline import transform

    transform.main()

    def save_rates(cur):
        rows = [
            (
                row.trading_date.date(),
                float(row.yield_1y_pct),
                float(np.expm1(np.log1p(row.yield_1y_pct / 100) / 252)),
                "CBR_ZCYC_1Y",
            )
            for row in fresh_rates.itertuples()
            if row.trading_date > cutoff
        ]
        if rows:
            cur.executemany(UPSERT_SQL, rows)
        cur.executemany(
            """INSERT INTO core.currency_rates(currency,date,value) VALUES(%s,%s,%s)
                           ON CONFLICT(currency,date) DO UPDATE SET value=EXCLUDED.value""",
            [
                (row.currency, row.trading_date.date(), float(row.rate))
                for row in fresh_fx.itertuples()
                if row.trading_date > cutoff
            ],
        )

    service.transaction(save_rates)
    path = save_snapshot(data, service.DATA_ROOT)
    return {
        "status": "needs_review" if warning else "succeeded",
        "path": path,
        "data_end": end,
        "message": warning
        or f"Данные обновлены по {end.strftime('%d.%m.%Y')}. Новый снимок готов",
    }
