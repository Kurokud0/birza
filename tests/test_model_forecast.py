"""Проверки рабочего инференса, масштаба риска и HTTP-границы прогноза."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from portfolio_app.inference import calibration, ensemble_predict, portfolio_risk
from web_app.app import create_app

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "research_runs/acd1158d-6a3f-4bea-b85d-04b772035b5c"


class ForecastMathTests(unittest.TestCase):
    def test_risk_scales_with_stock_exposure(self):
        rng = np.random.default_rng(42)
        values = rng.normal(0, 0.01, (126, 2, 8))
        vol = np.array([0.2, 0.3])
        full = portfolio_risk(values, 125, np.array([0.5, 0.5]), vol)
        half = portfolio_risk(values, 125, np.array([0.25, 0.25]), vol)
        self.assertAlmostEqual(half, full / 2)

    def test_forward_calibration_uses_only_earlier_errors(self):
        predicted = np.zeros(12)
        actual = np.arange(12, dtype=float) / 100
        sigma = np.ones(12)
        bounds, info = calibration(predicted, actual, sigma)
        expected = [np.quantile(actual[:i], [0.1, 0.5, 0.9]) for i in range(8, 12)]
        self.assertAlmostEqual(
            info["mae_return"],
            np.mean([abs(actual[i] - expected[i - 8][1]) for i in range(8, 12)]),
        )
        self.assertEqual(info["forward_checks"], 4)
        np.testing.assert_allclose(bounds, np.quantile(actual, [0.1, 0.5, 0.9]))
        with self.assertRaises(ValueError):
            calibration(predicted[:11], actual[:11], sigma[:11])


@unittest.skipUnless(
    ARTIFACTS.exists() and importlib.util.find_spec("torch"),
    "Нужны локальные ML-артефакты",
)
class ArtifactTests(unittest.TestCase):
    def test_serving_matches_original_saved_predictions(self):
        import io
        import json

        import torch

        from portfolio_app.data import load_snapshot
        from research.features import prepare

        arrays = {}
        for seed in [42, 7, 123]:
            checkpoint = torch.load(
                ARTIFACTS / f"TFT_2048_{seed}.pt",
                map_location="cpu",
                weights_only=False,
            )
            for name, value in checkpoint["state_dict"].items():
                arrays[f"s{seed}_state_{name}"] = value.numpy()
            for name in ["mean", "std", "y_mean", "y_std"]:
                arrays[f"s{seed}_{name}"] = np.asarray(checkpoint[name])
        buffer = io.BytesIO()
        np.savez_compressed(buffer, **arrays)
        protocol = json.loads((ARTIFACTS / "protocol.json").read_text(encoding="utf-8"))
        panel = prepare(
            load_snapshot(ROOT / "data_snapshots/66f77260-c355-4434-8dd1-c82276c80b91"),
            tuple(protocol["tickers"]),
        )
        positions = np.flatnonzero(panel["valid"].all(axis=1))[-10:]
        sequences = panel["sequences"][positions].reshape(-1, 20, 8)
        bundle = {
            "weights": buffer.getvalue(),
            "metadata": {"features": list(range(8)), "seeds": [42, 7, 123]},
        }
        mean, seeds = ensemble_predict(bundle, sequences)
        with np.load(ARTIFACTS / "TFT_b2048_predictions.npz") as saved:
            expected = saved["prediction"][:, positions, :].reshape(3, -1)
        np.testing.assert_allclose(seeds, expected, atol=1e-7)
        np.testing.assert_allclose(mean, expected.mean(axis=0), atol=1e-7)
        changed = sequences.copy()
        changed[:, :, 2] += 0.1
        self.assertGreater(
            np.max(np.abs(ensemble_predict(bundle, changed)[0] - mean)), 1e-5
        )


class ForecastApiTests(unittest.TestCase):
    def setUp(self):
        app = create_app()
        app.config["ROLE_PASSWORDS"] = {"analyst": "test"}
        app.config["TESTING"] = True
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session.update(csrf="test", role="analyst")
        self.headers = {"X-CSRF-Token": "test"}
        self.run_id = "11111111-1111-4111-8111-111111111111"

    def test_forecast_is_protected_by_csrf(self):
        response = self.client.post(f"/api/runs/{self.run_id}/forecast", json={})
        self.assertEqual(response.status_code, 403)

    @patch("web_app.app.data.catalog", return_value={"end": "2026-11-09"})
    @patch("web_app.app.data.snapshots", return_value=[{"snapshot_id": "latest"}])
    @patch("web_app.app.service.get_run")
    @patch("portfolio_app.forecast.enqueue")
    def test_stale_history_cannot_be_presented_as_current_forecast(
        self, enqueue, run, snapshots, catalog
    ):
        run.return_value = {
            "experiment": "application_portfolio",
            "config": {"parameters": {"portfolio": {"end": "2026-09-21"}}},
        }
        response = self.client.post(
            f"/api/runs/{self.run_id}/forecast", json={}, headers=self.headers
        )
        self.assertEqual(response.status_code, 422)
        enqueue.assert_not_called()
