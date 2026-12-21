import tempfile
import unittest

import numpy as np
import pandas as pd

from portfolio_app.cash import session_cash_returns
from portfolio_app.config import PortfolioConfig
from portfolio_app.data import (
    DIVIDEND_COLUMNS,
    MarketData,
    load_snapshot,
    save_snapshot,
)
from portfolio_app.engine import PortfolioSimulation, calculate


def fixture():
    dates = pd.bdate_range("2023-01-02", periods=8)
    prices = pd.DataFrame(
        {
            "ticker": "AAA",
            "trading_date": dates,
            "open": 100.0,
            "close": 100.0,
            "volume": 1000.0,
        }
    )
    data = MarketData(
        prices,
        pd.DataFrame({"trading_date": dates, "yield_1y_pct": 0.0}),
        dates,
        pd.DataFrame(columns=DIVIDEND_COLUMNS),
        {"price_basis": "test", "dividend_coverage": {}},
    )
    config = PortfolioConfig(
        ("AAA",),
        str(dates[1].date()),
        str(dates[-1].date()),
        capital=1000,
        exposure=1,
        max_weight=1,
        commission=0,
        slippage=0,
        return_mode="price_only",
    )
    return config, data


class ApplicationTests(unittest.TestCase):
    def test_additional_metrics_match_daily_ledger(self):
        config, data = fixture()
        data.prices["close"] = [100, 102, 99, 103, 101, 105, 104, 106]
        frames = calculate(config, data)
        daily, metrics = frames["daily"], frames["metrics"].iloc[0]
        self.assertAlmostEqual(metrics.profit, daily.nav.iloc[-1] - config.capital)
        self.assertAlmostEqual(metrics.best_session_return, daily.net_return.max())
        self.assertAlmostEqual(metrics.worst_session_return, daily.net_return.min())
        self.assertAlmostEqual(
            metrics.positive_sessions_fraction, (daily.net_return > 0).mean()
        )
        self.assertAlmostEqual(metrics.dividend_income, daily.dividend_income.sum())
        self.assertAlmostEqual(metrics.cash_income, daily.cash_income.sum())

    def test_repeated_rebalance_request_does_not_accrue_cash_twice(self):
        config, data = fixture()
        data.rates["yield_1y_pct"] = 20.0
        simulation = PortfolioSimulation(config, data)
        first = simulation.next_rebalance()
        cash = simulation.cash
        self.assertIs(simulation.next_rebalance(), first)
        self.assertEqual(simulation.cash, cash)
        while simulation.next_rebalance() is not None:
            simulation.step()
        expected = calculate(config, data)
        pd.testing.assert_frame_equal(simulation.results()["daily"], expected["daily"])

    def test_research_policy_uses_same_ledger_and_causal_history(self):
        config, data = fixture()
        baseline = calculate(config, data)
        calls = []

        def equal_policy(context):
            self.assertLess(context["decision_date"], context["execution_date"])
            self.assertEqual(context["closes"].index.max(), context["decision_date"])
            self.assertEqual(context["returns"].index.max(), context["decision_date"])
            calls.append(context["decision_date"])
            return [config.exposure]

        custom = calculate(config, data, policy=equal_policy)
        pd.testing.assert_frame_equal(baseline["daily"], custom["daily"])
        self.assertTrue(calls)
        with self.assertRaisesRegex(ValueError, "недопустимые"):
            calculate(config, data, policy=lambda context: [-1])

    def test_policy_position_observation_does_not_use_execution_open(self):
        from dataclasses import replace

        config, data = fixture()
        config = replace(config, rebalance_sessions=2)

        def run():
            observations = []

            def policy(context):
                observations.append(context["stock_weights"].copy())
                return [config.exposure]

            calculate(config, data, policy=policy)
            return observations

        first = run()
        data.prices.loc[3, "open"] = 130
        second = run()
        self.assertEqual(first[1].tolist(), second[1].tolist())

    def test_market_calendar_gap_does_not_forbid_next_real_open(self):
        from dataclasses import replace

        config, data = fixture()
        config = replace(config, rebalance_sessions=2)
        data.prices = data.prices[data.prices.trading_date != data.calendar[2]]
        # В общем календаре может быть сессия индекса без котировки акции.
        result = calculate(config, data)
        self.assertEqual(result["daily"].nav.iloc[-1], 1000)

    def test_start_on_index_only_session_waits_in_cash(self):
        from dataclasses import replace

        config, data = fixture()
        config = replace(config, start=str(data.calendar[2].date()))
        data.prices = data.prices[data.prices.trading_date != data.calendar[2]]
        frames = calculate(config, data)
        self.assertEqual(frames["daily"].cash.iloc[0], config.capital)
        self.assertEqual(frames["trades"].date.min(), data.calendar[3])

    def test_requested_end_cannot_be_silently_truncated(self):
        config, data = fixture()
        config = PortfolioConfig(**{**config.to_dict(), "end": "2024-01-01"})
        with self.assertRaisesRegex(ValueError, "за пределами проверенного"):
            calculate(config, data)

    def test_cash_integrates_rate_changes_during_market_closure(self):
        calendar = pd.to_datetime(["2023-01-06", "2023-01-09"])
        rates = pd.Series(
            [10.0, 20.0, 99.0],
            index=pd.to_datetime(["2023-01-05", "2023-01-08", "2023-01-09"]),
        )
        result = session_cash_returns(calendar, rates)
        self.assertAlmostEqual(
            result.iloc[-1], 1.1 ** (2 / 365.25) * 1.2 ** (1 / 365.25) - 1
        )

    def test_constraints_fail_before_calculation(self):
        with self.assertRaisesRegex(ValueError, "Недостаточно компаний"):
            PortfolioConfig(("AAA",), "2023-01-01", "2024-01-01")
        with self.assertRaises(ValueError):
            PortfolioConfig(("AAA",), "2023-01-01", "2024-01-01", capital=float("nan"))

    def test_costs_charge_actual_one_way_notional_and_balance_cash(self):
        config, data = fixture()
        config = PortfolioConfig(**{**config.to_dict(), "commission": 0.01})
        frames = calculate(config, data)
        self.assertAlmostEqual(frames["daily"].nav.iloc[0], 1000 / 1.01, places=6)
        self.assertAlmostEqual(frames["daily"].cost.sum(), 1000 - 1000 / 1.01, places=6)
        self.assertTrue((frames["daily"].cash >= 0).all())

    def test_large_capital_preserves_returns_and_cost_accounting(self):
        from dataclasses import replace

        config, data = fixture()
        data.prices["open"] = [100, 101, 99, 104, 98, 103, 106, 102]
        data.prices["close"] = [101, 100, 102, 103, 99, 104, 105, 107]
        config = replace(
            config,
            capital=100000,
            commission=0.001,
            slippage=0.0005,
            rebalance_sessions=1,
        )
        reference = calculate(config, data)
        for capital in [1e8, 1e9, 1e12]:
            with self.subTest(capital=capital):
                result = calculate(replace(config, capital=capital), data)
                np.testing.assert_allclose(
                    result["daily"].nav / capital,
                    reference["daily"].nav / config.capital,
                    rtol=1e-13,
                )
                np.testing.assert_allclose(
                    result["daily"].cost / capital,
                    reference["daily"].cost / config.capital,
                    atol=1e-14,
                )
                self.assertTrue((result["daily"].cash >= 0).all())

    def test_initial_purchase_reserves_fees_at_machine_precision(self):
        from dataclasses import replace

        config, data = fixture()
        capital = 1e12
        result = calculate(replace(config, capital=capital, commission=0.01), data)
        self.assertAlmostEqual(
            result["daily"].nav.iloc[0] / capital, 1 / 1.01, places=14
        )

    def test_real_cash_shortage_is_still_rejected(self):
        config, data = fixture()
        simulation = PortfolioSimulation(config, data)
        simulation.next_rebalance()
        with self.assertRaisesRegex(ValueError, "денежных"):
            simulation._execute_trades(np.array([1.01]))

    def test_no_rebalance_between_scheduled_sessions(self):
        config, data = fixture()
        data.prices.loc[2:, "close"] = 110
        data.prices.loc[3:, "open"] = 110
        frames = calculate(config, data)
        self.assertEqual(len(frames["trades"]), 1)
        self.assertAlmostEqual(frames["daily"].nav.iloc[-1], 1100)

    def test_total_return_requires_verified_coverage(self):
        config, data = fixture()
        config = PortfolioConfig(**{**config.to_dict(), "return_mode": "total_return"})
        with self.assertRaisesRegex(ValueError, "покрытие"):
            calculate(config, data)

    def test_dividend_is_receivable_before_payment_not_spendable_cash(self):
        config, data = fixture()
        config = PortfolioConfig(**{**config.to_dict(), "return_mode": "total_return"})
        ex, pay = data.calendar[3], data.calendar[5]
        data.metadata["dividend_coverage"] = {
            "AAA": {"verified": True, "start": config.start, "end": config.end}
        }
        data.dividends = pd.DataFrame(
            [
                {
                    "event_id": "d1",
                    "ticker": "AAA",
                    "ex_date": ex,
                    "payment_date": pay,
                    "amount": 10.0,
                    "source": "Искусственный тестовый пример",
                }
            ]
        )
        data.prices.loc[data.prices.trading_date >= ex, ["open", "close"]] = 90.0
        daily = calculate(config, data)["daily"].set_index("date")
        self.assertAlmostEqual(daily.loc[ex, "nav"], 1000)
        self.assertAlmostEqual(daily.loc[ex, "dividend_receivable"], 100)
        self.assertAlmostEqual(daily.loc[ex, "cash"], 0)
        self.assertAlmostEqual(daily.loc[pay, "cash"], 100)
        self.assertAlmostEqual(daily.loc[pay, "dividend_receivable"], 0)

    def test_buyer_on_ex_date_does_not_receive_dividend(self):
        config, data = fixture()
        config = PortfolioConfig(**{**config.to_dict(), "return_mode": "total_return"})
        data.metadata["dividend_coverage"] = {
            "AAA": {"verified": True, "start": config.start, "end": config.end}
        }
        data.dividends = pd.DataFrame(
            [
                {
                    "event_id": "d1",
                    "ticker": "AAA",
                    "ex_date": data.calendar[1],
                    "payment_date": data.calendar[4],
                    "amount": 10.0,
                    "source": "Искусственный тестовый пример",
                }
            ]
        )
        self.assertEqual(calculate(config, data)["daily"].dividend_income.sum(), 0)

    def test_held_suspension_is_not_a_free_liquidation(self):
        config, data = fixture()
        config = PortfolioConfig(**{**config.to_dict(), "rebalance_sessions": 1})
        data.prices.loc[3, "volume"] = 0
        frames = calculate(config, data)
        self.assertEqual(frames["daily"].nav.iloc[-1], 1000)

    def test_snapshot_hashes_and_roundtrip(self):
        _, data = fixture()
        with tempfile.TemporaryDirectory() as directory:
            path = save_snapshot(data, directory)
            loaded = load_snapshot(path)
            self.assertEqual(len(loaded.prices), len(data.prices))
            with (path / "prices.csv").open("a") as file:
                file.write("\n")
            with self.assertRaisesRegex(ValueError, "несовпадение хеша"):
                load_snapshot(path)

    def test_future_close_cannot_change_an_earlier_trade(self):
        config, data = fixture()
        first = calculate(config, data)["trades"].iloc[0]
        data.prices.loc[5:, "close"] = 120.0
        second = calculate(config, data)["trades"].iloc[0]
        self.assertEqual(first.notional, second.notional)
        self.assertLess(first.decision_date, first.date)

    def test_execution_day_volume_cannot_change_opening_decision(self):
        config, data = fixture()
        first = calculate(config, data)["trades"].iloc[0]
        data.prices.loc[1, "volume"] = 0
        second = calculate(config, data)["trades"].iloc[0]
        self.assertEqual(first.date, second.date)
        self.assertEqual(first.notional, second.notional)


if __name__ == "__main__":
    unittest.main()
