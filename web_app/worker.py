"""Цикл фонового процесса. Отдельный модуль нужен для запуска в Windows."""

import logging
import signal

logger = logging.getLogger(__name__)


def run_worker(stop):
    from portfolio_app.forecast import work_once as forecast_once
    from portfolio_app.updates import work_once as update_once
    from portfolio_app.worker import work_once

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    while not stop.is_set():
        try:
            if (
                work_once() is None
                and forecast_once() is None
                and update_once() is None
            ):
                stop.wait(1)
        except Exception:
            logger.exception("Не удалось получить задание")
            stop.wait(3)
