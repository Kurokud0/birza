"""Проверки единого источника настроек без чтения реальных секретов."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portfolio_app import db, settings


class SettingsTests(unittest.TestCase):
    def test_missing_settings_does_not_silently_use_example(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                settings, "SETTINGS_PATH", Path(directory) / "missing.json"
            ):
                with self.assertRaisesRegex(RuntimeError, "settings.example"):
                    settings.load_settings()

    def test_db_has_no_environment_override(self):
        value = {"database": {"host": "configured", "password": "dummy"}}
        with (
            patch("portfolio_app.db.load_settings", return_value=value),
            patch.dict("os.environ", {"PGHOST": "wrong"}),
            patch("portfolio_app.db.psycopg2.connect") as connect,
        ):
            db.get_connection()
            connect.assert_called_once_with(**value["database"])

    def test_token_has_no_environment_override(self):
        with (
            patch(
                "portfolio_app.settings.load_settings",
                return_value={"tbank_token": "dummy"},
            ),
            patch.dict("os.environ", {"TINVEST_TOKEN": "wrong"}),
        ):
            self.assertEqual(settings.tbank_token(), "dummy")

    def test_save_token_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            value = {"tbank_token": "old", "companies": {"SBER": "Банк"}}
            with (
                patch("portfolio_app.settings.load_settings", return_value=value),
                patch("portfolio_app.settings.SETTINGS_PATH", path),
            ):
                settings.save_tbank_token(" new ")
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(stored["tbank_token"], "new")
            self.assertEqual(stored["companies"], value["companies"])


class DatabaseWriteTests(unittest.TestCase):
    def test_batch_commits_and_closes_connection(self):
        from unittest.mock import MagicMock

        connection = MagicMock()
        rows = [(1, "A"), (2, "B")]
        with (
            patch("portfolio_app.db.get_connection", return_value=connection),
            patch("portfolio_app.db.execute_batch") as execute,
        ):
            db.write_rows("INSERT", rows)
        execute.assert_called_once_with(
            connection.cursor.return_value.__enter__.return_value,
            "INSERT",
            rows,
            page_size=1000,
        )
        connection.commit.assert_called_once()
        connection.rollback.assert_not_called()
        connection.close.assert_called_once()

    def test_batch_failure_rolls_back_and_closes_connection(self):
        from unittest.mock import MagicMock

        connection = MagicMock()
        with (
            patch("portfolio_app.db.get_connection", return_value=connection),
            patch(
                "portfolio_app.db.execute_batch", side_effect=RuntimeError("failure")
            ),
        ):
            with self.assertRaises(RuntimeError):
                db.write_rows("INSERT", [(1,)])
        connection.commit.assert_not_called()
        connection.rollback.assert_called_once()
        connection.close.assert_called_once()
