"""Запуск локального интерфейса и отдельного процесса расчётов одной командой."""

import multiprocessing

from portfolio_app import service
from portfolio_app.cli import RussianArgumentParser
from portfolio_app.db import WEB_ROLES
from portfolio_app.settings import SETTINGS

from .app import create_app
from .worker import run_worker


def main():
    parser = RussianArgumentParser(description="Локальный веб-интерфейс портфелей")
    parser.add_argument(
        "--port",
        type=int,
        default=SETTINGS["server"]["port"],
        help="Порт локального сервера",
    )
    parser.add_argument(
        "--no-worker",
        action="store_true",
        help="Не запускать отдельный процесс расчётов",
    )
    args = parser.parse_args()
    if not all(SETTINGS.get("web_access", {}).get(role) for role in WEB_ROLES):
        parser.error("Сначала настройте роли: python -m tools.setup_roles")
    service.initialize()
    stop = multiprocessing.Event()
    worker = None
    if not args.no_worker:
        worker = multiprocessing.Process(target=run_worker, args=(stop,))
        worker.start()
    try:
        create_app().run(
            host=SETTINGS["server"]["host"],
            port=args.port,
            debug=False,
            use_reloader=False,
        )
    finally:
        stop.set()
        if worker is not None:
            # Текущий расчёт заканчивается перед остановкой процесса.
            worker.join()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
