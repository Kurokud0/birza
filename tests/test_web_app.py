"""Проверка границы браузера и сервиса; расчёты тестируются отдельно."""

import importlib.util
import unittest
from unittest.mock import MagicMock, patch

WEB_AVAILABLE = importlib.util.find_spec("flask") is not None
if WEB_AVAILABLE:
    from web_app.app import create_app
    from web_app.data import validated_config

SNAPSHOT = "66f77260-c355-4434-8dd1-c82276c80b91"
VERSION = "11111111-1111-4111-8111-111111111111"
SOURCE = {
    "snapshot_id": SNAPSHOT,
    "start": "2020-01-03",
    "end": "2026-09-21",
    "instruments": [
        {
            "ticker": "SBER",
            "dividends": {"verified": True, "start": "2020-01-03", "end": "2026-09-21"},
        }
    ],
}


def config(**changes):
    values = {
        "tickers": ["SBER"],
        "start": "2024-01-03",
        "end": "2026-09-21",
        "preset": "custom",
        "exposure": 0.5,
        "max_weight": 0.5,
    }
    return {**values, **changes}


@unittest.skipUnless(
    WEB_AVAILABLE, "Установите requirements-web.txt для проверки интерфейса"
)
class WebTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(
            TESTING=True, ROLE_PASSWORDS={"analyst": "test", "admin": "admin-test"}
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session.update(csrf="test-token", role="analyst")
        self.headers = {"X-CSRF-Token": "test-token"}

    def test_page_and_assets_without_database(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Мои портфели", response.get_data(as_text=True))
        self.assertIn("<title>Портфели</title>", response.get_data(as_text=True))
        self.assertNotIn("Локальное приложение", response.get_data(as_text=True))
        self.assertIn(
            "frame-ancestors 'none'", response.headers["Content-Security-Policy"]
        )
        for path in ["app.js", "chart.js", "app.css"]:
            response = self.client.get("/static/" + path)
            self.assertEqual(response.status_code, 200)
            response.close()

    def test_local_host_and_csrf(self):
        self.assertEqual(
            self.client.get("/", headers={"Host": "evil.example"}).status_code, 403
        )
        self.assertEqual(self.client.post("/api/portfolios", json={}).status_code, 403)
        headers = {**self.headers, "Origin": "https://evil.example"}
        self.assertEqual(
            self.client.post("/api/portfolios", json={}, headers=headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/portfolios", data="hello", headers=self.headers
            ).status_code,
            415,
        )

    @patch("web_app.app.service.create_portfolio")
    @patch("web_app.data.catalog", return_value=SOURCE)
    def test_create_without_user_supplied_name(self, catalog, create):
        create.return_value = {"portfolio_id": VERSION, "version_id": VERSION}
        response = self.client.post(
            "/api/portfolios",
            json={"snapshot_id": SNAPSHOT, "config": config()},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(create.call_args.args[0], "Портфель")

    @patch("web_app.app.service.create_portfolio")
    @patch("web_app.data.catalog", return_value=SOURCE)
    def test_create_saves_configuration_without_running_engine(self, catalog, create):
        create.return_value = {"portfolio_id": VERSION, "version_id": VERSION}
        response = self.client.post(
            "/api/portfolios",
            headers=self.headers,
            json={"name": "Мой портфель", "snapshot_id": SNAPSHOT, "config": config()},
        )
        self.assertEqual(response.status_code, 201)
        name, saved = create.call_args.args
        self.assertEqual(name, "Мой портфель")
        self.assertEqual(saved.exposure, 0.5)

    @patch("web_app.app.service.enqueue", return_value=VERSION)
    @patch("web_app.data.catalog", return_value=SOURCE)
    @patch("web_app.app.service.get_version", return_value={"config": config()})
    def test_queue_validates_saved_version(self, get_version, catalog, enqueue):
        response = self.client.post(
            f"/api/versions/{VERSION}/jobs",
            headers=self.headers,
            json={"snapshot_id": SNAPSHOT},
        )
        self.assertEqual(response.status_code, 202)
        enqueue.assert_called_once_with(VERSION, SNAPSHOT, register_on_disk=False)

    @patch("web_app.app.service.read_results", return_value=[{"nav": 1100}])
    @patch(
        "web_app.app.service.get_run",
        return_value={
            "experiment": "application_portfolio",
            "config": {"parameters": {"portfolio": config()}},
        },
    )
    def test_result_pages_and_unknown_datasets(self, get_run, read):
        result = self.client.get(f"/api/runs/{VERSION}?dataset=daily&offset=1000")
        self.assertEqual(result.json["rows"], [{"nav": 1100}])
        read.assert_called_once_with(VERSION, "daily", 1000, 1000)
        self.assertEqual(
            self.client.get(f"/api/runs/{VERSION}?dataset=unknown").status_code, 422
        )
        self.assertEqual(
            self.client.get(f"/api/runs/{VERSION}?offset=nan").status_code, 422
        )

    @patch(
        "web_app.app.service.read_results",
        return_value=[{"date": "2024-01-03", "nav": 1234, "extra": "ignored"}],
    )
    @patch(
        "web_app.app.service.get_run",
        return_value={"experiment": "application_portfolio"},
    )
    def test_csv_contains_saved_values(self, get_run, read):
        result = self.client.get(f"/api/runs/{VERSION}/history.csv")
        self.assertEqual(result.status_code, 200)
        self.assertIn("2024-01-03;1234;", result.get_data(as_text=True))
        self.assertIn("attachment", result.headers["Content-Disposition"])
        self.assertNotIn("ignored", result.get_data(as_text=True))

    def test_configuration_rejects_unavailable_data_and_invalid_values(self):
        for values in [
            config(tickers=["UNKNOWN"]),
            config(capital=True),
            config(start="2019-01-01"),
            config(end="2026-11-10"),
            config(lookback=1.5),
            config(unknown=True),
            config(tickers=[]),
            config(exposure=float("nan")),
        ]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                validated_config(values, SOURCE)
        missing = {**SOURCE, "instruments": [{"ticker": "SBER", "dividends": {}}]}
        with self.assertRaisesRegex(ValueError, "дивидендное покрытие"):
            validated_config(config(), missing)
        self.assertEqual(
            validated_config(config(return_mode="price_only"), missing).exposure, 0.5
        )

    def test_named_preset_does_not_accept_custom_exposure(self):
        result = validated_config(config(preset="conservative", exposure=0.5), SOURCE)
        self.assertEqual(result.exposure, 0.2)

    @patch(
        "web_app.data.delete_portfolio",
        return_value={"deleted": True, "runs_deleted": 2},
    )
    def test_delete_requires_csrf_and_calls_transaction(self, remove):
        url = f"/api/portfolios/{VERSION}/delete"
        self.assertEqual(self.client.post(url, json={}).status_code, 403)
        remove.assert_not_called()
        response = self.client.post(url, json={}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["deleted"])
        remove.assert_called_once_with(VERSION)

    def test_minimum_variance_needs_warmup_history(self):
        source = {**SOURCE, "risk_start": "2020-04-01"}
        with self.assertRaisesRegex(ValueError, "60 доходностей"):
            validated_config(config(method="min_variance", start="2020-01-06"), source)
        result = validated_config(config(method="min_variance"), source)
        self.assertEqual(result.method, "min_variance")

    @patch("portfolio_app.updates.enqueue", return_value=VERSION)
    def test_update_button_enqueues_without_running_network_in_request(self, enqueue):
        self.assertEqual(
            self.client.post("/api/data-updates", json={}).status_code, 403
        )
        denied = self.client.post("/api/data-updates", json={}, headers=self.headers)
        self.assertEqual(denied.status_code, 403)
        enqueue.assert_not_called()
        with self.client.session_transaction() as session:
            session["role"] = "admin"
        response = self.client.post("/api/data-updates", json={}, headers=self.headers)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json["update_id"], VERSION)

    @patch("portfolio_app.updates.list_updates", return_value=[])
    def test_update_history_endpoint(self, listing):
        response = self.client.get("/api/data-updates")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"updates": []})

    def test_manually_registered_draft_is_not_offered_as_ready_data(self):
        from web_app.data import snapshots

        cursor = MagicMock()
        cursor.fetchall.return_value = [
            {
                "snapshot_id": VERSION,
                "created_at": "2026-11-10",
                "coverage": {"SBER": {"verified": True}},
                "refresh_status": "needs_review",
            }
        ]
        with patch(
            "web_app.data.service.transaction",
            side_effect=lambda action: action(cursor),
        ):
            self.assertEqual(snapshots(), [])

    @patch(
        "web_app.app.service.list_jobs",
        side_effect=RuntimeError("SECRET_DATABASE_DETAILS"),
    )
    def test_internal_error_is_not_returned_to_browser(self, jobs):
        with self.assertLogs(self.app.logger, level="ERROR"):
            response = self.client.get("/api/jobs")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("SECRET_DATABASE_DETAILS", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
