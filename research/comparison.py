"""Сравнение моделей по фиксированному протоколу на проверенном снимке без автоматического внедрения."""

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import gymnasium as gym
import numpy as np
import pandas as pd
import torch
from gymnasium import spaces
from sklearn.covariance import LedoitWolf
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from stable_baselines3 import A2C, PPO, SAC
from threadpoolctl import threadpool_limits

from portfolio_app.cli import RussianArgumentParser
from portfolio_app.config import PortfolioConfig
from portfolio_app.data import load_snapshot
from portfolio_app.engine import PortfolioSimulation, calculate
from portfolio_app.math import solve_mean_variance
from portfolio_app.store import save_experiment

from .features import FEATURES, HORIZON, prepare
from .models import LSTMReturnModel, TFTLiteReturnModel

SEEDS = [42, 7, 123]
TRAIN_END = pd.Timestamp("2022-12-30")
VAL_START, VAL_END = "2023-01-03", "2023-12-29"
TEST_START, TEST_END = "2024-01-03", "2026-09-21"
EXPOSURE, CAP = 0.5, 0.1


def capped_weights(scores, available, exposure=EXPOSURE, cap=CAP):
    """Распределяет положительные оценки пропорционально с ограничением абсолютного веса акции."""
    scores = np.asarray(scores, float)
    available = np.asarray(available, bool)
    if available.sum() * cap < exposure - 1e-10:
        raise ValueError("Недостаточно подходящих инструментов")
    weights = np.zeros(len(scores))
    active = available.copy()
    for _ in range(len(scores) + 1):
        remaining = exposure - weights.sum()
        if remaining < 1e-12:
            break
        mass = np.maximum(scores[active], 1e-12)
        proposal = remaining * mass / mass.sum()
        indices = np.flatnonzero(active)
        capped = proposal > cap
        if not capped.any():
            weights[indices] = proposal
            break
        weights[indices[capped]] = cap
        active[indices[capped]] = False
    return weights


def samples(panel, start=None, end=TRAIN_END):
    dates = panel["dates"]
    mask = panel["valid"] & np.isfinite(panel["target"])
    eligible = (panel["target_ends"] <= pd.Timestamp(end)).to_numpy(copy=True)
    if start is not None:
        eligible &= dates >= pd.Timestamp(start)
    mask &= eligible[:, None]
    return panel["sequences"][mask], panel["target"][mask].astype(np.float32), mask


def predict_neural(kind, train_x, train_y, panel, batch, seed, directory):
    torch.manual_seed(seed)
    mean = train_x.reshape(-1, len(FEATURES)).mean(axis=0)
    std = np.maximum(train_x.reshape(-1, len(FEATURES)).std(axis=0), 1e-6)
    y_mean, y_std = float(train_y.mean()), max(float(train_y.std()), 1e-6)
    x = torch.from_numpy(np.clip((train_x - mean) / std, -8, 8).astype(np.float32))
    y = torch.from_numpy((train_y - y_mean) / y_std)
    model = {"LSTM": LSTMReturnModel, "TFT": TFTLiteReturnModel}[kind](len(FEATURES))
    checkpoint = directory / f"{kind}_{batch}_{seed}.pt"
    epochs = 4
    if checkpoint.exists():
        # Восстанавливаем только свои локальные модели после проверки протокола.
        cached = torch.load(checkpoint, map_location="cpu", weights_only=False)
        if not (
            np.array_equal(cached["mean"], mean)
            and np.array_equal(cached["std"], std)
            and cached["y_mean"] == y_mean
            and cached["y_std"] == y_std
        ):
            raise ValueError("Обучающая статистика сохранённой модели изменилась")
        model.load_state_dict(cached["state_dict"])
        epochs = 0
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=1e-4)
    loss = torch.nn.HuberLoss()
    for _ in range(epochs):
        model.train()
        order = torch.randperm(len(x))
        for start in range(0, len(x), batch):
            indices = order[start : start + batch]
            optimizer.zero_grad(set_to_none=True)
            value = loss(model(x[indices]), y[indices])
            value.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
    model.eval()
    result = np.full(panel["valid"].shape, np.nan)
    inputs = panel["sequences"][panel["valid"]]
    predictions = []
    with torch.no_grad():
        for start in range(0, len(inputs), 1024):
            tensor = torch.from_numpy(
                np.clip((inputs[start : start + 1024] - mean) / std, -8, 8).astype(
                    np.float32
                )
            )
            predictions.append(model(tensor).numpy() * y_std + y_mean)
    result[panel["valid"]] = np.concatenate(predictions)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "mean": mean,
            "std": std,
            "y_mean": y_mean,
            "y_std": y_std,
        },
        directory / f"{kind}_{batch}_{seed}.pt",
    )
    return result


class ForecastPolicy:
    def __init__(self, panel, prediction=None, scale=1.0, bl=False):
        self.panel, self.prediction, self.scale, self.bl = panel, prediction, scale, bl
        self.cache = {}

    def __call__(self, context):
        date = context["decision_date"]
        key = (date, tuple(context["available"]))
        if key in self.cache:
            return self.cache[key].copy()
        history = context["returns"].tail(126)
        available = context["available"] & (history.notna().sum().to_numpy() >= 60)
        position = self.panel["dates"].get_loc(date)
        if self.prediction is not None:
            available &= np.isfinite(self.prediction[position])
        indices = np.flatnonzero(available)
        complete = history.iloc[:, indices].dropna()
        if len(complete) < 60:
            raise ValueError(f"Недостаточно общей истории для оценки риска: {date}")
        sigma = LedoitWolf().fit(complete.to_numpy()).covariance_ * 252
        prior = 2.5 * sigma @ np.full(len(indices), 1 / len(indices))
        if self.bl:
            views = history.iloc[-63:, indices].mean().to_numpy() * 252
            tau_sigma = 0.05 * sigma
            omega = np.diag(np.maximum(np.diag(tau_sigma), 1e-8))
            mu = prior + tau_sigma @ np.linalg.solve(tau_sigma + omega, views - prior)
        else:
            views = self.prediction[position, indices] * 252 / HORIZON
            mu = prior + self.scale * (views - views.mean())
        weights, _, _ = solve_mean_variance(
            mu, sigma, 0, 2.5, CAP, 1 - EXPOSURE, 1 - EXPOSURE
        )
        target = np.zeros(len(available))
        target[indices] = weights
        self.cache[key] = target
        return target.copy()


def observation(context, panel, scaler):
    position = panel["dates"].get_loc(context["decision_date"])
    values = panel["values"][position]
    available = context["available"] & np.isfinite(values).all(axis=1)
    transformed = np.clip(scaler.transform(np.nan_to_num(values, nan=0.0)), -8, 8)
    transformed[~available] = 0
    result = np.c_[transformed, available.astype(float), context["stock_weights"]]
    return result.reshape(-1).astype(np.float32), available


class LedgerEnv(gym.Env):
    """Один шаг RL на исполненную ребалансировку; награду определяет общий финансовый учёт."""

    def __init__(self, data, config, panel, scaler):
        super().__init__()
        self.data, self.config, self.panel, self.scaler = data, config, panel, scaler
        self.action_space = spaces.Box(
            -1, 1, shape=(len(config.tickers),), dtype=np.float32
        )
        self.observation_space = spaces.Box(
            -np.inf,
            np.inf,
            shape=(len(config.tickers) * (len(FEATURES) + 2),),
            dtype=np.float32,
        )
        self.training_dates = panel["dates"][
            (panel["dates"] >= "2020-07-01") & (panel["dates"] <= TRAIN_END)
        ]

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        start = int(self.np_random.integers(0, len(self.training_dates) - 126))
        dates = self.training_dates[start : start + 126]
        config = replace(
            self.config, start=str(dates[0].date()), end=str(dates[-1].date())
        )
        self.episode_config = config
        self.simulation = PortfolioSimulation(config, self.data)
        self.context = self.simulation.next_rebalance()
        self.previous_nav = config.capital
        obs, self.available = observation(self.context, self.panel, self.scaler)
        return obs, {}

    def step(self, action):
        weights = capped_weights(np.exp(2 * np.asarray(action)), self.available)
        previous_context = self.context
        self.simulation.step(weights)
        self.context = self.simulation.next_rebalance()
        done = self.context is None
        if not done:
            nav = self.context["previous_nav"]
            obs, self.available = observation(self.context, self.panel, self.scaler)
        else:
            frames = self.simulation.results()
            nav = frames["daily"].nav.iloc[-1]
            terminal = {
                **previous_context,
                "decision_date": frames["daily"].date.iloc[-1],
                "stock_weights": frames["weights"]
                .tail(len(self.config.tickers))
                .weight.to_numpy(),
            }
            obs, _ = observation(terminal, self.panel, self.scaler)
        reward = 100 * np.log(nav / self.previous_nav)
        self.previous_nav = nav
        # Эпизод ограничен исследовательским горизонтом; принудительной ликвидации и банкротства нет.
        return obs, float(reward), False, done, {}


class RLPolicy:
    def __init__(self, models, panel, scaler):
        self.models, self.panel, self.scaler = models, panel, scaler

    def __call__(self, context):
        obs, available = observation(context, self.panel, self.scaler)
        proposals = []
        for model in self.models:
            action, _ = model.predict(obs, deterministic=True)
            proposals.append(capped_weights(np.exp(2 * action), available))
        return np.mean(proposals, axis=0)


def score(frame):
    value = frame["metrics"].iloc[0].sharpe_excess_cash
    return float(value) if value is not None and np.isfinite(value) else -1e9


def compare_volatility(panel, directory):
    from .models import make_volatility_model

    raw = panel["values"]
    daily = pd.DataFrame(raw[:, :, 0])
    target = daily.rolling(HORIZON).std().shift(-HORIZON).to_numpy() * np.sqrt(252)
    valid = np.isfinite(raw).all(axis=2) & np.isfinite(target) & (target > 0)
    periods = {}
    for name, start, end in [
        ("train", None, TRAIN_END),
        ("validation", VAL_START, VAL_END),
        ("test", TEST_START, TEST_END),
    ]:
        dates = (panel["target_ends"] <= pd.Timestamp(end)).to_numpy(copy=True)
        if start is not None:
            dates &= panel["dates"] >= pd.Timestamp(start)
        periods[name] = valid & dates[:, None]
    history = np.clip(raw[:, :, 4] * np.sqrt(252), 0.05, 1.5)
    predictions = {
        "historical_63": history,
        "historical_20": np.clip(raw[:, :, 3] * np.sqrt(252), 0.05, 1.5),
    }
    train = periods["train"]
    for trees, leaves in [(80, 7), (180, 15)]:
        model, name = make_volatility_model()
        model.set_params(
            **(
                {"n_estimators": trees, "num_leaves": leaves}
                if name == "LightGBM"
                else {"max_iter": trees, "max_leaf_nodes": leaves}
            )
        )
        model.fit(raw[train], np.log(np.clip(target[train], 0.05, 1.5)))
        estimate = np.full(history.shape, np.nan)
        eligible = np.isfinite(raw).all(axis=2)
        estimate[eligible] = np.clip(np.exp(model.predict(raw[eligible])), 0.05, 1.5)
        for shrink in [0.0, 0.5]:
            predictions[f"{name}_{trees}_{leaves}_shrink{shrink}"] = (
                shrink * history + (1 - shrink) * estimate
            )
        if hasattr(model, "booster_"):
            model.booster_.save_model(
                str(directory / f"volatility_{trees}_{leaves}.txt")
            )
    rows = []
    for period in ["validation", "test"]:
        mask = periods[period]
        actual = target[mask]
        for name, prediction in predictions.items():
            values = prediction[mask]
            ratio = actual**2 / np.maximum(values**2, 1e-12)
            rows.append(
                {
                    "period": period,
                    "model": name,
                    "samples": int(mask.sum()),
                    "mae": float(np.mean(abs(actual - values))),
                    "rmse": float(np.sqrt(np.mean((actual - values) ** 2))),
                    "qlike": float(np.mean(ratio - np.log(ratio) - 1)),
                }
            )
    result = pd.DataFrame(rows)
    chosen = result[result.period == "validation"].sort_values("rmse").iloc[0].model
    result.to_csv(directory / "volatility_metrics.csv", index=False)
    (directory / "volatility_selection.json").write_text(
        json.dumps(
            {"criterion": "Среднеквадратичная ошибка на валидации", "chosen": chosen},
            indent=2,
        ),
        encoding="utf-8",
    )
    return result


def create_experiment(args):
    """Создаёт папку и проверяет протокол; завершённые результаты не перезаписывает."""
    directory = (
        Path(args.resume) if args.resume else Path("research_runs") / str(uuid4())
    )
    directory.mkdir(parents=True, exist_ok=bool(args.resume))
    if (directory / "result.json").exists():
        raise ValueError("Завершённый эксперимент неизменяем; используйте новую папку")
    data = load_snapshot(args.snapshot)
    # Бумага без обучающей истории не считается проверенным инструментом RL.
    first_dates = data.prices.groupby("ticker").trading_date.min()
    tickers = tuple(sorted(first_dates[first_dates <= TRAIN_END].index))
    config = PortfolioConfig(
        tickers, VAL_START, VAL_END, preset="custom", exposure=EXPOSURE
    )
    protocol = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "snapshot": str(Path(args.snapshot).resolve()),
        "manifest_sha256": hashlib.sha256(
            (Path(args.snapshot) / "manifest.json").read_bytes()
        ).hexdigest(),
        "train_end": str(TRAIN_END.date()),
        "validation": [VAL_START, VAL_END],
        "test": [TEST_START, TEST_END],
        "test_previously_viewed": True,
        "tickers": list(tickers),
        "excluded_new_listings": sorted(set(first_dates.index) - set(tickers)),
        "config": config.to_dict(),
        "seeds": SEEDS,
        "features": FEATURES,
        "neural_epochs": 4,
        "neural_batch_candidates": [256, 2048],
        "forecast_scale_candidates": [0.1, 1.0],
        "ridge_alphas": [100, 10000],
        "volatility_candidates": "История 20/63, LightGBM 80/7 и 180/15, смешивание 0 или 0.5; выбор по среднеквадратичной ошибке валидации",
        "rl_steps_per_seed": args.rl_steps,
        "rl_reward": "100*log(NAV_next/NAV_previous); издержки и дивиденды из общего учёта; дообучения на тесте нет",
        "rl_step": "21 сессия; gamma=0.99**21; случайные обучающие эпизоды по 126 сессий; при ограничении горизонта сохраняется оценка продолжения",
        "bl": "Равновзвешенная исходная оценка, delta=2.5, tau=.05, P=I, представления по средней за 63 сессии, Omega=diag(tau*Sigma); веса капитализаций не используются",
        "target": "Полная избыточная доходность за 21 сессию относительно условного денежного счёта; реинвестирование приближено только в обучающей цели",
        "selection": "Максимальный Sharpe к денежному счёту на валидации; фиксированная экспозиция и единый учёт исполнения; без подбора по тесту",
    }
    if args.resume:
        previous = json.loads((directory / "protocol.json").read_text(encoding="utf-8"))
        for key in [
            "manifest_sha256",
            "train_end",
            "validation",
            "test",
            "tickers",
            "features",
            "seeds",
            "neural_epochs",
            "neural_batch_candidates",
            "rl_steps_per_seed",
        ]:
            if protocol[key] != previous[key]:
                raise ValueError(f"Протокол возобновления изменён: {key}")
        (directory / "protocol_before_resume.json").write_text(
            json.dumps(previous, indent=2), encoding="utf-8"
        )
        protocol["resume"] = (
            "Готовые нейросети восстановлены при совпадении входов и стандартизации; RL переобучен после исправления календаря; выбора по тесту нет"
        )
    (directory / "protocol.json").write_text(
        json.dumps(protocol, indent=2), encoding="utf-8"
    )
    Path("research_runs/latest_model_comparison.txt").write_text(
        str(directory.resolve()), encoding="utf-8"
    )
    print("ПРОТОКОЛ", directory.resolve(), flush=True)
    return directory, data, config, protocol


def train_linear_models(panel, x, y, directory):
    """Обучает линейные модели Ridge на подготовленных признаках."""
    forecasts = {}
    flat_scaler = StandardScaler().fit(x.reshape(len(x), -1))
    train_flat = flat_scaler.transform(x.reshape(len(x), -1))
    all_x = panel["sequences"][panel["valid"]]
    for alpha in [100, 10000]:
        name = f"Ridge_a{alpha}"
        model = Ridge(alpha=alpha).fit(train_flat, y)
        prediction = np.full(panel["valid"].shape, np.nan)
        prediction[panel["valid"]] = model.predict(
            flat_scaler.transform(all_x.reshape(len(all_x), -1))
        )
        forecasts[name] = [prediction]
        np.savez_compressed(
            directory / f"{name}.npz",
            coef=model.coef_,
            intercept=model.intercept_,
            mean=flat_scaler.mean_,
            scale=flat_scaler.scale_,
        )
    return forecasts


def train_neural_models(panel, x, y, directory):
    """Обучает LSTM/TFT и сохраняет длительность каждого запуска."""
    forecasts = {}
    training = []
    for kind in ["LSTM", "TFT"]:
        for batch in [256, 2048]:
            name = f"{kind}_b{batch}"
            forecasts[name] = []
            for seed in SEEDS:
                started = perf_counter()
                prediction = predict_neural(kind, x, y, panel, batch, seed, directory)
                forecasts[name].append(prediction)
                training.append(
                    {"model": name, "seed": seed, "seconds": perf_counter() - started}
                )
                print("МОДЕЛЬ ОБУЧЕНА", name, seed, training[-1]["seconds"], flush=True)
    return forecasts, training


def train_return_models(panel, x, y, directory):
    forecasts = train_linear_models(panel, x, y, directory)
    neural, training = train_neural_models(panel, x, y, directory)
    forecasts.update(neural)
    return forecasts, training


def validate_return_models(config, data, panel, forecasts, directory):
    """Считает контрольные стратегии и варианты прогнозов на валидации."""
    candidates = []
    _, val_y, val_mask = samples(panel, VAL_START, VAL_END)
    _, test_y, test_mask = samples(panel, TEST_START, TEST_END)
    policies = {
        "equal_50": None,
        "min_variance_50": None,
        "BL_equal_prior_50": ForecastPolicy(panel, bl=True),
    }
    configs = {
        name: replace(
            config,
            method="min_variance" if name == "min_variance_50" else "equal_weight",
        )
        for name in policies
    }
    for name in list(policies):
        frame = calculate(configs[name], data, policy=policies[name])
        candidates.append(
            {
                "strategy": name,
                "validation_score": score(frame),
                **frame["metrics"].iloc[0].to_dict(),
            }
        )
    forecast_rows = []
    for name, predictions in forecasts.items():
        average = np.mean(np.stack(predictions), axis=0)
        np.savez_compressed(
            directory / f"{name}_predictions.npz", prediction=np.stack(predictions)
        )
        for period, mask, actual in [
            ("validation", val_mask, val_y),
            ("test", test_mask, test_y),
        ]:
            estimate = average[mask]
            forecast_rows.append(
                {
                    "model": name,
                    "period": period,
                    "mae": float(np.mean(abs(estimate - actual))),
                    "rmse": float(np.sqrt(np.mean((estimate - actual) ** 2))),
                }
            )
        for scale in [0.1, 1.0]:
            label = f"{name}_scale{scale}"
            policy = ForecastPolicy(panel, average, scale)
            frame = calculate(config, data, policy=policy)
            policies[label], configs[label] = policy, config
            candidates.append(
                {
                    "strategy": label,
                    "validation_score": score(frame),
                    **frame["metrics"].iloc[0].to_dict(),
                }
            )
    return policies, configs, candidates, forecast_rows


def choose_return_models(candidates):
    """Выбирает настройки моделей доходности только по валидационным метрикам."""
    validation = pd.DataFrame(candidates)
    selected = {
        "equal_50": "equal_50",
        "min_variance_50": "min_variance_50",
        "BL": "BL_equal_prior_50",
    }
    for family in ["Ridge", "LSTM", "TFT"]:
        subset = validation[validation.strategy.str.startswith(family)]
        selected[family] = (
            subset.sort_values("validation_score", ascending=False).iloc[0].strategy
        )
    return selected


def train_rl_models(data, config, panel, directory, rl_steps):
    """Последовательно обучает три агента на трёх начальных состояниях генератора."""
    policies = {}
    training = []
    training_values = panel["values"][panel["dates"] <= TRAIN_END]
    training_values = training_values.reshape(-1, len(FEATURES))
    complete_rows = np.isfinite(training_values).all(axis=1)
    feature_scaler = StandardScaler().fit(training_values[complete_rows])
    np.savez_compressed(
        directory / "rl_scaler.npz",
        mean=feature_scaler.mean_,
        scale=feature_scaler.scale_,
    )
    all_rl = []
    for name, klass in [("PPO", PPO), ("A2C", A2C), ("SAC", SAC)]:
        models = []
        for seed in SEEDS:
            env = LedgerEnv(data, config, panel, feature_scaler)
            options = {
                "learning_rate": 3e-4,
                "gamma": 0.99**21,
                "policy_kwargs": {"net_arch": [128, 128]},
                "seed": seed,
                "verbose": 0,
                "device": "cpu",
            }
            if name == "PPO":
                options.update(n_steps=128, batch_size=64)
            elif name == "A2C":
                options.update(n_steps=32)
            else:
                options.update(
                    buffer_size=rl_steps + 512,
                    learning_starts=256,
                    batch_size=128,
                    train_freq=1,
                    gradient_steps=1,
                )
            model = klass("MlpPolicy", env, **options)
            started = perf_counter()
            model.learn(total_timesteps=rl_steps)
            model.save(directory / f"{name}_{seed}")
            models.append(model)
            training.append(
                {"model": name, "seed": seed, "seconds": perf_counter() - started}
            )
            print("МОДЕЛЬ ОБУЧЕНА", name, seed, training[-1]["seconds"], flush=True)
        policies[name] = RLPolicy(models, panel, feature_scaler)
        all_rl.extend(models)
    policies["RL_ensemble"] = RLPolicy(all_rl, panel, feature_scaler)
    return policies, feature_scaler, training


def freeze_selection(candidates, selected, directory):
    """Сохраняет окончательный выбор до расчёта тестовых портфелей."""
    validation = pd.DataFrame(candidates)
    validation.to_csv(directory / "validation.csv", index=False)
    winner = (
        validation[validation.strategy.isin(selected.values())]
        .sort_values("validation_score", ascending=False)
        .iloc[0]
        .strategy
    )
    decisions = {
        "selected": selected,
        "validation_winner": winner,
        "frozen_at": datetime.now(timezone.utc).isoformat(),
    }
    (directory / "selection.json").write_text(
        json.dumps(decisions, indent=2), encoding="utf-8"
    )
    print("ВЫБОР ЗАФИКСИРОВАН", json.dumps(decisions), flush=True)
    return validation, decisions


def evaluate_portfolios(config, data, policies, configs, selected, directory):
    """Считает тестовые портфели выбранных стратегий и сохраняет дневные таблицы."""
    rows = []
    saved = {}
    for family, label in selected.items():
        current = replace(configs[label], start=TEST_START, end=TEST_END)
        frame = calculate(current, data, policy=policies[label])
        frame["daily"].to_csv(directory / f"daily_{family}.csv", index=False)
        frame["weights"].to_csv(directory / f"weights_{family}.csv", index=False)
        saved[f"daily_{family}"] = frame["daily"]
        rows.append(
            {
                "strategy": family,
                "selected_configuration": label,
                **frame["metrics"].iloc[0].to_dict(),
            }
        )
        print("ТЕСТ", json.dumps(rows[-1]), flush=True)
    return rows, saved


def evaluate_seeds(config, data, panel, forecasts, policies, selected, feature_scaler):
    """Проверяет устойчивость отдельных запусков при неизменных настройках."""
    seed_rows = []
    for family, label in selected.items():
        current = replace(config, start=TEST_START, end=TEST_END)
        # Проверяем отдельные случайные запуски при уже выбранных настройках.
        if family in ["LSTM", "TFT"]:
            forecast_name = label.split("_scale")[0]
            scale = float(label.split("_scale")[1])
            seed_policies = [
                ForecastPolicy(panel, pred, scale) for pred in forecasts[forecast_name]
            ]
        elif family in ["PPO", "A2C", "SAC"]:
            seed_policies = [
                RLPolicy([model], panel, feature_scaler)
                for model in policies[label].models
            ]
        else:
            seed_policies = []
        for seed, policy in zip(SEEDS, seed_policies):
            values = (
                calculate(current, data, policy=policy)["metrics"].iloc[0].to_dict()
            )
            seed_rows.append({"strategy": family, "seed": seed, **values})
    return seed_rows


def evaluate_references(config, data):
    """Добавляет денежный счёт и контрольные стратегии с другой долей акций."""
    rows = []
    saved = {}
    for e in [0, 0.2, 0.8]:
        current = replace(
            config,
            start=TEST_START,
            end=TEST_END,
            exposure=e,
            method="rf_only" if e == 0 else "equal_weight",
        )
        frame = calculate(current, data)
        name = "RF" if e == 0 else f"equal_{int(e * 100)}"
        rows.append(
            {
                "strategy": name,
                "selected_configuration": "Контрольная доля акций",
                **frame["metrics"].iloc[0].to_dict(),
            }
        )
        saved[f"daily_{name}"] = frame["daily"]
    return rows, saved


def forecast_baselines(y, val_y, test_y):
    """Оценивает простые прогнозы на тех же целях."""
    baselines = []
    for period, actual in [("validation", val_y), ("test", test_y)]:
        for name, value in [("zero_excess", 0), ("historical_mean", float(y.mean()))]:
            baselines.append(
                {
                    "period": period,
                    "model": name,
                    "mae": float(np.mean(abs(actual - value))),
                    "rmse": float(np.sqrt(np.mean((actual - value) ** 2))),
                }
            )
    return pd.DataFrame(baselines)


def save_comparison(directory, protocol, decisions, saved):
    """Сохраняет готовые таблицы, протокол и ссылку на эксперимент в БД."""
    for name in [
        "test_metrics",
        "seed_stability",
        "forecast_errors",
        "training",
        "forecast_baselines",
    ]:
        saved[name].to_csv(directory / f"{name}.csv", index=False)
    run_id = save_experiment(
        "reviewed_model_comparison",
        saved,
        {
            "protocol": protocol,
            "selection": decisions,
            "directory": str(directory.resolve()),
        },
    )
    (directory / "result.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "directory": str(directory.resolve()),
                "selection": decisions,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print("ЗАВЕРШЕНО", run_id, directory.resolve(), flush=True)
    return run_id


def main(args):
    """Запускает понятную последовательность подготовки, обучения, проверки и сохранения."""
    directory, data, config, protocol = create_experiment(args)
    panel = prepare(data, config.tickers)
    volatility_metrics = compare_volatility(panel, directory)
    x, y, _ = samples(panel)
    val_x, val_y, _ = samples(panel, VAL_START, VAL_END)
    _, test_y, _ = samples(panel, TEST_START, TEST_END)
    print(
        "ПРИМЕРЫ",
        len(x),
        len(val_x),
        len(test_y),
        "ИНСТРУМЕНТЫ",
        len(config.tickers),
        flush=True,
    )

    forecasts, training = train_return_models(panel, x, y, directory)
    policies, configs, candidates, forecast_rows = validate_return_models(
        config, data, panel, forecasts, directory
    )
    selected = choose_return_models(candidates)

    rl_policies, feature_scaler, rl_training = train_rl_models(
        data, config, panel, directory, args.rl_steps
    )
    training.extend(rl_training)
    for name, policy in rl_policies.items():
        policies[name] = policy
        configs[name] = config
        selected[name] = name
        frame = calculate(config, data, policy=policy)
        candidates.append(
            {
                "strategy": name,
                "validation_score": score(frame),
                **frame["metrics"].iloc[0].to_dict(),
            }
        )
    validation, decisions = freeze_selection(candidates, selected, directory)

    rows, daily = evaluate_portfolios(
        config, data, policies, configs, selected, directory
    )
    seed_rows = evaluate_seeds(
        config, data, panel, forecasts, policies, selected, feature_scaler
    )
    references, reference_daily = evaluate_references(config, data)
    rows.extend(references)
    saved = {
        "volatility_metrics": volatility_metrics,
        "validation": validation,
        "forecast_errors": pd.DataFrame(forecast_rows),
        "training": pd.DataFrame(training),
        "test_metrics": pd.DataFrame(rows),
        "seed_stability": pd.DataFrame(seed_rows),
        "forecast_baselines": forecast_baselines(y, val_y, test_y),
    }
    saved.update(daily)
    saved.update(reference_daily)
    return save_comparison(directory, protocol, decisions, saved)


if __name__ == "__main__":
    parser = RussianArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot", default="data_snapshots/66f77260-c355-4434-8dd1-c82276c80b91"
    )
    parser.add_argument("--rl-steps", type=int, default=2048)
    parser.add_argument(
        "--resume",
        help="Продолжить незавершённый локальный эксперимент; завершённые результаты не перезаписываются",
    )
    args = parser.parse_args()
    torch.set_num_threads(1)
    with threadpool_limits(limits=1):
        main(args)
