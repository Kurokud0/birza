"""Проверки сохранения истории и согласования новых дивидендов без сети."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from data_pipeline.refresh import append_history, provider_dividends
from portfolio_app.data import MarketData


def dividend_fixture():
    dates = pd.bdate_range("2020-01-02", "2020-01-10")
    old = pd.DataFrame(
        [
            {
                "event_id": "old",
                "ticker": "AAA",
                "record_date": "2020-01-06",
                "ex_date": pd.Timestamp("2020-01-03"),
                "payment_date": pd.Timestamp("2020-01-07"),
                "amount": 10.0,
                "currency": "RUB",
                "source": "fixture",
            }
        ]
    )
    data = MarketData(
        pd.DataFrame({"ticker": ["AAA"], "trading_date": [dates[0]]}),
        pd.DataFrame(),
        dates,
        old,
        {
            "dividend_coverage": {
                "AAA": {"verified": True, "start": "2020-01-02", "end": "2020-01-06"}
            }
        },
    )
    events = [
        {
            "recordDate": "2020-01-06T00:00:00Z",
            "lastBuyDate": "2020-01-02T00:00:00Z",
            "paymentDate": "2020-01-07T00:00:00Z",
            "dividendNet": {"units": "10", "nano": 0, "currency": "rub"},
        },
        {
            "recordDate": "2020-01-10T00:00:00Z",
            "lastBuyDate": "2020-01-08T00:00:00Z",
            "paymentDate": "2020-01-13T00:00:00Z",
            "dividendNet": {"units": "5", "nano": 0, "currency": "rub"},
        },
    ]
    return data, events


class UpdateTests(unittest.TestCase):
    def test_append_preserves_verified_prefix(self):
        old = pd.DataFrame(
            {
                "trading_date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
                "value": [1.0, 2.0],
            }
        )
        fresh = pd.DataFrame(
            {
                "trading_date": pd.to_datetime(["2024-01-02", "2024-01-03"]),
                "value": [2.0, 3.0],
            }
        )
        result = append_history(
            old, fresh, ["trading_date"], ["value"], pd.Timestamp("2024-01-02")
        )
        pd.testing.assert_frame_equal(result.iloc[:2], old)
        self.assertEqual(result.value.tolist(), [1, 2, 3])
        fresh.loc[0, "value"] = 20.0
        with self.assertRaisesRegex(ValueError, "пересмотрел"):
            append_history(
                old, fresh, ["trading_date"], ["value"], pd.Timestamp("2024-01-02")
            )

    def test_duplicate_and_nonfinite_rows_rejected(self):
        old = pd.DataFrame(
            {"trading_date": pd.to_datetime(["2024-01-01"]), "value": [1.0]}
        )
        for fresh in [pd.concat([old, old]), old.assign(value=float("nan"))]:
            with self.assertRaises(ValueError):
                append_history(
                    old, fresh, ["trading_date"], ["value"], pd.Timestamp("2024-01-01")
                )

    def reconcile(self, data, events):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "AAA.json").write_text(
                json.dumps(
                    {"source": "test-provider", "response": {"dividends": events}}
                ),
                encoding="utf-8",
            )
            with patch(
                "data_pipeline.refresh.download_tbank_dividends", return_value=root
            ):
                return provider_dividends(
                    data,
                    root,
                    date(2020, 1, 10),
                    lambda *args: None,
                    pd.Timestamp("2020-01-06"),
                )

    def test_new_events_use_next_real_session_and_extend_coverage(self):
        data, events = dividend_fixture()
        result, coverage, hashes = self.reconcile(data, events)
        self.assertEqual(len(result), 2)
        self.assertEqual(result.iloc[0].event_id, "old")
        self.assertEqual(result.iloc[1].ex_date, pd.Timestamp("2020-01-09"))
        self.assertEqual(coverage["AAA"]["end"], "2020-01-10")
        self.assertIn("AAA", hashes)
        self.assertEqual(data.metadata["dividend_coverage"]["AAA"]["end"], "2020-01-06")

    def test_history_restatement_or_missing_history_requires_review(self):
        for change in ["amount", "missing", "extra"]:
            data, events = dividend_fixture()
            if change == "amount":
                events[0]["dividendNet"]["units"] = "11"
            if change == "missing":
                events.pop(0)
            if change == "extra":
                events.append({**events[0], "recordDate": "2020-01-04T00:00:00Z"})
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.reconcile(data, events)

    def test_unknown_payment_or_non_session_last_buy_rejected(self):
        for change in ["payment", "calendar"]:
            data, events = dividend_fixture()
            if change == "payment":
                events[-1].pop("paymentDate")
            else:
                events[-1]["lastBuyDate"] = "2020-01-05T00:00:00Z"
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.reconcile(data, events)

    def test_dividend_after_last_session_is_not_accrued_early(self):
        data, events = dividend_fixture()
        events[-1]["lastBuyDate"] = "2020-01-10T00:00:00Z"
        result, coverage, _ = self.reconcile(data, events)
        self.assertEqual(len(result), 1)
        self.assertEqual(coverage["AAA"]["end"], "2020-01-10")


if __name__ == "__main__":
    unittest.main()
