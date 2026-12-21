-- Выполняется после создания таблиц владельцем БД. Пароли в файле отсутствуют.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'birza_analyst') THEN
        CREATE ROLE birza_analyst LOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'birza_admin') THEN
        CREATE ROLE birza_admin LOGIN;
    END IF;
END;
$$;
GRANT birza_analyst TO birza_admin;

REVOKE ALL ON SCHEMA app FROM PUBLIC;
GRANT USAGE ON SCHEMA app, mart TO birza_analyst;
GRANT SELECT ON app.portfolio_list, app.portfolios, app.portfolio_versions,
    app.jobs, app.job_logs, app.input_snapshots, app.input_rows, app.model_forecasts,
    app.data_updates, app.data_update_logs, mart.experiment_runs TO birza_analyst;
GRANT SELECT (model_version, metadata, active) ON app.forecast_models TO birza_analyst;
GRANT INSERT (version_id, portfolio_id, config) ON app.portfolio_versions TO birza_analyst;
GRANT INSERT (forecast_id, source_run_id, snapshot_id, model_version, signature)
    ON app.model_forecasts TO birza_analyst;

REVOKE INSERT, UPDATE, DELETE ON app.portfolios, app.jobs, app.data_updates FROM birza_analyst;
GRANT EXECUTE ON PROCEDURE app.create_portfolio(uuid, uuid, text, jsonb) TO birza_analyst;
GRANT EXECUTE ON FUNCTION app.read_run_results(uuid, text, bigint, integer),
    app.enqueue_calculation(uuid, uuid, uuid, text), app.cancel_calculation(uuid),
    app.delete_portfolio(uuid), app.retry_forecast(uuid, text) TO birza_analyst;

REVOKE EXECUTE ON FUNCTION app.enqueue_data_update(uuid, date), app.cancel_data_update(uuid),
    app.release_data_update(uuid) FROM birza_analyst;
GRANT EXECUTE ON FUNCTION app.enqueue_data_update(uuid, date), app.cancel_data_update(uuid),
    app.release_data_update(uuid) TO birza_admin;
