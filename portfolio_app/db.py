"""Подключение к PostgreSQL из единственного рабочего файла настроек."""

from contextvars import ContextVar

import psycopg2
from psycopg2.extras import execute_batch

from .settings import load_settings

WEB_ROLES = {"analyst": "birza_analyst", "admin": "birza_admin"}
web_account = ContextVar("web_account", default=None)


def get_connection():
    config = load_settings()["database"].copy()
    account = web_account.get()
    if account is not None:
        role, password = account
        config.update(user=WEB_ROLES[role], password=password)
    return psycopg2.connect(**config)


def write_rows(query, rows):
    """Записывает строки пакетами в одной транзакции; закрывает соединение при любом исходе."""
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            execute_batch(cursor, query, rows, page_size=1000)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
