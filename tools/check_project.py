"""Проверка готовности проекта без загрузки рынка, обучения и записи в БД."""

import hashlib
import importlib.util
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check_project():
    results = []

    def check(name, ready, message):
        results.append(bool(ready))
        print(("OK" if ready else "ОШИБКА") + " · " + name + ": " + message)

    for package in [
        "pandas",
        "numpy",
        "scipy",
        "psycopg2",
        "flask",
        "torch",
        "lightgbm",
    ]:
        installed = importlib.util.find_spec(package) is not None
        check(
            package,
            installed,
            "установлен"
            if installed
            else "установите зависимости из requirements*.txt",
        )
    if not all(results):
        return False

    try:
        from portfolio_app.settings import load_settings

        settings = load_settings()
    except Exception:
        check(
            "Настройки",
            False,
            "проверьте settings.json по шаблону settings.example.json",
        )
        return False
    check("Настройки", True, f"единый файл, компаний: {len(settings['companies'])}")
    check(
        "Дивиденды",
        bool(settings["tbank_token"].strip()),
        "проверено наличие токена; доступ к API этой командой не проверяется",
    )

    try:
        from portfolio_app import service

        def database(cur):
            cur.execute("SELECT 1")

        service.transaction(database)
    except Exception:
        check(
            "PostgreSQL",
            False,
            "нет подключения; проверьте раздел database в settings.json",
        )
        return False
    check("PostgreSQL", True, "подключение установлено")

    try:
        from web_app.data import catalog, snapshots

        choices = snapshots()
        if not choices:
            raise ValueError("Нет проверенных снимков")
        source = catalog(choices[0]["snapshot_id"])
        check(
            "Входной снимок",
            bool(source["instruments"]),
            f"компаний: {len(source['instruments'])}, последняя дата: {source['end']}",
        )
        age = (date.today() - date.fromisoformat(source["end"])).days
        check(
            "Актуальность входов",
            0 <= age <= 7,
            "обновите данные, если последняя дата старше недели",
        )
    except Exception:
        check(
            "Входной снимок",
            False,
            "проверьте прикладные таблицы и регистрацию подтверждённого снимка",
        )

    try:
        import numpy as np
        from lightgbm import Booster

        from portfolio_app.forecast import load_model, model_info
        from portfolio_app.inference import ensemble_predict

        bundle = load_model(model_info()["model_version"])
        feature_file = ROOT / "research/features.py"
        if (
            hashlib.sha256(feature_file.read_bytes()).hexdigest()
            != bundle["metadata"]["feature_sha256"]
        ):
            raise ValueError("Изменён контракт признаков")
        count = len(bundle["metadata"]["features"])
        length = bundle["metadata"]["sequence_length"]
        predicted, _ = ensemble_predict(
            bundle, np.zeros((1, length, count), dtype=np.float32)
        )
        risk = Booster(model_str=bundle["risk_model"]).predict(
            np.zeros((1, count)), num_threads=1
        )
        check(
            "TFT и LightGBM",
            np.isfinite(predicted).all() and np.isfinite(risk).all(),
            "сохранённые веса загружаются и выполняют пробный расчёт",
        )
    except Exception:
        check(
            "TFT и LightGBM",
            False,
            "проверьте зарегистрированные артефакты, ML-зависимости и контракт признаков",
        )
    return all(results)


if __name__ == "__main__":
    ready = check_project()
    print(
        "Проект готов"
        if ready
        else "Проект требует настройки: исправьте отмеченные пункты"
    )
    raise SystemExit(0 if ready else 1)
