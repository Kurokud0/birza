"""Инференс сохранённых TFT/LightGBM и перевод сигнала в стоимость текущего состава."""

import hashlib
import io
from pathlib import Path

import numpy as np
import pandas as pd

from . import service
from .forecast import load_model
from .input_store import load_database_snapshot


def ensemble_predict(bundle, sequences):
    import torch

    from research.models import TFTLiteReturnModel

    torch.set_num_threads(1)
    estimates = []
    with np.load(io.BytesIO(bytes(bundle["weights"])), allow_pickle=False) as arrays:
        for seed in bundle["metadata"]["seeds"]:
            model = TFTLiteReturnModel(len(bundle["metadata"]["features"]))
            state = {}
            for name in model.state_dict():
                key = f"s{seed}_state_{name}"
                weights = np.array(arrays[key], copy=True)
                state[name] = torch.from_numpy(weights)
            model.load_state_dict(state)
            model.eval()
            mean, std = arrays[f"s{seed}_mean"], arrays[f"s{seed}_std"]
            x = np.clip((sequences - mean) / std, -8, 8).astype(np.float32)
            chunks = []
            with torch.inference_mode():
                for left in range(0, len(x), 1024):
                    chunks.append(
                        model(torch.from_numpy(x[left : left + 1024])).numpy()
                    )
            estimates.append(
                np.concatenate(chunks) * float(arrays[f"s{seed}_y_std"])
                + float(arrays[f"s{seed}_y_mean"])
            )
    return np.mean(estimates, axis=0), np.stack(estimates)


def portfolio_risk(values, position, weights, annual_vol):
    from sklearn.covariance import LedoitWolf

    active = weights > 1e-12
    history = values[max(0, position - 125) : position + 1, active, 0]
    history = history[np.isfinite(history).all(axis=1)]
    if len(history) < 60:
        raise ValueError("Недостаточно совместной истории для риска портфеля")
    cov = LedoitWolf().fit(history).covariance_
    scales = np.sqrt(np.maximum(np.diag(cov), 1e-16))
    correlation = cov / np.outer(scales, scales)
    np.fill_diagonal(correlation, 1)
    exposure = weights[active] * annual_vol[active]
    return max(
        float(np.sqrt(max(0, exposure @ correlation @ exposure)) * np.sqrt(21 / 252)),
        1e-8,
    )


def rf_estimate(data, position):
    dates = data.calendar
    interval = (
        (dates[position] - dates[max(0, position - 63)]).days
        / max(1, min(position, 63))
        * 21
    )
    rate = data.rates[data.rates.trading_date <= dates[position]].iloc[-1].yield_1y_pct
    return float(np.expm1(np.log1p(rate / 100) * interval / 365.25)), max(
        1, round(interval)
    )


def calibration(predicted, actual, sigmas):
    z = (np.asarray(actual) - predicted) / sigmas
    if len(z) < 12:
        raise ValueError(
            "Для калибровки прогноза нужно минимум 12 неперекрывающихся 21-сессионных исходов"
        )
    checks = []
    for i in range(8, len(z)):
        q = np.quantile(z[:i], [0.1, 0.5, 0.9])
        interval = predicted[i] + q * sigmas[i]
        checks.append(
            {
                "covered": bool(interval[0] <= actual[i] <= interval[2]),
                "absolute_error": float(abs(actual[i] - interval[1])),
            }
        )
    return np.quantile(z, [0.1, 0.5, 0.9]), {
        "calibration_origins": len(z),
        "forward_checks": len(checks),
        "coverage80": float(np.mean([row["covered"] for row in checks])),
        "mae_return": float(np.mean([row["absolute_error"] for row in checks])),
        "note": "Оценка текущего фиксированного состава, не результат стратегии перебалансировки и не гарантия покрытия",
    }


def predict_portfolio(run_id, snapshot_id, model_version, progress):
    from lightgbm import Booster

    from research.features import prepare

    bundle = load_model(model_version)
    feature_file = Path(__file__).resolve().parents[1] / "research/features.py"
    if (
        hashlib.sha256(feature_file.read_bytes()).hexdigest()
        != bundle["metadata"]["feature_sha256"]
    ):
        raise ValueError(
            "Контракт признаков изменился: заново зарегистрируйте проверенные артефакты"
        )
    info = service.get_run(run_id)
    config = info["config"]["parameters"]["portfolio"]
    daily = []
    while True:
        page = service.read_results(run_id, "daily", len(daily), 1000)
        daily.extend(page)
        if len(page) < 1000:
            break
    last = daily[-1]
    anchor = pd.Timestamp(last["date"]).normalize()
    data = load_database_snapshot(snapshot_id)
    if anchor != data.calendar.max():
        raise ValueError("Прогноз требует расчёта по последней дате входного снимка")
    tickers = tuple(config["tickers"])
    n = len(tickers)
    held = service.read_results(run_id, "weights", (len(daily) - 1) * n, 1000)
    by_ticker = {row["ticker"]: row["weight"] for row in held}
    weights = np.array([by_ticker[t] for t in tickers], float)
    nav = float(last["nav"])
    cash_weight = float(last["cash"]) / nav
    receivable_weight = float(last["dividend_receivable"]) / nav
    if abs(weights.sum() + cash_weight + receivable_weight - 1) > 1e-8:
        raise ValueError("Не сошёлся баланс исходного портфеля")
    if not (weights > 1e-12).any():
        raise ValueError("В портфеле нет акций для прогнозирования TFT")
    panel = prepare(data, tickers)
    latest = len(data.calendar) - 1
    last_quotes = data.prices.groupby("ticker").trading_date.max()
    fresh = np.array(
        [
            last_quotes.get(t, pd.Timestamp.min) >= data.calendar[max(0, latest - 5)]
            for t in tickers
        ]
    )
    available = panel["valid"][latest] & fresh
    active = (weights > 1e-12) & available
    if not active.any():
        raise ValueError("Нет акций со свежими признаками для модельного прогноза")
    # Непрогнозируемые позиции остаются отдельной условной суммой, не доходом модели.
    modeled_weights = np.where(active, weights, 0)
    positions = [
        p
        for p in range(max(82, latest - 504), latest - 20, 21)
        if panel["valid"][p, active].all()
        and np.isfinite(panel["target"][p, active]).all()
    ]
    positions.append(latest)
    progress(0.25, "TFT-lite: инференс трёх обученных моделей")
    sequences = panel["sequences"][positions]
    valid = np.isfinite(sequences).all(axis=(2, 3))
    forecasts = np.full(valid.shape, np.nan)
    forecasts[valid] = ensemble_predict(bundle, sequences[valid])[0]
    progress(0.55, "LightGBM: прогноз риска и проверка исторических ошибок")
    raw = panel["values"][positions]
    booster = Booster(model_str=bundle["risk_model"])
    risk = np.full(valid.shape, np.nan)
    risk[valid] = 0.5 * np.clip(
        raw[:, :, 4][valid] * np.sqrt(252), 0.05, 1.5
    ) + 0.5 * np.clip(np.exp(booster.predict(raw[valid], num_threads=1)), 0.05, 1.5)
    predicted, actual, sigmas = [], [], []
    for j, p in enumerate(positions[:-1]):
        try:
            sigma = portfolio_risk(panel["values"], p, modeled_weights, risk[j])
        except ValueError:
            continue
        rf, _ = rf_estimate(data, p)
        realized_rf = panel["cash_index"][p + 21] / panel["cash_index"][p] - 1
        predicted.append(
            float(
                weights[active] @ forecasts[j, active]
                + (modeled_weights.sum() + cash_weight) * rf
            )
        )
        actual.append(
            float(
                weights[active] @ panel["target"][p, active]
                + (modeled_weights.sum() + cash_weight) * realized_rf
            )
        )
        sigmas.append(sigma)
    q, diagnostics = calibration(
        np.array(predicted), np.array(actual), np.array(sigmas)
    )
    sigma = portfolio_risk(panel["values"], latest, modeled_weights, risk[-1])
    rf, days = rf_estimate(data, latest)
    raw_return = float(
        weights[active] @ forecasts[-1, active]
        + (modeled_weights.sum() + cash_weight) * rf
    )
    bounds = raw_return + q * sigma
    if not np.isfinite(bounds).all() or bounds[0] <= -1:
        raise ValueError("Неустойчивый модельный диапазон")
    end = anchor + pd.Timedelta(days=days)
    points = [
        {"date": str(anchor.date()), "central": nav, "lower": nav, "upper": nav},
        {
            "date": str(end.date()),
            "central": float(nav * (1 + bounds[1])),
            "lower": float(nav * (1 + bounds[0])),
            "upper": float(nav * (1 + bounds[2])),
        },
    ]
    estimates = []
    for i, ticker in enumerate(tickers):
        estimates.append(
            {
                "ticker": ticker,
                "weight": float(weights[i]),
                "expected_excess_return_21": float(forecasts[-1, i])
                if available[i]
                else None,
                "expected_total_return_21": float(forecasts[-1, i] + rf)
                if available[i]
                else None,
                "volatility_annual": float(risk[-1, i]) if available[i] else None,
                "seen_in_training": ticker in bundle["metadata"]["training_tickers"],
                "last_quote": str(last_quotes[ticker].date()),
                "unavailable_reason": None
                if available[i]
                else "Нет свежих котировок или полного окна признаков",
            }
        )
    progress(0.9, "Сохранение модельного прогноза")
    return {
        "method": "TFT_ensemble_LightGBM_calibrated_v1",
        "model_version": model_version,
        "model": bundle["metadata"],
        "as_of": str(anchor.date()),
        "horizon_sessions": 21,
        "estimated_end_date": str(end.date()),
        "initial_nav": nav,
        "raw_return": raw_return,
        "central_return": float(bounds[1]),
        "portfolio_volatility_21": sigma,
        "rf_return_assumed": rf,
        "modeled_stock_weight": float(modeled_weights.sum()),
        "unmodeled_weight": float(weights[~available].sum()),
        "points": points,
        "assets": estimates,
        "diagnostics": diagnostics,
        "inference_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "assumptions": "Прогноз текущего состава без новых сделок. TFT прогнозирует избыточную полную доходность на 21 сессию. "
        "Ставка фиксирована на последнем известном уровне; невыплаченные дивиденды не приносят проценты. "
        "Центр и диапазон скорректированы по историческим ошибкам; FX требований предполагается неизменным. "
        "Дата окончания ориентировочная. Линия только соединяет текущую оценку с прогнозом, промежуточные дни не предсказываются.",
    }
