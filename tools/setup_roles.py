"""Настройка двух прикладных учётных записей для локальной Birza."""

import json
import secrets
from pathlib import Path

from psycopg2 import sql

from portfolio_app import service
from portfolio_app.db import WEB_ROLES
from portfolio_app.settings import SETTINGS_PATH, load_settings


def install_grants(passwords):
    script = Path(service.__file__).with_name("roles.sql").read_text(encoding="utf-8")

    def apply(cursor):
        cursor.execute(script)
        cursor.execute(
            """SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)
               AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)""",
            (list(WEB_ROLES.values()),),
        )
        if cursor.fetchone():
            raise ValueError("Для веб-доступа нужна роль без полномочий владельца")

        cursor.execute(
            """SELECT parent.rolname, member.rolname AS member
               FROM pg_auth_members membership
               JOIN pg_roles parent ON parent.oid = membership.roleid
               JOIN pg_roles member ON member.oid = membership.member
               WHERE member.rolname = ANY(%s)""",
            (list(WEB_ROLES.values()),),
        )
        memberships = {(row["rolname"], row["member"]) for row in cursor.fetchall()}
        if memberships != {(WEB_ROLES["analyst"], WEB_ROLES["admin"])}:
            raise ValueError("У прикладной роли обнаружены дополнительные членства")

        for role, name in WEB_ROLES.items():
            cursor.execute(
                sql.SQL("ALTER ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(name)),
                (passwords[role],),
            )

    service.transaction(apply)


def main():
    settings = load_settings()
    passwords = settings.setdefault("web_access", {})
    for role in WEB_ROLES:
        if not passwords.get(role):
            passwords[role] = secrets.token_urlsafe(24)
    if passwords["analyst"] == passwords["admin"]:
        raise ValueError("Для аналитика и администратора нужны разные пароли")

    service.initialize()
    install_grants(passwords)
    temporary = SETTINGS_PATH.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(SETTINGS_PATH)
    print("Учётные записи настроены. Пароли в settings.json, раздел web_access.")


if __name__ == "__main__":
    main()
