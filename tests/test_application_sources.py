import json
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from portfolio_app.data import DIVIDEND_COLUMNS, MarketData
from portfolio_app.sources import download_tbank_dividends, reconcile_tcsg


class SourceTests(unittest.TestCase):
    def test_alias_factor_is_measured_and_double_adjustment_rejected(self):
        dates = pd.bdate_range("2024-10-01", periods=20)
        old = pd.DataFrame(
            {
                "trading_date": dates,
                "open": np.arange(100, 120.0),
                "close": np.arange(101, 121.0),
            }
        )
        new = old.copy()
        new[["open", "close"]] *= 0.1
        original = old.assign(ticker="TCSG", volume=100)
        data = MarketData(
            original, pd.DataFrame(), dates, pd.DataFrame(columns=DIVIDEND_COLUMNS), {}
        )
        with patch(
            "portfolio_app.sources._candles", side_effect=[(old, "old"), (new, "new")]
        ):
            reconcile_tcsg(data)
        np.testing.assert_allclose(data.prices.close, old.close * 0.1)
        np.testing.assert_allclose(original.close, old.close)
        self.assertEqual(
            data.metadata["adjustments"][0]["verified_overlap_sessions"], 20
        )
        with (
            patch(
                "portfolio_app.sources._candles",
                side_effect=[(old, "old"), (new, "new")],
            ),
            self.assertRaisesRegex(ValueError, "повторную корректировку"),
        ):
            reconcile_tcsg(data)

    def test_dividend_api_download_stays_unverified_and_does_not_store_token(self):
        instrument = MagicMock(ok=True)
        instrument.json.return_value = {"instrument": {"figi": "test"}}
        events = MagicMock(ok=True)
        events.json.return_value = {
            "dividends": [{"paymentDate": "2023-07-01T00:00:00Z"}]
        }
        session = MagicMock()
        session.post.side_effect = [instrument, events]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("portfolio_app.settings.tbank_token", return_value="not_real_token"),
            patch("portfolio_app.sources.requests.Session") as factory,
        ):
            factory.return_value.__enter__.return_value = session
            path = download_tbank_dividends(
                ["SBER"], "2020-01-01", "2023-12-31", directory
            )
            content = (path / "SBER.json").read_text(encoding="utf-8")
            self.assertNotIn("not_real_token", content)
            self.assertEqual(json.loads(content)["review_status"], "unverified")

    def test_dividend_api_needs_local_token(self):
        with (
            patch("portfolio_app.settings.tbank_token", return_value=None),
            self.assertRaisesRegex(ValueError, "settings.json"),
        ):
            download_tbank_dividends(["SBER"], "2020-01-01", "2023-12-31")


if __name__ == "__main__":
    unittest.main()
