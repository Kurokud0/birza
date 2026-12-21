"""Сводка завершённого сравнения без нового выбора настроек по результатам теста."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def table(frame):
    """Простая таблица Markdown без дополнительной зависимости tabulate."""
    return "\n".join(
        [
            "| " + " | ".join(map(str, frame.columns)) + " |",
            "|" + "---|" * len(frame.columns),
            *[
                "| " + " | ".join(map(str, row)) + " |"
                for row in frame.itertuples(index=False, name=None)
            ],
        ]
    )


def main(directory):
    directory = Path(directory)
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    protocol = json.loads((directory / "protocol.json").read_text(encoding="utf-8"))
    metrics = pd.read_csv(directory / "test_metrics.csv")
    seeds = pd.read_csv(directory / "seed_stability.csv")
    validation = pd.read_csv(directory / "validation.csv")
    base = pd.read_csv(
        directory / "daily_equal_50.csv", parse_dates=["date"]
    ).set_index("date")
    random = np.random.default_rng(2026)
    n = len(base)
    blocks = random.integers(0, n - 21 + 1, size=(2000, int(np.ceil(n / 21))))
    indices = (blocks[:, :, None] + np.arange(21)).reshape(2000, -1)[:, :n]
    base_log = np.log1p(base.net_return.to_numpy())
    base_samples = np.expm1(base_log[indices].sum(axis=1))
    intervals = []
    years = []
    for name in metrics.strategy:
        path = directory / f"daily_{name}.csv"
        if not path.exists():
            continue
        daily = pd.read_csv(path, parse_dates=["date"]).set_index("date")
        assert daily.index.equals(base.index)
        logs = np.log1p(daily.net_return.to_numpy())
        differences = np.expm1(logs[indices].sum(axis=1)) - base_samples
        low, high = np.quantile(differences, [0.025, 0.975])
        intervals.append(
            {
                "strategy": name,
                "lower_total_return_difference": low,
                "upper_total_return_difference": high,
                "block_sessions": 21,
                "resamples": 2000,
            }
        )
        for year, part in daily.groupby(daily.index.year):
            curve = np.r_[1, np.cumprod(1 + part.net_return.to_numpy())]
            years.append(
                {
                    "strategy": name,
                    "year": year,
                    "total_return": float(curve[-1] - 1),
                    "max_drawdown_within_year": float(
                        (curve / np.maximum.accumulate(curve) - 1).min()
                    ),
                }
            )
    ci = pd.DataFrame(intervals)
    ci.to_csv(directory / "paired_bootstrap.csv", index=False)
    pd.DataFrame(years).to_csv(directory / "yearly_metrics.csv", index=False)
    rows = metrics[
        [
            "strategy",
            "total_return",
            "cagr",
            "max_drawdown",
            "volatility",
            "sharpe_excess_cash",
        ]
    ].copy()
    for column in ["total_return", "cagr", "max_drawdown", "volatility"]:
        rows[column] = rows[column].map(lambda value: f"{value * 100:.2f}%")
    rows["sharpe_excess_cash"] = rows.sharpe_excess_cash.map(
        lambda value: f"{value:.3f}" if pd.notna(value) else "—"
    )
    rows.columns = [
        "Стратегия",
        "Доходность за период",
        "Среднегодовая доходность",
        "Макс. просадка",
        "Волатильность",
        "Шарп относительно RF",
    ]
    stability = (
        seeds.groupby("strategy").total_return.agg(["min", "mean", "max"]).reset_index()
    )
    stability.to_csv(directory / "seed_summary.csv", index=False)
    formatted = stability.copy()
    for column in ["min", "mean", "max"]:
        formatted[column] = formatted[column].map(lambda value: f"{value * 100:.2f}%")
    formatted.columns = [
        "Модель",
        "Худший запуск",
        "Среднее по запускам",
        "Лучший запуск",
    ]
    errors = pd.read_csv(directory / "forecast_errors.csv")
    baseline_errors = pd.read_csv(directory / "forecast_baselines.csv")
    errors = pd.concat([baseline_errors, errors], ignore_index=True)
    forecast = errors.pivot(
        index="model", columns="period", values="rmse"
    ).reset_index()
    for column in ["validation", "test"]:
        forecast[column] = forecast[column].map(lambda value: f"{value * 100:.3f}")
    forecast.columns = ["Прогноз", "RMSE 2023, п.п.", "RMSE 2024–2026, п.п."]
    vol = pd.read_csv(directory / "volatility_metrics.csv")
    voltable = vol.pivot(index="model", columns="period", values="rmse").reset_index()
    for column in ["validation", "test"]:
        voltable[column] = voltable[column].map(lambda value: f"{value * 100:.3f}")
    voltable.columns = ["Прогноз риска", "RMSE 2023, п.п.", "RMSE 2024–2026, п.п."]
    vol_selection = json.loads((directory / "volatility_selection.json").read_text())
    selections = result["selection"]
    selected_rows = validation[
        validation.strategy.isin(selections["selected"].values())
    ][["strategy", "validation_score", "total_return"]].copy()
    selected_rows["total_return"] = selected_rows.total_return.map(
        lambda value: f"{value * 100:.2f}%"
    )
    selected_rows["validation_score"] = selected_rows.validation_score.map(
        lambda value: f"{value:.3f}"
    )
    selected_rows.columns = ["Конфигурация", "Sharpe к RF, 2023", "Доходность, 2023"]
    ci_table = ci[
        ["strategy", "lower_total_return_difference", "upper_total_return_difference"]
    ].copy()
    for column in ci_table.columns[1:]:
        ci_table[column] = ci_table[column].map(lambda value: f"{value * 100:.2f}")
    ci_table.columns = [
        "Стратегия",
        "Нижняя граница разницы, п.п.",
        "Верхняя граница разницы, п.п.",
    ]
    output = f"""# Итоговое сравнение моделей — 2026-11-04

Сохранённый эксперимент PostgreSQL: `{result["run_id"]}`.
Артефакты: `{directory.resolve()}`. Исходный снимок и его SHA256 записаны в protocol.json.

## Протокол

Обучение: до 2022-12-30. Валидация и выбор настроек: 2023 год.
Итоговый период: 2024-01-03 — 2026-09-21, {n} сессий. Период уже просматривался
в прошлых исследованиях; он не является новым нетронутым отложенная выборка.

24 бумаги, присутствовавшие до конца обучения. YDEX исключена из всех основных
стратегий: её истории в обучающей выборке нет. Это отличается от предыдущих контрольная стратегия с 25 бумагами.
Для всех модельных стратегий 50% акций, лимит акции 10%, ребалансировка через
21 сессию, комиссия 0.10% и проскальзывание 0.05% на одностороннюю сумму сделки.
Все итоговые портфели проходят один финансовый учёт с дивидендами, валютными требованиями,
дрейфом весов, задержками исполнения и условным денежным активом.

Признаки — только исторические цены, полные доходности и объёмы. Пересматриваемые
макроданные и фундаментальные показатели не использованы. Прогнозная цель —
21-сессионная избыточная полная доходность; реинвестирование в обучающей цели
является приближением и не заменяет точный учёт выплат в оценке портфеля.

LSTM/TFT-lite: исходные архитектуры проекта, 4 эпохи, размер пакета 256/2048, начальные состояния генератора 42/7/123.
Ridge: alpha 100/10000. Масштаб прогноза 0.1/1.0 выбирается по коэффициент Шарпа на валидации.
Главные нейросетевые портфели используют средний прогноз трёх случайных запусков.

BL: равновзвешенная исходная оценка, delta=2.5, tau=0.05, P=I,
представления — средняя доходность за 63 сессии, Omega=diag(tau*Sigma).
Это конкретный вариант BL с momentum-представлениями, не исходная модель
с рыночными капитализациями и FF5-прогнозами.

PPO/A2C/SAC обучены заново: по {protocol["rl_steps_per_seed"]} шагов на каждое начальное состояние генератора,
шаг на исполненную ребалансировку, случайные обучающие эпизоды по 126 сессий,
награда=100*log(NAV_next/NAV_previous), gamma=0.99**21 для номинального шага.
При переносе ребалансировки шаг может быть длиннее; дисконтирование остаётся фиксированным.
Состояние частично наблюдаемое. Дополнительные CVaR/turnover-штрафы и дообучение SAC
не включены; это сравнение выбор акций при одинаковой экспозиции, а не точное
воспроизведение старого ансамбля. Издержки уже вычтены в NAV.
Строка каждого RL-агента — средние веса трёх случайных запусков; RL_ensemble — средние веса
всех девяти политик. Во время итогового периода дообучения нет.

## Итоговые портфели

{table(rows)}

RF, equal_20 и equal_80 — контекст иных экспозиций, а не равнорисковые конкуренты
основных моделей. RF — условный счёт по кривой ставок, не реальная облигация/фонд.
Дивидендный налог по настройке равен нулю. Остальные допущения: [WEB_MVP.md](WEB_MVP.md).

## Что было выбрано до итоговой оценки

Победитель валидация: `{selections["validation_winner"]}`.

{table(selected_rows)}

## Устойчивость отдельных запусков

{table(formatted)}

Это доходности индивидуальных моделей с выбранными на валидация настройками.
Среднее здесь не обязано совпадать с доходностью ансамбля прогнозов/весов выше.

## Ошибки прогнозов доходности

{table(forecast)}

Меньший RMSE лучше. Это ошибки за 21 сессию, не годовая доходность портфеля.
Цели перекрываются; количество строк не равно количеству независимых испытаний.

## Ошибки прогнозов волатильности

По RMSE 2023 выбран `{vol_selection["chosen"]}`.

{table(voltable)}

Это годовая шкала волатильности в п.п. Обучение на обучающей выборке, параметры выбраны по
2023 году. Тестовые ошибки остальных вариантов диагностические, не основание
для нового выбора. Прогноз волатильности в основной портфельный тест не подмешан:
у всех стратегий одинаковая историческая ковариация Ledoit–Wolf.

## Диагностика неопределённости

Парная блочная повторная выборка: 2000 повторов блоками по 21 сессии, начальное состояние генератора — 2026.
95% интервалы разницы полной доходности с equal_50:

{table(ci_table)}

Интервал, включающий ноль, не подтверждает устойчивого преимущества.
Это дополнительная диагностика после опыта, не новый критерий отбора.
Предполагается переносимость блоков истории; смены режимов и множественный
выбор моделей ограничивают интерпретацию. Поправка на множественные сравнения
не применялась. Никакая модель автоматически не внедряется по этому отчёту.

## Воспроизведение

```powershell
.venv\\Scripts\\python.exe -m research.comparison
.venv\\Scripts\\python.exe -m research.report DIRECTORY
```

Каждый запуск получает отдельную папку. Завершённые результаты не перезаписываются.
`--resume DIRECTORY` допустим только для собственных незавершённых локальных
экспериментов; PyTorch-сохранённая модель загружается как доверенный локальный файл.
Перед повторным использованием проверяются входной manifest, протокол и параметры стандартизации.
В данном запуске готовые нейросети восстановлены после исправлений среды;
их столбец seconds отражает восстановление и получение прогнозов, а не полное обучение.
RL после исправлений обучен заново. Код и параметры сохранены с результатами
в mart.experiment_* и mart.code_versions. GitHub не изменялся.
"""
    path = ROOT / "docs/MODEL_COMPARISON.md"
    path.write_text(output, encoding="utf-8")
    print(
        rows[
            [
                "Стратегия",
                "Доходность за период",
                "Макс. просадка",
                "Шарп относительно RF",
            ]
        ].to_string(index=False)
    )
    print("Лучший вариант по валидации:", selections["validation_winner"])
    print("Отчёт:", path)


if __name__ == "__main__":
    directory = (
        sys.argv[1]
        if len(sys.argv) > 1
        else (ROOT / "research_runs/latest_model_comparison.txt")
        .read_text(encoding="utf-8")
        .strip()
    )
    main(directory)
