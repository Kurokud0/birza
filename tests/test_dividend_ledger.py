import unittest

import pandas as pd

from portfolio_app.cash import CashCurve
from portfolio_app.dividends import DividendLedger
from portfolio_app.engine import risk_returns


class DividendLedgerTests(unittest.TestCase):
    def test_dividend_gap_is_not_a_loss_in_total_return_covariance(self):
        dates = pd.to_datetime(["2023-01-02", "2023-01-03"])
        prices = pd.DataFrame({"AAA": [100.0, 90.0]}, index=dates)
        events = pd.DataFrame([{"ex_date": dates[1], "ticker": "AAA", "amount": 10.0}])
        result = risk_returns(prices, events, DividendLedger())
        self.assertAlmostEqual(result.AAA.iloc[-1], 0)

    def test_receivable_revalues_without_future_fx(self):
        fx = pd.DataFrame(
            {
                "currency": ["USD"] * 3,
                "trading_date": pd.to_datetime(
                    ["2023-01-02", "2023-01-04", "2023-01-06"]
                ),
                "rate": [70.0, 75.0, 1000.0],
            }
        )
        ledger = DividendLedger(fx)
        ledger.add("2023-01-05", 10, "USD")
        self.assertEqual(ledger.value("2023-01-03"), 700)
        self.assertEqual(ledger.value("2023-01-04"), 750)
        cash = ledger.settle(
            0, pd.Timestamp("2023-01-02"), pd.Timestamp("2023-01-05"), lambda a, b: 1
        )
        self.assertEqual(cash, 750)
        self.assertEqual(ledger.value("2023-01-06"), 0)

    def test_weekend_payment_starts_earning_cash_yield_on_payment_date(self):
        dates = pd.to_datetime(["2023-01-06", "2023-01-09"])
        rates = pd.Series([10.0], index=pd.to_datetime(["2023-01-01"]))
        curve = CashCurve(dates.min(), dates.max(), rates)
        ledger = DividendLedger()
        ledger.add("2023-01-07", 100)
        actual = ledger.settle(100, dates[0], dates[1], curve.growth)
        self.assertAlmostEqual(
            actual, 100 * 1.1 ** (3 / 365.25) + 100 * 1.1 ** (2 / 365.25)
        )

    def test_missing_currency_fails(self):
        ledger = DividendLedger()
        ledger.add("2023-01-05", 10, "USD")
        with self.assertRaisesRegex(ValueError, "Отсутствует история валютных курсов"):
            ledger.value("2023-01-03")

    def test_same_day_payment_not_accrued_twice(self):
        ledger = DividendLedger()
        ledger.add("2023-01-05", 100)
        self.assertEqual(
            ledger.settle(
                0,
                pd.Timestamp("2023-01-05"),
                pd.Timestamp("2023-01-05"),
                lambda a, b: 1,
            ),
            100,
        )
        self.assertEqual(
            ledger.settle(
                100,
                pd.Timestamp("2023-01-05"),
                pd.Timestamp("2023-01-05"),
                lambda a, b: 1,
            ),
            100,
        )
