"""Проверяет токен через read-only запрос и сохраняет его в settings.json."""

import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from portfolio_app.settings import save_tbank_token


def main():
    from getpass import getpass

    token = getpass("Токен Т-Банка (ввод скрыт): ").strip()
    bundle = ROOT / "research_runs/tbank-ca-bundle.pem"
    try:
        response = requests.post(
            "https://invest-public-api.tbank.ru/rest/tinkoff.public.invest.api.contract.v1.InstrumentsService/GetInstrumentBy",
            headers={"Authorization": "Bearer " + token},
            json={
                "idType": "INSTRUMENT_ID_TYPE_TICKER",
                "classCode": "TQBR",
                "id": "SBER",
            },
            timeout=30,
            verify=str(bundle) if bundle.is_file() else True,
        )
    except requests.RequestException:
        raise RuntimeError("Не удалось соединиться с API Т-Банка") from None
    if response.status_code != 200:
        raise RuntimeError(f"Проверка доступа Т-Банка: HTTP {response.status_code}")
    save_tbank_token(token)
    print("Read-only запрос выполнен. Токен сохранён в settings.json.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 — не выводим traceback с локальными секретами
        print(str(error), flush=True)
        raise SystemExit(1)
