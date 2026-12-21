-- Рабочие SQL-компоненты локального приложения.
-- Таблицы создаются service.initialize перед выполнением этого файла.

CREATE OR REPLACE FUNCTION app.check_portfolio_name()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.name IS NULL OR btrim(NEW.name) = '' OR length(NEW.name) > 200 THEN
        RAISE EXCEPTION 'Название портфеля должно содержать от 1 до 200 символов'
            USING ERRCODE = '23514';
    END IF;
    NEW.name := btrim(NEW.name);
    RETURN NEW;
END;
$$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid = 'app.portfolios'::regclass
          AND tgname = 'portfolios_check_name'
    ) THEN
        CREATE TRIGGER portfolios_check_name
        BEFORE INSERT OR UPDATE OF name ON app.portfolios
        FOR EACH ROW EXECUTE FUNCTION app.check_portfolio_name();
    END IF;
END $$;

-- Портфель и первая версия сохраняются в общей транзакции вызывающего кода.
CREATE OR REPLACE PROCEDURE app.create_portfolio(
    p_portfolio_id uuid, p_version_id uuid, p_name text, p_config jsonb
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO app.portfolios(portfolio_id, name)
    VALUES (p_portfolio_id, p_name);

    INSERT INTO app.portfolio_versions(version_id, portfolio_id, config)
    VALUES (p_version_id, p_portfolio_id, p_config);
END;
$$;

CREATE OR REPLACE VIEW app.portfolio_list AS
SELECT p.portfolio_id, p.name, p.created_at,
       (SELECT v.config FROM app.portfolio_versions v
        WHERE v.portfolio_id = p.portfolio_id
        ORDER BY v.created_at DESC LIMIT 1) AS config
FROM app.portfolios p;

-- Одна страница сохранённых результатов для графика, метрик и CSV.
CREATE OR REPLACE FUNCTION app.read_run_results(
    p_run_id uuid, p_dataset text, p_offset bigint, p_limit integer
)
RETURNS TABLE(payload jsonb) LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF p_offset IS NULL OR p_offset < 0 OR p_limit IS NULL
       OR p_limit < 1 OR p_limit > 1000 THEN
        RAISE EXCEPTION 'Некорректные параметры постраничного чтения'
            USING ERRCODE = '23514';
    END IF;
    RETURN QUERY
        SELECT r.payload FROM mart.experiment_results r
        WHERE r.run_id = p_run_id AND r.dataset = p_dataset
        ORDER BY r.row_number LIMIT p_limit OFFSET p_offset;
END;
$$;

-- Пользователь может поставить задание и отменить ожидающее задание.
-- Статус выполнения и результаты записывает только рабочий процесс.
CREATE OR REPLACE FUNCTION app.enqueue_calculation(
    p_job_id uuid, p_version_id uuid, p_snapshot_id uuid, p_manifest_sha256 text
) RETURNS uuid LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    existing_id uuid;
BEGIN
    PERFORM 1 FROM app.portfolio_versions WHERE version_id = p_version_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Версия портфеля не найдена' USING ERRCODE = '23514';
    END IF;
    SELECT job_id INTO existing_id
    FROM app.jobs
    WHERE version_id = p_version_id AND snapshot_id = p_snapshot_id
        AND status IN ('queued', 'running')
    ORDER BY created_at LIMIT 1;
    IF existing_id IS NOT NULL THEN
        RETURN existing_id;
    END IF;
    INSERT INTO app.jobs(job_id, version_id, snapshot_id, manifest_sha256)
    VALUES (p_job_id, p_version_id, p_snapshot_id, p_manifest_sha256);
    RETURN p_job_id;
END;
$$;

CREATE OR REPLACE FUNCTION app.cancel_calculation(p_job_id uuid)
RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE app.jobs SET status = 'cancelled', finished_at = now()
    WHERE job_id = p_job_id AND status = 'queued';
    RETURN FOUND;
END;
$$;

-- Удаление выполняется одной транзакцией. Снимки рыночных данных не затрагиваются.
CREATE OR REPLACE FUNCTION app.delete_portfolio(p_portfolio_id uuid)
RETURNS integer LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    versions uuid[];
    runs uuid[];
    unused_runs uuid[];
BEGIN
    PERFORM 1 FROM app.portfolios WHERE portfolio_id = p_portfolio_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Портфель не найден' USING ERRCODE = '23514';
    END IF;
    versions := ARRAY(
        SELECT version_id FROM app.portfolio_versions
        WHERE portfolio_id = p_portfolio_id FOR UPDATE
    );
    PERFORM 1 FROM app.jobs WHERE version_id = ANY(versions) FOR UPDATE;
    IF EXISTS (
        SELECT 1 FROM app.jobs WHERE version_id = ANY(versions)
            AND status IN ('queued', 'running')
    ) THEN
        RAISE EXCEPTION 'Сначала отмените ожидающие задания или дождитесь завершения расчёта'
            USING ERRCODE = '23514';
    END IF;
    runs := ARRAY(SELECT run_id FROM app.jobs WHERE version_id = ANY(versions));

    DELETE FROM app.job_logs WHERE job_id IN (
        SELECT job_id FROM app.jobs WHERE version_id = ANY(versions)
    );
    DELETE FROM app.jobs WHERE version_id = ANY(versions);
    DELETE FROM app.portfolio_versions WHERE portfolio_id = p_portfolio_id;
    DELETE FROM app.portfolios WHERE portfolio_id = p_portfolio_id;

    unused_runs := ARRAY(
        SELECT r.run_id FROM mart.experiment_runs r
        WHERE r.run_id = ANY(runs) AND r.experiment = 'application_portfolio'
            AND NOT EXISTS (SELECT 1 FROM app.jobs j WHERE j.run_id = r.run_id)
        FOR UPDATE
    );
    DELETE FROM app.model_forecasts WHERE source_run_id = ANY(unused_runs);
    IF to_regclass('app.portfolio_scenarios') IS NOT NULL THEN
        DELETE FROM app.portfolio_scenarios WHERE source_run_id = ANY(unused_runs);
    END IF;
    DELETE FROM mart.experiment_results WHERE run_id = ANY(unused_runs);
    DELETE FROM mart.experiment_runs WHERE run_id = ANY(unused_runs);
    RETURN cardinality(unused_runs);
END;
$$;

CREATE OR REPLACE FUNCTION app.retry_forecast(p_run_id uuid, p_signature text)
RETURNS void LANGUAGE sql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE app.model_forecasts SET status = 'queued', progress = 0,
        message = 'Повторный запуск', result = NULL, started_at = NULL, finished_at = NULL
    WHERE source_run_id = p_run_id AND signature = p_signature AND status = 'failed';
$$;

-- Аналитик читает журнал обновлений. Изменять очередь может администратор.
CREATE OR REPLACE FUNCTION app.enqueue_data_update(p_update_id uuid, p_target_date date)
RETURNS uuid LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    existing_id uuid;
    base_id uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(28311907);
    SELECT update_id INTO existing_id FROM app.data_updates
    WHERE status IN ('queued', 'running') LIMIT 1;
    IF existing_id IS NOT NULL THEN
        RETURN existing_id;
    END IF;

    SELECT s.snapshot_id INTO base_id FROM app.input_snapshots s
    WHERE s.metadata->>'refresh_status' IS DISTINCT FROM 'needs_review'
        AND s.metadata->'dividend_coverage' IS DISTINCT FROM '{}'::jsonb
        AND jsonb_typeof(s.metadata->'dividend_coverage') = 'object'
        AND NOT EXISTS (
            SELECT 1 FROM jsonb_each(
                CASE WHEN jsonb_typeof(s.metadata->'dividend_coverage') = 'object'
                     THEN s.metadata->'dividend_coverage' ELSE '{}'::jsonb END
            ) AS coverage
            WHERE coverage.value->'verified' IS DISTINCT FROM 'true'::jsonb
        )
    ORDER BY s.created_at DESC LIMIT 1;
    IF base_id IS NULL THEN
        RAISE EXCEPTION 'Сначала нужен проверенный исходный снимок данных'
            USING ERRCODE = '23514';
    END IF;
    INSERT INTO app.data_updates(update_id, base_snapshot_id, target_date)
    VALUES (p_update_id, base_id, p_target_date);
    RETURN p_update_id;
END;
$$;

CREATE OR REPLACE FUNCTION app.cancel_data_update(p_update_id uuid)
RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE app.data_updates SET status = 'cancelled', finished_at = now(), message = 'Отменено'
    WHERE update_id = p_update_id AND status = 'queued';
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION app.release_data_update(p_update_id uuid)
RETURNS boolean LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE app.data_updates SET status = 'failed', finished_at = now(),
        message = 'Прервано оператором после потери связи с worker'
    WHERE update_id = p_update_id AND status = 'running'
        AND heartbeat < now() - interval '10 minutes';
    RETURN FOUND;
END;
$$;

REVOKE EXECUTE ON PROCEDURE app.create_portfolio(uuid, uuid, text, jsonb) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION app.read_run_results(uuid, text, bigint, integer),
    app.enqueue_calculation(uuid, uuid, uuid, text), app.cancel_calculation(uuid),
    app.delete_portfolio(uuid), app.retry_forecast(uuid, text),
    app.enqueue_data_update(uuid, date), app.cancel_data_update(uuid),
    app.release_data_update(uuid) FROM PUBLIC;
