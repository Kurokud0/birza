"""Проверки действующих архитектур моделей и запуска работы с данными."""

import contextlib
import io
import unittest
from unittest.mock import patch

import pandas as pd
import torch

from data_pipeline import __main__ as pipeline
from portfolio_app.cli import RussianArgumentParser
from research import models as dl


def legacy_tft_forward(model, x):
    weights = torch.softmax(model.feature_weights(x), dim=-1)
    embedded = torch.stack(
        [layer(x[..., i : i + 1]) for i, layer in enumerate(model.feature_embeddings)],
        dim=2,
    )
    selected = (embedded * weights.unsqueeze(-1)).sum(dim=2)
    local, _ = model.local_lstm(selected)
    attended, _ = model.attention(local, local, local, need_weights=False)
    fused = model.gated_residual(model.attn_norm(local + attended))
    return model.head(fused[:, -1, :]).squeeze(-1)


class ForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_tft_values_and_gradients_match_original(self):
        torch.manual_seed(3)
        model = dl.TFTLiteReturnModel(8).eval()
        x = torch.randn(7, 20, 8)
        old = legacy_tft_forward(model, x)
        old.sum().backward()
        old_gradients = {name: p.grad.clone() for name, p in model.named_parameters()}
        model.zero_grad(set_to_none=True)
        new = model(x)
        new.sum().backward()
        torch.testing.assert_close(new, old, atol=1e-6, rtol=1e-5)
        for name, p in model.named_parameters():
            torch.testing.assert_close(
                p.grad, old_gradients[name], atol=2e-5, rtol=2e-4
            )


class PipelineTests(unittest.TestCase):
    def test_empty_increment_does_not_call_source_or_saver(self):
        from unittest.mock import Mock

        from data_pipeline import etl

        loader, saver = Mock(), Mock()
        with (
            patch.object(etl, "get_last_date", return_value=etl.date.today()),
            patch.object(etl, "write_log") as log,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            success = etl.load_dataset("Проверка", "raw.test", loader, saver)
        self.assertTrue(success)
        loader.assert_not_called()
        saver.assert_not_called()
        self.assertEqual(log.call_args.args[5:7], ("SUCCESS", 0))

    def test_loader_receives_code_and_period_then_saves_rows(self):
        from unittest.mock import Mock

        from data_pipeline import etl

        frame = pd.DataFrame({"close": [100, 101]})
        loader, saver = Mock(return_value=frame), Mock()
        with (
            patch.object(etl, "get_last_date", return_value=None),
            patch.object(etl, "write_log") as log,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            success = etl.load_dataset(
                "Проверка", "raw.test", loader, saver, code="AAA", code_column="ticker"
            )
        self.assertTrue(success)
        loader.assert_called_once_with("AAA", "2020-01-01", str(etl.date.today()))
        saver.assert_called_once_with(frame)
        self.assertEqual(log.call_args.args[5:7], ("SUCCESS", 2))

    def test_loader_failure_is_logged_without_saving(self):
        from unittest.mock import Mock

        from data_pipeline import etl

        saver = Mock()
        with (
            patch.object(etl, "get_last_date", return_value=None),
            patch.object(
                etl, "retry_call", side_effect=RuntimeError("Сеть недоступна")
            ),
            patch.object(etl, "write_log") as log,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            success = etl.load_dataset("Проверка", "raw.test", Mock(), saver)
        self.assertFalse(success)
        saver.assert_not_called()
        self.assertEqual(log.call_args.args[5], "FAILED")

    def test_etl_main_reports_failure_after_processing_other_sources(self):
        from data_pipeline import etl

        with (
            patch.object(etl, "run_moex", return_value=False),
            patch.object(etl, "run_indices", return_value=True),
            patch.object(etl, "run_currency", return_value=True),
            patch.object(etl, "run_metals", return_value=True),
            patch.object(etl, "run_key_rate", return_value=True),
            patch.object(etl, "run_zcyc", return_value=True) as last,
        ):
            with (
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaisesRegex(RuntimeError, "Акции MOEX"),
            ):
                etl.main([])
        last.assert_called_once()

    def test_last_date_filter_passes_value_separately_from_sql(self):
        from unittest.mock import MagicMock

        from data_pipeline import etl

        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (None,)
        with (
            patch.object(etl, "FULL_RELOAD", False),
            patch.object(etl, "get_connection", return_value=connection),
        ):
            etl.get_last_date("raw.moex_candles", "begin", "ticker", "A'B")
        self.assertEqual(cursor.execute.call_args.args[1], ("A'B",))
        connection.close.assert_called_once()

    def test_cli_help_is_russian_and_command_names_stay_compatible(self):
        parser = RussianArgumentParser(prog="проверка")
        parser.add_argument("--limit", type=int)
        self.assertIn("Использование:", parser.format_help())
        self.assertIn("Параметры", parser.format_help())
        self.assertIn("Показать справку", parser.format_help())
        self.assertEqual(parser.parse_args(["--limit", "5"]).limit, 5)

    def test_cli_type_error_is_russian(self):
        parser = RussianArgumentParser(prog="проверка")
        parser.add_argument("--limit", type=int)
        output = io.StringIO()
        with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as error:
            parser.parse_args(["--limit", "ошибка"])
        self.assertEqual(error.exception.code, 2)
        self.assertIn("недопустимое целое число", output.getvalue())

    def test_full_reload_does_not_use_existing_last_date(self):
        from data_pipeline import etl

        with (
            patch.object(etl, "FULL_RELOAD", True),
            patch.object(etl, "get_connection") as connect,
        ):
            self.assertIsNone(etl.get_last_date("raw.moex_prices", "trading_date"))
        connect.assert_not_called()

    def test_dry_run_starts_no_process(self):
        with (
            patch.object(pipeline.subprocess, "run") as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(pipeline.main(["--dry-run"]), 0)
        run.assert_not_called()
        self.assertNotIn("rl", pipeline.STEPS)
        self.assertNotIn("backtest", pipeline.STEPS)

    def test_stops_after_failed_step(self):
        with (
            patch.object(pipeline.subprocess, "run") as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            run.return_value.returncode = 7
            self.assertEqual(pipeline.main(["--steps", "etl", "quality"]), 7)
        self.assertEqual(run.call_count, 1)
