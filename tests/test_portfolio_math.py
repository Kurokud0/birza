import unittest

import numpy as np
import pandas as pd

from portfolio_app.math import (
    holding_period,
    maximum_drawdown,
    solve_mean_variance,
    validate_price_jumps,
)


class PortfolioMathTests(unittest.TestCase):
    def test_drawdown_includes_initial_capital_and_first_loss(self):
        self.assertAlmostEqual(maximum_drawdown([-0.1, 0.05]), -0.1)
        self.assertAlmostEqual(maximum_drawdown([0.1, 0.05]), 0)

    def test_mean_variance_matches_analytic_solution(self):
        mu = np.array([0.06, 0.03])
        covariance = np.diag([0.04, 0.09])
        weights, rf, _ = solve_mean_variance(mu, covariance, 0.01, 2, 0.8, 1)
        expected = np.linalg.solve(2 * covariance, mu - 0.01)
        np.testing.assert_allclose(weights, expected, atol=1e-5)
        self.assertAlmostEqual(rf + weights.sum(), 1)

    def test_fixed_exposure_and_infeasible_limits(self):
        weights, rf, _ = solve_mean_variance(
            np.ones(3), np.eye(3), 0.01, 2, 0.1, 0.7, 0.7
        )
        np.testing.assert_allclose(weights, [0.1, 0.1, 0.1], atol=1e-6)
        self.assertAlmostEqual(rf, 0.7)
        with self.assertRaisesRegex(ValueError, "Недостаточно акций"):
            solve_mean_variance(np.ones(2), np.eye(2), 0.01, 2, 0.1, 0.3)

    def test_buy_and_hold_matches_shares_not_daily_rebalanced_weights(self):
        period = holding_period([[1.0, 0.0], [0.0, 1.0]], [0, 0], [0.5, 0.5], 0)
        np.testing.assert_allclose(period["gross_return"], [0.5, 1 / 3])
        self.assertAlmostEqual(np.prod(1 + period["gross_return"]), 2.0)
        np.testing.assert_allclose(period["final_weights"], [0.5, 0.5])

    def test_cash_only_compounds(self):
        period = holding_period([[0.5], [-0.5]], [0.01, 0.02], [0], 1)
        np.testing.assert_allclose(period["gross_return"], [0.01, 0.02])
        np.testing.assert_allclose(period["rf_weight"], [1, 1])

    def test_price_discontinuity_fails_instead_of_silent_clipping(self):
        frame = pd.DataFrame(
            {
                "ticker": ["TCSG", "TCSG"],
                "trading_date": pd.to_datetime(["2024-11-27", "2024-11-28"]),
                "close": [2384.8, 236.7],
            }
        )
        with self.assertRaisesRegex(ValueError, "корпоративные действия"):
            validate_price_jumps(frame)


if __name__ == "__main__":
    unittest.main()
