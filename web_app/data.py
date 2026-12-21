"""Небольшие запросы для экранов и проверка настроек перед постановкой расчёта."""

from dataclasses import fields
from uuid import UUID

from psycopg2.errors import CheckViolation

from portfolio_app import service
from portfolio_app.config import PortfolioConfig
from portfolio_app.settings import COMPANIES


def identifier(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Некорректный идентификатор") from None


def snapshots():
    def read(cur):
        cur.execute("""SELECT snapshot_id, created_at, metadata->'dividend_coverage' AS coverage,
                              metadata->>'refresh_status' AS refresh_status
                       FROM app.input_snapshots ORDER BY created_at DESC""")
        result = []
        for row in cur.fetchall():
            if row.get("refresh_status") == "needs_review":
                continue
            coverage = row["coverage"] or {}
            if coverage and all(item.get("verified") for item in coverage.values()):
                result.append(
                    {
                        "snapshot_id": str(row["snapshot_id"]),
                        "created_at": row["created_at"],
                    }
                )
        return result

    return service.transaction(read)


def catalog(snapshot_id):
    snapshot_id = identifier(snapshot_id)

    def read(cur):
        cur.execute(
            "SELECT metadata FROM app.input_snapshots WHERE snapshot_id=%s",
            (snapshot_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Снимок данных не найден")
        coverage = row["metadata"].get("dividend_coverage", {})
        cur.execute(
            """SELECT payload->>'ticker' AS ticker,
                              min(left(payload->>'trading_date',10)) AS history_start,
                              max(left(payload->>'trading_date',10)) AS history_end,
                              count(*) AS observations
                       FROM app.input_rows WHERE snapshot_id=%s AND dataset='prices'
                       GROUP BY payload->>'ticker' ORDER BY ticker""",
            (snapshot_id,),
        )
        instruments = [dict(item) for item in cur.fetchall()]
        cur.execute(
            """SELECT min(left(payload->>'trading_date',10)) AS start,
                              max(left(payload->>'trading_date',10)) AS end
                       FROM app.input_rows WHERE snapshot_id=%s AND dataset='calendar'""",
            (snapshot_id,),
        )
        period = dict(cur.fetchone())
        cur.execute(
            """SELECT left(payload->>'trading_date',10) AS risk_start
               FROM app.input_rows WHERE snapshot_id=%s AND dataset='calendar'
               ORDER BY payload->>'trading_date' OFFSET 61 LIMIT 1""",
            (snapshot_id,),
        )
        earliest = cur.fetchone()
        period["risk_start"] = earliest["risk_start"] if earliest else None
        for item in instruments:
            item["dividends"] = coverage.get(item["ticker"], {})
        return {"snapshot_id": snapshot_id, "instruments": instruments, **period}

    result = service.transaction(read)
    result["instruments"] = [
        item for item in result["instruments"] if item["ticker"] in COMPANIES
    ]
    for item in result["instruments"]:
        item["name"] = COMPANIES[item["ticker"]]
    return result


def validated_config(payload, source):
    if not isinstance(payload, dict):
        raise ValueError("Настройки портфеля должны быть объектом JSON")  # noqa: TRY004 — ошибка входного JSON
    allowed = {field.name for field in fields(PortfolioConfig)}
    if set(payload) - allowed:
        raise ValueError("В настройках есть неизвестные поля")
    tickers = payload.get("tickers")
    if (
        not isinstance(tickers, list)
        or not tickers
        or not all(isinstance(item, str) for item in tickers)
    ):
        raise ValueError("Выберите компании из каталога")
    numbers = [
        "capital",
        "exposure",
        "max_weight",
        "commission",
        "slippage",
        "dividend_tax",
        "lookback",
        "rebalance_sessions",
    ]
    for key in numbers:
        value = payload.get(key)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ValueError("Числовые настройки должны содержать числа")
    values = dict(payload)
    if values.get("preset", "balanced") != "custom":
        values["exposure"] = None
    try:
        config = PortfolioConfig(**values)
    except TypeError:
        raise ValueError("Заполните компании и период расчёта") from None
    except (AttributeError, OverflowError):
        raise ValueError("Некорректный формат настроек") from None
    instruments = {item["ticker"]: item for item in source["instruments"]}
    if not set(config.tickers).issubset(instruments):
        raise ValueError("В выбранном снимке нет одной из компаний")
    if not source["start"] < config.start < config.end <= source["end"]:
        raise ValueError(
            "Период должен входить в историю снимка; перед началом нужна хотя бы одна сессия"
        )
    if config.method == "min_variance" and (
        not source.get("risk_start") or config.start < source["risk_start"]
    ):
        raise ValueError(
            "Для минимальной дисперсии нужна история минимум 60 доходностей до начала расчёта"
        )
    if config.return_mode == "total_return" and config.exposure > 0:
        for ticker in config.tickers:
            item = instruments[ticker]["dividends"]
            if (
                not item.get("verified")
                or item.get("start", "9999") > config.start
                or item.get("end", "0000") < config.end
            ):
                raise ValueError(f"Не подтверждено дивидендное покрытие для {ticker}")
    return config


def portfolio_details(portfolio_id):
    portfolio_id = identifier(portfolio_id)

    def read(cur):
        cur.execute(
            "SELECT * FROM app.portfolios WHERE portfolio_id=%s", (portfolio_id,)
        )
        portfolio = cur.fetchone()
        if portfolio is None:
            raise ValueError("Портфель не найден")
        cur.execute(
            "SELECT * FROM app.portfolio_versions WHERE portfolio_id=%s ORDER BY created_at DESC",
            (portfolio_id,),
        )
        versions = [dict(row) for row in cur.fetchall()]
        cur.execute(
            """SELECT j.* FROM app.jobs j JOIN app.portfolio_versions v USING(version_id)
                       WHERE v.portfolio_id=%s ORDER BY j.created_at DESC LIMIT 100""",
            (portfolio_id,),
        )
        return {
            "portfolio": dict(portfolio),
            "versions": versions,
            "jobs": [dict(row) for row in cur.fetchall()],
        }

    return service.transaction(read)


def delete_portfolio(portfolio_id):
    """Удаляет выбранный портфель и его результаты одной транзакцией."""
    portfolio_id = identifier(portfolio_id)

    def remove(cur):
        cur.execute("SELECT app.delete_portfolio(%s) AS runs_deleted", (portfolio_id,))
        return {"deleted": True, "runs_deleted": cur.fetchone()["runs_deleted"]}

    try:
        return service.transaction(remove)
    except CheckViolation as error:
        raise ValueError(error.diag.message_primary) from None
