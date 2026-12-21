import base64
import hashlib
import unittest
import zlib
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

import portfolio_app.store as store


class StoreTests(unittest.TestCase):
    def test_source_archive_roundtrip_preserves_unicode_and_bytes(self):
        from portfolio_app import service

        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        with patch.object(store, "execute_values"):
            store.save_experiment("unicode", {}, {}, connection=conn)
        archive_call = next(
            call
            for call in cursor.execute.call_args_list
            if "INSERT INTO mart.code_versions" in call.args[0]
        )
        version, artifact = archive_call.args[1]
        files = artifact.adapted
        self.assertIn("data_pipeline/etl.py", files)
        self.assertIn("research/comparison.py", files)
        self.assertIn("portfolio_app/database.sql", files)
        self.assertNotIn("local_db.json", files)
        hashes = {
            name: hashlib.sha256(zlib.decompress(base64.b64decode(value))).hexdigest()
            for name, value in files.items()
        }
        self.assertEqual(
            hashlib.sha256(
                store.json.dumps(hashes, sort_keys=True).encode()
            ).hexdigest(),
            version,
        )
        original = "# Русский текст → 📈\r\n"
        cursor.fetchone.return_value = {
            "encoding": "zlib+base64",
            "files": {
                "example.py": base64.b64encode(
                    zlib.compress(original.encode())
                ).decode()
            },
        }
        with patch.object(
            service, "transaction", side_effect=lambda action: action(cursor)
        ):
            self.assertEqual(
                service.get_code_version(version), {"example.py": original}
            )

    def test_external_connection_transaction_is_owned_by_caller(self):
        conn = MagicMock()
        with patch.object(store, "execute_values"):
            store.save_experiment(
                "test", {"daily": pd.DataFrame({"value": [1]})}, {}, connection=conn
            )
        conn.commit.assert_not_called()
        conn.rollback.assert_not_called()
        conn.close.assert_not_called()

    def test_batched_serialization_preserves_dates_and_nulls(self):
        frame = pd.DataFrame(
            {
                "date": pd.to_datetime(["2024-01-01", "2024-01-02", None]),
                "value": [0.12345678901234, np.nan, 3.0],
            }
        )
        batches = list(store.frame_batches(frame, batch_size=2))
        self.assertEqual([start for start, _ in batches], [0, 2])
        self.assertTrue(batches[0][1][0]["date"].startswith("2024-01-01"))
        self.assertIsNone(batches[0][1][1]["value"])
        self.assertIsNone(batches[1][1][0]["date"])
        self.assertAlmostEqual(
            batches[0][1][0]["value"], frame.value.iloc[0], places=14
        )

    def test_append_only_and_distinct_runs(self):
        conn = MagicMock()
        with (
            patch.object(store, "get_connection", return_value=conn),
            patch.object(store, "execute_values") as insert,
        ):
            first = store.save_experiment(
                "test", {"daily": pd.DataFrame({"value": [1, 2]})}, {}
            )
            second = store.save_experiment(
                "test", {"daily": pd.DataFrame({"value": [3]})}, {}
            )
        self.assertNotEqual(first, second)
        self.assertEqual(conn.commit.call_count, 2)
        conn.rollback.assert_not_called()
        self.assertEqual(insert.call_count, 2)
        statements = " ".join(
            str(call)
            for call in conn.cursor.return_value.__enter__.return_value.execute.call_args_list
        )
        for forbidden in ["DROP ", "DELETE ", "TRUNCATE "]:
            self.assertNotIn(forbidden, statements.upper())

    def test_write_failure_rolls_back_and_closes_connection(self):
        conn = MagicMock()
        with (
            patch.object(store, "get_connection", return_value=conn),
            patch.object(
                store, "execute_values", side_effect=RuntimeError("Ошибка записи")
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "Ошибка записи"):
                store.save_experiment(
                    "test", {"daily": pd.DataFrame({"value": [1]})}, {}
                )
        conn.commit.assert_not_called()
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
