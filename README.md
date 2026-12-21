# Birza

Birza — личный калькулятор инвестиционного портфеля для акций Московской биржи. В браузере можно выбрать бумаги и параметры стратегии, посмотреть историческую стоимость портфеля, оценить риск и выгрузить результаты в CSV. Модельный прогноз доступен при наличии обученной модели и актуальных данных.

## Настройка на Windows

Понадобятся Python 3.13 и PostgreSQL 17. Команды выполняются из корня проекта.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-web.txt
Copy-Item settings.example.json settings.json
```

Для новой базы создайте `portfolio` и загрузите SQL-схему. Команда `psql` находится в папке `bin` установки PostgreSQL.

```powershell
psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE portfolio;"
psql -U postgres -d portfolio -v ON_ERROR_STOP=1 -f docs/database_schema.sql
```

В `settings.json` заполните `database.host`, `port`, `database` (имя базы), `user` и `password` в разделе `database`. Для обновления дивидендов укажите `tbank_token`. Пароли и токен хранятся в локальном `settings.json`.

## Запуск

```powershell
.venv\Scripts\python.exe -m tools.setup_roles
.venv\Scripts\python.exe -m web_app
```

Команда `tools.setup_roles` выполняется при первой настройке от владельца базы с правом `CREATEROLE`. Она создаёт учётные записи и записывает их пароли в раздел `web_access` файла `settings.json`. Откройте [http://127.0.0.1:8050](http://127.0.0.1:8050) и выберите роль. Аналитик работает с портфелями и расчётами. Администратор также управляет обновлениями данных.

## Данные и прогноз

SQL-схема создаёт таблицы. Для исторических расчётов нужен проверенный снимок рынка в `data_snapshots/<ID>`. Зарегистрируйте его после настройки ролей.

```powershell
.venv\Scripts\python.exe -m portfolio_app register-snapshot ID
```

Для прогноза установите `requirements-ml.txt` и зарегистрируйте каталог с обученными моделями.

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-ml.txt
.venv\Scripts\python.exe -m portfolio_app.forecast "путь\к\моделям"
```
