import unittest

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from portfolio_app.config import PortfolioConfig
from portfolio_app.data import DIVIDEND_COLUMNS, MarketData
from portfolio_app.engine import calculate
from research.comparison import LedgerEnv, capped_weights, prepare, samples


class ComparisonTests(unittest.TestCase):
    def test_caps_preserve_exposure_and_exclude_unavailable_assets(self):
        weights = capped_weights([1000, 2, 1, 1, 1, 1, 1], [True] * 6 + [False])
        self.assertAlmostEqual(weights.sum(), 0.5)
        self.assertLessEqual(weights.max(), 0.1)
        self.assertEqual(weights[-1], 0)

    def test_training_mask_and_exact_ledger_reward(self):
        dates = pd.bdate_range("2020-01-02", periods=450)
        tickers = tuple("ABCDEF")
        prices = pd.concat(
            [
                pd.DataFrame(
                    {
                        "ticker": ticker,
                        "trading_date": dates,
                        "open": 100 * np.exp(np.arange(len(dates)) * 0.0002),
                        "close": 100 * np.exp(np.arange(len(dates)) * 0.0002),
                        "volume": 1000.0,
                    }
                )
                for ticker in tickers
            ],
            ignore_index=True,
        )
        data = MarketData(
            prices,
            pd.DataFrame({"trading_date": dates, "yield_1y_pct": 5.0}),
            dates,
            pd.DataFrame(columns=DIVIDEND_COLUMNS),
            {},
        )
        panel = prepare(data, tickers)
        np.testing.assert_array_equal(
            panel["sequences"][100, 0], panel["values"][81:101, 0]
        )
        original_prices = data.prices.copy()
        data.prices.loc[data.prices.trading_date > dates[200], "close"] *= 1.1
        changed = prepare(data, tickers)
        np.testing.assert_array_equal(
            panel["sequences"][100], changed["sequences"][100]
        )
        data.prices = original_prices
        _, _, mask = samples(panel, end="2020-12-30")
        _, _, dated = samples(panel, start="2020-09-01", end="2020-12-30")
        self.assertTrue(
            (
                panel["dates"].to_numpy()[np.where(dated)[0]]
                >= np.datetime64("2020-09-01")
            ).all()
        )
        self.assertTrue(
            (
                panel["target_ends"].to_numpy()[np.where(mask)[0]]
                <= np.datetime64("2020-12-30")
            ).all()
        )
        raw = panel["values"].reshape(-1, 8)
        scaler = StandardScaler().fit(raw[np.isfinite(raw).all(axis=1)])
        config = PortfolioConfig(
            tickers,
            "2020-07-01",
            "2021-01-01",
            preset="custom",
            exposure=0.5,
            return_mode="price_only",
        )
        env = LedgerEnv(data, config, panel, scaler)
        env.reset(seed=42)
        rewards = []
        while True:
            obs, reward, terminated, truncated, _ = env.step(np.zeros(len(tickers)))
            self.assertFalse(terminated)
            self.assertTrue(np.isfinite(obs).all())
            rewards.append(reward)
            if truncated:
                break
        baseline = calculate(env.episode_config, data)
        self.assertAlmostEqual(
            env.previous_nav, baseline["daily"].nav.iloc[-1], places=7
        )
        self.assertAlmostEqual(
            sum(rewards), 100 * np.log(env.previous_nav / config.capital), places=9
        )
        self.assertTrue(np.any(obs != 0))


if __name__ == "__main__":
    unittest.main()
