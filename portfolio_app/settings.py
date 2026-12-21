"""Все изменяемые настройки проекта читаются только из settings.json в корне."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_PATH = ROOT / "settings.json"


def load_settings():
    if not SETTINGS_PATH.is_file():
        raise RuntimeError(
            "Скопируйте settings.example.json в settings.json и заполните настройки"
        )
    settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    for key in [
        "database",
        "tbank_token",
        "companies",
        "ticker_aliases",
        "server",
        "data",
        "presets",
        "portfolio",
    ]:
        if key not in settings:
            raise ValueError(f"В settings.json отсутствует раздел {key}")
    for key in ["host", "port", "database", "user", "password"]:
        if key not in settings["database"]:
            raise ValueError(f"В settings.json.database отсутствует {key}")
    if not isinstance(settings["tbank_token"], str):
        raise ValueError("tbank_token должен быть строкой")
    companies = settings["companies"]
    if not isinstance(companies, dict) or not companies:
        raise ValueError("companies должен содержать тикеры и названия компаний")
    for ticker, name in companies.items():
        if (
            not isinstance(ticker, str)
            or not ticker.isalnum()
            or ticker != ticker.upper()
        ):
            raise ValueError("Тикер должен содержать заглавные буквы и цифры")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Название компании не может быть пустым")
    return settings


SETTINGS = load_settings()
COMPANIES = SETTINGS["companies"]
TICKERS = list(COMPANIES)
DATA = SETTINGS["data"]
PRESETS = SETTINGS["presets"]
PORTFOLIO_DEFAULTS = SETTINGS["portfolio"]


def tbank_token():
    return load_settings()["tbank_token"].strip() or None


def save_tbank_token(token):
    token = token.strip()
    if not token or len(token) > 2000:
        raise ValueError("Некорректный токен")
    settings = load_settings()
    settings["tbank_token"] = token
    SETTINGS_PATH.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
