"""Общий контракт признаков обученных моделей и рабочего инференса."""

import numpy as np
import pandas as pd

from portfolio_app.cash import session_cash_returns
from portfolio_app.dividends import DividendLedger
from portfolio_app.engine import risk_returns

HORIZON = 21
FEATURES = ["ret1", "ret5", "ret21", "vol20", "vol63", "ma20", "ma63", "volume20"]


def prepare(data, tickers):
    dates = data.calendar
    close = data.prices.pivot(
        index="trading_date", columns="ticker", values="close"
    ).reindex(index=dates, columns=tickers)
    volume = (
        data.prices.pivot(index="trading_date", columns="ticker", values="volume")
        .reindex(index=dates, columns=tickers)
        .fillna(0)
    )
    marks = close.ffill()
    events = data.dividends[data.dividends.ticker.isin(tickers)]
    returns = risk_returns(marks, events, DividendLedger(data.fx))
    index = (1 + returns.fillna(0)).cumprod().where(marks.notna())
    fields = [
        returns,
        index.pct_change(5, fill_method=None),
        index.pct_change(21, fill_method=None),
        returns.rolling(20).std(),
        returns.rolling(63).std(),
        index / index.rolling(20).mean() - 1,
        index / index.rolling(63).mean() - 1,
        (volume / volume.rolling(20).mean().replace(0, np.nan)).clip(0, 20) - 1,
    ]
    values = np.stack([frame.to_numpy() for frame in fields], axis=-1).astype(
        np.float32
    )
    sequences = np.full(
        (len(dates), len(tickers), 20, len(FEATURES)), np.nan, dtype=np.float32
    )
    for position in range(19, len(dates)):
        history = values[position - 19 : position + 1]
        # Было: дни, компании, признаки. Модели нужно: компании, дни, признаки.
        sequences[position] = np.swapaxes(history, 0, 1)
    rates = data.rates.set_index("trading_date").yield_1y_pct.sort_index()
    rf = session_cash_returns(dates, rates)
    cash_index = (1 + rf.fillna(0)).cumprod()
    target = index.shift(-HORIZON) / index - 1
    target = target.sub(cash_index.shift(-HORIZON) / cash_index - 1, axis=0)
    ends = pd.Series(dates, index=dates).shift(-HORIZON)
    return {
        "dates": dates,
        "tickers": tuple(tickers),
        "sequences": sequences,
        "values": values,
        "target": target.to_numpy(),
        "target_ends": ends,
        "cash_index": cash_index.to_numpy(),
        "valid": np.isfinite(sequences).all(axis=(2, 3)),
    }
