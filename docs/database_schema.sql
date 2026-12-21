--
-- Выгрузка схемы PostgreSQL
--

-- Версия исходной базы 17.5
-- Версия программы pg_dump 17.5

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Имя: app; Тип: СХЕМА; Схема: -; Владелец: -
--

CREATE SCHEMA app;


--
-- Имя: core; Тип: СХЕМА; Схема: -; Владелец: -
--

CREATE SCHEMA core;


--
-- Имя: mart; Тип: СХЕМА; Схема: -; Владелец: -
--

CREATE SCHEMA mart;


--
-- Имя: raw; Тип: СХЕМА; Схема: -; Владелец: -
--

CREATE SCHEMA raw;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Имя: input_rows; Тип: ТАБЛИЦА; Схема: app; Владелец: -
--

CREATE TABLE app.input_rows (
    snapshot_id uuid NOT NULL,
    dataset text NOT NULL,
    row_number bigint NOT NULL,
    payload jsonb NOT NULL
);


--
-- Имя: input_snapshots; Тип: ТАБЛИЦА; Схема: app; Владелец: -
--

CREATE TABLE app.input_snapshots (
    snapshot_id uuid NOT NULL,
    manifest_sha256 text NOT NULL,
    metadata jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Имя: job_logs; Тип: ТАБЛИЦА; Схема: app; Владелец: -
--

CREATE TABLE app.job_logs (
    log_id bigint NOT NULL,
    job_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    level text NOT NULL,
    message text NOT NULL
);


--
-- Имя: job_logs_log_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: app; Владелец: -
--

CREATE SEQUENCE app.job_logs_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: job_logs_log_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: app; Владелец: -
--

ALTER SEQUENCE app.job_logs_log_id_seq OWNED BY app.job_logs.log_id;


--
-- Имя: jobs; Тип: ТАБЛИЦА; Схема: app; Владелец: -
--

CREATE TABLE app.jobs (
    job_id uuid NOT NULL,
    version_id uuid NOT NULL,
    snapshot_id uuid NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    progress double precision DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    heartbeat timestamp with time zone,
    worker_id uuid,
    run_id uuid,
    error text,
    manifest_sha256 text,
    CONSTRAINT jobs_progress_check CHECK (((progress >= (0)::double precision) AND (progress <= (1)::double precision))),
    CONSTRAINT jobs_status_check CHECK ((status = ANY (ARRAY['queued'::text, 'running'::text, 'succeeded'::text, 'failed'::text, 'cancelled'::text])))
);


--
-- Имя: portfolio_versions; Тип: ТАБЛИЦА; Схема: app; Владелец: -
--

CREATE TABLE app.portfolio_versions (
    version_id uuid NOT NULL,
    portfolio_id uuid NOT NULL,
    config jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Имя: portfolios; Тип: ТАБЛИЦА; Схема: app; Владелец: -
--

CREATE TABLE app.portfolios (
    portfolio_id uuid NOT NULL,
    name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Имя: currency_rates; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.currency_rates (
    currency character varying(10) NOT NULL,
    date date NOT NULL,
    currency_id character varying(20),
    value numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: fundamentals; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.fundamentals (
    instrument_id integer NOT NULL,
    ticker character varying(20) NOT NULL,
    report_year integer NOT NULL,
    period_end date NOT NULL,
    net_income double precision,
    assets double precision,
    equity double precision,
    pb double precision,
    market_cap double precision,
    book_to_market double precision,
    profitability double precision,
    investment double precision,
    source_url text,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: instruments; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.instruments (
    instrument_id integer NOT NULL,
    ticker character varying(20) NOT NULL,
    instrument_name character varying(100),
    market character varying(50),
    currency character varying(10)
);


--
-- Имя: instruments_instrument_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: core; Владелец: -
--

CREATE SEQUENCE core.instruments_instrument_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: instruments_instrument_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: core; Владелец: -
--

ALTER SEQUENCE core.instruments_instrument_id_seq OWNED BY core.instruments.instrument_id;


--
-- Имя: key_rates; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.key_rates (
    date date NOT NULL,
    key_rate numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: market_indices; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.market_indices (
    index_code character varying(20) NOT NULL,
    trading_date date NOT NULL,
    close numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: market_prices; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.market_prices (
    instrument_id integer NOT NULL,
    trading_date date NOT NULL,
    open numeric,
    close numeric,
    high numeric,
    low numeric,
    value numeric,
    volume bigint,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: metal_prices; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.metal_prices (
    metal character varying(20) NOT NULL,
    date date NOT NULL,
    metal_id integer,
    price numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: risk_free_curve; Тип: ТАБЛИЦА; Схема: core; Владелец: -
--

CREATE TABLE core.risk_free_curve (
    date date NOT NULL,
    maturity_years numeric(5,2) NOT NULL,
    yield_percent numeric(10,6) NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: asset_correlation; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.asset_correlation (
    ticker_a character varying(20) NOT NULL,
    ticker_b character varying(20) NOT NULL,
    correlation double precision,
    calculated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: asset_returns; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.asset_returns (
    ticker character varying(20) NOT NULL,
    trading_date date NOT NULL,
    close_price double precision NOT NULL,
    market_close double precision NOT NULL,
    asset_return double precision,
    market_return double precision,
    risk_free_annual_pct double precision,
    risk_free_daily double precision,
    excess_return double precision,
    market_excess_return double precision,
    calculated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: asset_risk_metrics; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.asset_risk_metrics (
    ticker character varying(20) NOT NULL,
    observations integer NOT NULL,
    first_date date NOT NULL,
    last_date date NOT NULL,
    cumulative_return double precision,
    annualized_return double precision,
    annualized_volatility double precision,
    sharpe_ratio double precision,
    beta double precision,
    capm_alpha_annual double precision,
    var_95 double precision,
    cvar_95 double precision,
    max_drawdown double precision,
    best_day double precision,
    worst_day double precision,
    calculated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: backtest_daily; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.backtest_daily (
    portfolio_name character varying(60) NOT NULL,
    trading_date date NOT NULL,
    rebalance_date date NOT NULL,
    next_rebalance_date date NOT NULL,
    stock_return double precision NOT NULL,
    rf double precision,
    rf_weight double precision NOT NULL,
    portfolio_gross_return double precision NOT NULL,
    transaction_cost double precision NOT NULL,
    portfolio_net_return double precision NOT NULL,
    imoex_return double precision,
    portfolio_cumulative double precision NOT NULL,
    imoex_cumulative double precision NOT NULL,
    turnover double precision NOT NULL,
    transaction_cost_rate double precision NOT NULL
);


--
-- Имя: backtest_metrics; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.backtest_metrics (
    portfolio_name character varying(60) NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    observations integer NOT NULL,
    rebalances integer NOT NULL,
    total_return double precision NOT NULL,
    annual_return double precision,
    benchmark_total_return double precision,
    benchmark_annual_return double precision,
    volatility double precision,
    sharpe_ratio double precision,
    max_drawdown double precision,
    var_95_annual_approx double precision,
    cvar_95_annual_approx double precision,
    beta_imoex double precision,
    tracking_error_annual double precision,
    total_turnover double precision,
    average_turnover double precision,
    max_turnover double precision,
    total_transaction_cost double precision,
    risk_free_rate double precision,
    avg_rf_weight double precision,
    max_rf_weight double precision,
    min_rf_weight double precision,
    rebalances_with_rf integer,
    rebalances_rf_50 integer,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: backtest_weights; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.backtest_weights (
    portfolio_name character varying(60) NOT NULL,
    rebalance_date date NOT NULL,
    ticker character varying(20) NOT NULL,
    weight double precision NOT NULL,
    risk_free_weight double precision NOT NULL,
    max_rf_weight double precision NOT NULL,
    min_rf_weight double precision NOT NULL,
    stock_weight_sum double precision NOT NULL,
    market_weight double precision NOT NULL,
    ff5_view_return double precision NOT NULL,
    equilibrium_return double precision NOT NULL,
    posterior_return double precision NOT NULL,
    lstm_pred_excess_21d double precision NOT NULL,
    lstm_alpha_annual double precision NOT NULL,
    lstm_expected_return_annual double precision NOT NULL,
    tft_pred_excess_21d double precision NOT NULL,
    tft_alpha_annual double precision NOT NULL,
    tft_expected_return_annual double precision NOT NULL,
    ensemble_alpha_annual double precision NOT NULL,
    ensemble_expected_return_annual double precision NOT NULL,
    ensemble_market_signal_annual double precision NOT NULL,
    combined_expected_return double precision NOT NULL,
    expected_return_contribution double precision NOT NULL,
    portfolio_expected_return double precision NOT NULL,
    alpha_annual double precision,
    alpha_pvalue double precision,
    beta_mkt double precision,
    beta_smb double precision,
    beta_hml double precision,
    beta_rmw double precision,
    beta_cma double precision,
    r_squared double precision,
    n_obs integer,
    rf_annual double precision NOT NULL,
    lstm_train_samples integer NOT NULL,
    tft_train_samples integer NOT NULL,
    lstm_val_mae_21d double precision NOT NULL,
    lstm_val_rmse_21d double precision NOT NULL,
    lstm_val_directional_accuracy double precision NOT NULL,
    tft_val_mae_21d double precision NOT NULL,
    tft_val_rmse_21d double precision NOT NULL,
    tft_val_directional_accuracy double precision NOT NULL,
    val_baseline_mae_21d double precision NOT NULL,
    val_baseline_rmse_21d double precision NOT NULL,
    val_baseline_directional_accuracy double precision NOT NULL,
    val_zero_mae_21d double precision NOT NULL,
    val_zero_rmse_21d double precision NOT NULL,
    val_train_positive_rate double precision NOT NULL,
    val_samples integer NOT NULL,
    dl_feature_count integer NOT NULL,
    dl_feature_date date NOT NULL,
    forecast_horizon_days integer NOT NULL,
    factor_premium_mkt double precision NOT NULL,
    factor_premium_smb double precision NOT NULL,
    factor_premium_hml double precision NOT NULL,
    factor_premium_rmw double precision NOT NULL,
    factor_premium_cma double precision NOT NULL,
    factor_observations integer NOT NULL,
    covariance_observations integer NOT NULL,
    vol_forecast_annual double precision NOT NULL,
    vol_model_raw_annual double precision NOT NULL,
    vol_historical_annual double precision NOT NULL,
    vol_ratio_vs_historical double precision NOT NULL,
    vol_model character varying(60) NOT NULL,
    vol_train_samples integer NOT NULL,
    vol_val_mae_annual double precision,
    vol_val_rmse_annual double precision,
    vol_val_baseline_mae_annual double precision,
    vol_val_baseline_rmse_annual double precision
);


--
-- Имя: black_litterman; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.black_litterman (
    ticker character varying(20) NOT NULL,
    calc_date date NOT NULL,
    covariance_window integer NOT NULL,
    covariance_observations integer NOT NULL,
    risk_aversion double precision NOT NULL,
    tau double precision NOT NULL,
    rf_annual double precision NOT NULL,
    market_weight double precision NOT NULL,
    market_cap double precision NOT NULL,
    market_cap_report_year integer,
    market_cap_period_end date,
    weight_source character varying(30) NOT NULL,
    equilibrium_excess_return double precision NOT NULL,
    equilibrium_return double precision NOT NULL,
    ff5_view_excess_return double precision NOT NULL,
    ff5_view_return double precision NOT NULL,
    posterior_excess_return double precision NOT NULL,
    posterior_return double precision NOT NULL,
    view_weight double precision NOT NULL,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: code_versions; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.code_versions (
    code_version text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    files jsonb NOT NULL,
    encoding text DEFAULT 'utf8'::text NOT NULL
);


--
-- Имя: expected_returns; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.expected_returns (
    ticker character varying(20) NOT NULL,
    calc_date date NOT NULL,
    factor_start_date date NOT NULL,
    factor_end_date date NOT NULL,
    factor_observations integer NOT NULL,
    beta_observations integer NOT NULL,
    rf_annual double precision NOT NULL,
    mkt_premium_annual double precision NOT NULL,
    smb_premium_annual double precision NOT NULL,
    hml_premium_annual double precision NOT NULL,
    rmw_premium_annual double precision NOT NULL,
    cma_premium_annual double precision NOT NULL,
    alpha_annual double precision,
    alpha_pvalue double precision,
    beta_mkt double precision NOT NULL,
    beta_smb double precision NOT NULL,
    beta_hml double precision NOT NULL,
    beta_rmw double precision NOT NULL,
    beta_cma double precision NOT NULL,
    factor_contribution_mkt double precision NOT NULL,
    factor_contribution_smb double precision NOT NULL,
    factor_contribution_hml double precision NOT NULL,
    factor_contribution_rmw double precision NOT NULL,
    factor_contribution_cma double precision NOT NULL,
    expected_excess_return_annual double precision NOT NULL,
    expected_return_annual double precision NOT NULL,
    r_squared double precision,
    adj_r_squared double precision,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: experiment_results; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.experiment_results (
    run_id uuid NOT NULL,
    dataset text NOT NULL,
    row_number bigint NOT NULL,
    payload jsonb NOT NULL
);


--
-- Имя: experiment_runs; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.experiment_runs (
    run_id uuid NOT NULL,
    experiment text NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    config jsonb NOT NULL
);


--
-- Имя: ff5_assignments; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.ff5_assignments (
    effective_date date NOT NULL,
    end_date date NOT NULL,
    ticker character varying(20) NOT NULL,
    report_year integer NOT NULL,
    market_cap double precision,
    book_to_market double precision,
    profitability double precision,
    investment double precision,
    size_group character varying(1),
    value_group character varying(1),
    profitability_group character varying(1),
    investment_group character varying(1),
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: ff5_factors; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.ff5_factors (
    trading_date date NOT NULL,
    report_year integer,
    rf double precision,
    market_return double precision,
    mkt_rf double precision,
    smb double precision,
    hml double precision,
    rmw double precision,
    cma double precision,
    smb_bm double precision,
    smb_profitability double precision,
    smb_investment double precision,
    bm_sl double precision,
    bm_sn double precision,
    bm_sh double precision,
    bm_bl double precision,
    bm_bn double precision,
    bm_bh double precision,
    op_sw double precision,
    op_sn double precision,
    op_sr double precision,
    op_bw double precision,
    op_bn double precision,
    op_br double precision,
    inv_sa double precision,
    inv_sn double precision,
    inv_sc double precision,
    inv_ba double precision,
    inv_bn double precision,
    inv_bc double precision,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: ff5_regression; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.ff5_regression (
    ticker character varying(20) NOT NULL,
    alpha_daily double precision,
    alpha_annualized double precision,
    beta_mkt double precision,
    beta_smb double precision,
    beta_hml double precision,
    beta_rmw double precision,
    beta_cma double precision,
    p_alpha double precision,
    p_beta_mkt double precision,
    p_beta_smb double precision,
    p_beta_hml double precision,
    p_beta_rmw double precision,
    p_beta_cma double precision,
    r_squared double precision,
    adj_r_squared double precision,
    n_obs integer,
    start_date date,
    end_date date,
    hac_lags integer DEFAULT 5 NOT NULL,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


--
-- Имя: market_daily; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.market_daily (
    ticker character varying(20) NOT NULL,
    trading_date date NOT NULL,
    open numeric,
    close numeric,
    high numeric,
    low numeric,
    volume bigint,
    usd_rate numeric,
    eur_rate numeric,
    gold_price numeric,
    key_rate numeric,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: portfolio_metrics; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.portfolio_metrics (
    portfolio_name character varying(60) NOT NULL,
    calc_date date NOT NULL,
    method character varying(50) NOT NULL,
    observations integer NOT NULL,
    expected_return_annual double precision NOT NULL,
    volatility_annual double precision NOT NULL,
    sharpe_ratio double precision,
    historical_return_annual double precision,
    historical_volatility_annual double precision,
    historical_sharpe_ratio double precision,
    var_95_annual_approx double precision,
    cvar_95_annual_approx double precision,
    max_drawdown double precision,
    tracking_error_annual double precision,
    beta_imoex double precision,
    risk_free_rate double precision NOT NULL,
    risk_free_weight double precision NOT NULL,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: portfolio_weights; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.portfolio_weights (
    portfolio_name character varying(60) NOT NULL,
    max_rf_weight double precision NOT NULL,
    min_rf_weight double precision NOT NULL,
    ticker character varying(20) NOT NULL,
    calc_date date NOT NULL,
    method character varying(50) NOT NULL,
    weight double precision NOT NULL,
    risk_free_weight double precision NOT NULL,
    market_weight double precision NOT NULL,
    posterior_return double precision NOT NULL,
    lstm_pred_excess_21d double precision NOT NULL,
    lstm_alpha_annual double precision NOT NULL,
    lstm_expected_return_annual double precision NOT NULL,
    tft_pred_excess_21d double precision NOT NULL,
    tft_alpha_annual double precision NOT NULL,
    tft_expected_return_annual double precision NOT NULL,
    ensemble_alpha_annual double precision NOT NULL,
    ensemble_expected_return_annual double precision NOT NULL,
    expected_return_annual double precision NOT NULL,
    contribution_expected_return double precision NOT NULL,
    lstm_train_samples integer NOT NULL,
    tft_train_samples integer NOT NULL,
    lstm_val_mae_21d double precision NOT NULL,
    lstm_val_rmse_21d double precision NOT NULL,
    lstm_val_directional_accuracy double precision NOT NULL,
    tft_val_mae_21d double precision NOT NULL,
    tft_val_rmse_21d double precision NOT NULL,
    tft_val_directional_accuracy double precision NOT NULL,
    val_baseline_mae_21d double precision NOT NULL,
    val_baseline_rmse_21d double precision NOT NULL,
    val_baseline_directional_accuracy double precision NOT NULL,
    val_zero_mae_21d double precision NOT NULL,
    val_zero_rmse_21d double precision NOT NULL,
    val_train_positive_rate double precision NOT NULL,
    val_samples integer NOT NULL,
    dl_feature_count integer NOT NULL,
    dl_feature_date date NOT NULL,
    forecast_horizon_days integer NOT NULL,
    vol_forecast_annual double precision NOT NULL,
    vol_model_raw_annual double precision NOT NULL,
    vol_historical_annual double precision NOT NULL,
    vol_ratio_vs_historical double precision NOT NULL,
    vol_model character varying(60) NOT NULL,
    vol_train_samples integer NOT NULL,
    vol_val_mae_annual double precision,
    vol_val_rmse_annual double precision,
    vol_val_baseline_mae_annual double precision,
    vol_val_baseline_rmse_annual double precision,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: rf_zcyc_history; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.rf_zcyc_history (
    trading_date date NOT NULL,
    yield_1y_pct double precision NOT NULL,
    rf_daily double precision NOT NULL,
    source_name character varying(80) DEFAULT 'CBR_ZCYC_1Y'::character varying NOT NULL,
    downloaded_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT rf_zcyc_history_rf_daily_check CHECK ((rf_daily > ('-1'::integer)::double precision)),
    CONSTRAINT rf_zcyc_history_yield_1y_pct_check CHECK ((yield_1y_pct > ('-100'::integer)::double precision))
);


--
-- Имя: rl_ensemble_daily; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.rl_ensemble_daily (
    run_id character varying(40) NOT NULL,
    strategy character varying(80) NOT NULL,
    trading_date date NOT NULL,
    portfolio_return double precision NOT NULL,
    cumulative_return double precision NOT NULL,
    drawdown double precision NOT NULL,
    rf_return double precision,
    rf_weight double precision,
    turnover double precision,
    transaction_cost double precision,
    selected_agent character varying(20)
);


--
-- Имя: rl_ensemble_metrics; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.rl_ensemble_metrics (
    run_id character varying(40) NOT NULL,
    strategy character varying(80) NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    observations integer NOT NULL,
    total_return double precision,
    annual_return double precision,
    volatility double precision,
    sharpe double precision,
    sortino double precision,
    max_drawdown double precision,
    beta_imoex double precision,
    total_turnover double precision,
    transaction_cost double precision,
    avg_rf_weight double precision
);


--
-- Имя: rl_ensemble_weights; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.rl_ensemble_weights (
    run_id character varying(40) NOT NULL,
    strategy character varying(80) NOT NULL,
    trading_date date NOT NULL,
    ticker character varying(30) NOT NULL,
    weight double precision NOT NULL
);


--
-- Имя: stock_features; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.stock_features (
    trading_date date NOT NULL,
    close numeric NOT NULL,
    volume bigint,
    usd_rate numeric,
    eur_rate numeric,
    gold_price numeric,
    key_rate numeric,
    close_lag_1 numeric,
    close_lag_3 numeric,
    close_lag_5 numeric,
    return_1d numeric,
    ma_5 numeric,
    ma_20 numeric,
    target_close numeric,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: stock_features_v2; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.stock_features_v2 (
    trading_date date NOT NULL,
    close numeric NOT NULL,
    volume bigint,
    usd_rate numeric,
    eur_rate numeric,
    gold_price numeric,
    key_rate numeric,
    return_1d numeric,
    return_3d numeric,
    return_5d numeric,
    volatility_5 numeric,
    volatility_20 numeric,
    ma_ratio_5 numeric,
    ma_ratio_20 numeric,
    usd_return_1d numeric,
    gold_return_1d numeric,
    volume_ratio_5 numeric,
    rsi_14 numeric,
    macd numeric,
    macd_signal numeric,
    macd_histogram numeric,
    bollinger_position numeric,
    target_return numeric,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: stock_features_v3; Тип: ТАБЛИЦА; Схема: mart; Владелец: -
--

CREATE TABLE mart.stock_features_v3 (
    trading_date date NOT NULL,
    close numeric NOT NULL,
    volume bigint,
    usd_rate numeric,
    eur_rate numeric,
    gold_price numeric,
    key_rate numeric,
    return_1d numeric,
    return_3d numeric,
    return_5d numeric,
    volatility_5 numeric,
    volatility_20 numeric,
    ma_ratio_5 numeric,
    ma_ratio_20 numeric,
    usd_return_1d numeric,
    gold_return_1d numeric,
    volume_ratio_5 numeric,
    rsi_14 numeric,
    macd numeric,
    macd_signal numeric,
    macd_histogram numeric,
    bollinger_position numeric,
    ema_5 numeric,
    ema_14 numeric,
    ema_21 numeric,
    ema_50 numeric,
    close_ema_ratio_5 numeric,
    close_ema_ratio_14 numeric,
    close_ema_ratio_21 numeric,
    close_ema_ratio_50 numeric,
    target_return_1d numeric,
    target_return_3d numeric,
    target_return_5d numeric,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: cbr_currency; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.cbr_currency (
    id bigint NOT NULL,
    date date NOT NULL,
    currency character varying(10) NOT NULL,
    currency_id character varying(20),
    value numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: cbr_currency_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.cbr_currency_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: cbr_currency_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.cbr_currency_id_seq OWNED BY raw.cbr_currency.id;


--
-- Имя: cbr_key_rate; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.cbr_key_rate (
    id bigint NOT NULL,
    date date NOT NULL,
    key_rate numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: cbr_key_rate_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.cbr_key_rate_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: cbr_key_rate_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.cbr_key_rate_id_seq OWNED BY raw.cbr_key_rate.id;


--
-- Имя: cbr_metals; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.cbr_metals (
    id bigint NOT NULL,
    date date NOT NULL,
    metal character varying(20) NOT NULL,
    metal_id integer,
    price numeric NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: cbr_metals_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.cbr_metals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: cbr_metals_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.cbr_metals_id_seq OWNED BY raw.cbr_metals.id;


--
-- Имя: cbr_zcyc; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.cbr_zcyc (
    id bigint NOT NULL,
    date date NOT NULL,
    maturity_years numeric(5,2) NOT NULL,
    yield_percent numeric(10,6) NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: cbr_zcyc_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

ALTER TABLE raw.cbr_zcyc ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME raw.cbr_zcyc_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Имя: finam_fundamentals; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.finam_fundamentals (
    id bigint NOT NULL,
    ticker character varying(20) NOT NULL,
    report_year integer NOT NULL,
    period_end date NOT NULL,
    net_income double precision,
    assets double precision,
    equity double precision,
    pb double precision,
    market_cap double precision,
    book_to_market double precision,
    profitability double precision,
    investment double precision,
    source_url text NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: finam_fundamentals_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.finam_fundamentals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: finam_fundamentals_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.finam_fundamentals_id_seq OWNED BY raw.finam_fundamentals.id;


--
-- Имя: moex_candles; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.moex_candles (
    id bigint NOT NULL,
    open numeric,
    close numeric,
    high numeric,
    low numeric,
    value numeric,
    volume bigint,
    begin timestamp without time zone,
    end_time timestamp without time zone,
    ticker character varying(20),
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: moex_candles_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.moex_candles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: moex_candles_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.moex_candles_id_seq OWNED BY raw.moex_candles.id;


--
-- Имя: moex_fundamentals; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.moex_fundamentals (
    id bigint NOT NULL,
    ticker character varying(20) NOT NULL,
    report_year integer NOT NULL,
    net_income double precision,
    assets double precision,
    equity double precision,
    roa double precision,
    shares_outstanding bigint,
    source_url text NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: moex_fundamentals_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.moex_fundamentals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: moex_fundamentals_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.moex_fundamentals_id_seq OWNED BY raw.moex_fundamentals.id;


--
-- Имя: moex_indices; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.moex_indices (
    id bigint NOT NULL,
    index_code character varying(20) NOT NULL,
    trading_date date NOT NULL,
    close numeric,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: moex_indices_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

ALTER TABLE raw.moex_indices ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME raw.moex_indices_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Имя: smartlab_fundamentals; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.smartlab_fundamentals (
    id bigint NOT NULL,
    ticker character varying(20) NOT NULL,
    report_year integer NOT NULL,
    report_date date,
    net_income double precision,
    assets double precision,
    equity double precision,
    capex double precision,
    shares_common double precision,
    shares_preferred double precision,
    market_cap double precision,
    roe double precision,
    source_url text NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: smartlab_fundamentals_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.smartlab_fundamentals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: smartlab_fundamentals_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.smartlab_fundamentals_id_seq OWNED BY raw.smartlab_fundamentals.id;


--
-- Имя: yahoo_fundamentals; Тип: ТАБЛИЦА; Схема: raw; Владелец: -
--

CREATE TABLE raw.yahoo_fundamentals (
    id bigint NOT NULL,
    ticker character varying(20) NOT NULL,
    yahoo_symbol character varying(30) NOT NULL,
    report_year integer NOT NULL,
    period_end date NOT NULL,
    net_income double precision,
    assets double precision,
    equity double precision,
    capex double precision,
    ordinary_shares double precision,
    preferred_shares double precision,
    market_cap double precision,
    market_cap_yahoo double precision,
    market_cap_source character varying(50),
    source_url text NOT NULL,
    loaded_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Имя: yahoo_fundamentals_id_seq; Тип: ПОСЛЕДОВАТЕЛЬНОСТЬ; Схема: raw; Владелец: -
--

CREATE SEQUENCE raw.yahoo_fundamentals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Имя: yahoo_fundamentals_id_seq; Тип: ПРИНАДЛЕЖНОСТЬ ПОСЛЕДОВАТЕЛЬНОСТИ; Схема: raw; Владелец: -
--

ALTER SEQUENCE raw.yahoo_fundamentals_id_seq OWNED BY raw.yahoo_fundamentals.id;


--
-- Имя: job_logs log_id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.job_logs ALTER COLUMN log_id SET DEFAULT nextval('app.job_logs_log_id_seq'::regclass);


--
-- Имя: instruments instrument_id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.instruments ALTER COLUMN instrument_id SET DEFAULT nextval('core.instruments_instrument_id_seq'::regclass);


--
-- Имя: cbr_currency id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_currency ALTER COLUMN id SET DEFAULT nextval('raw.cbr_currency_id_seq'::regclass);


--
-- Имя: cbr_key_rate id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_key_rate ALTER COLUMN id SET DEFAULT nextval('raw.cbr_key_rate_id_seq'::regclass);


--
-- Имя: cbr_metals id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_metals ALTER COLUMN id SET DEFAULT nextval('raw.cbr_metals_id_seq'::regclass);


--
-- Имя: finam_fundamentals id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.finam_fundamentals ALTER COLUMN id SET DEFAULT nextval('raw.finam_fundamentals_id_seq'::regclass);


--
-- Имя: moex_candles id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_candles ALTER COLUMN id SET DEFAULT nextval('raw.moex_candles_id_seq'::regclass);


--
-- Имя: moex_fundamentals id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_fundamentals ALTER COLUMN id SET DEFAULT nextval('raw.moex_fundamentals_id_seq'::regclass);


--
-- Имя: smartlab_fundamentals id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.smartlab_fundamentals ALTER COLUMN id SET DEFAULT nextval('raw.smartlab_fundamentals_id_seq'::regclass);


--
-- Имя: yahoo_fundamentals id; Тип: ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.yahoo_fundamentals ALTER COLUMN id SET DEFAULT nextval('raw.yahoo_fundamentals_id_seq'::regclass);


--
-- Имя: input_rows input_rows_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.input_rows
    ADD CONSTRAINT input_rows_pkey PRIMARY KEY (snapshot_id, dataset, row_number);


--
-- Имя: input_snapshots input_snapshots_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.input_snapshots
    ADD CONSTRAINT input_snapshots_pkey PRIMARY KEY (snapshot_id);


--
-- Имя: job_logs job_logs_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.job_logs
    ADD CONSTRAINT job_logs_pkey PRIMARY KEY (log_id);


--
-- Имя: jobs jobs_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.jobs
    ADD CONSTRAINT jobs_pkey PRIMARY KEY (job_id);


--
-- Имя: portfolio_versions portfolio_versions_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.portfolio_versions
    ADD CONSTRAINT portfolio_versions_pkey PRIMARY KEY (version_id);


--
-- Имя: portfolios portfolios_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.portfolios
    ADD CONSTRAINT portfolios_pkey PRIMARY KEY (portfolio_id);


--
-- Имя: fundamentals fundamentals_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.fundamentals
    ADD CONSTRAINT fundamentals_pkey PRIMARY KEY (instrument_id, report_year);


--
-- Имя: instruments instruments_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.instruments
    ADD CONSTRAINT instruments_pkey PRIMARY KEY (instrument_id);


--
-- Имя: currency_rates pk_core_currency_rates; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.currency_rates
    ADD CONSTRAINT pk_core_currency_rates PRIMARY KEY (currency, date);


--
-- Имя: key_rates pk_core_key_rates; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.key_rates
    ADD CONSTRAINT pk_core_key_rates PRIMARY KEY (date);


--
-- Имя: market_indices pk_core_market_indices; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.market_indices
    ADD CONSTRAINT pk_core_market_indices PRIMARY KEY (index_code, trading_date);


--
-- Имя: market_prices pk_core_market_prices; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.market_prices
    ADD CONSTRAINT pk_core_market_prices PRIMARY KEY (instrument_id, trading_date);


--
-- Имя: metal_prices pk_core_metal_prices; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.metal_prices
    ADD CONSTRAINT pk_core_metal_prices PRIMARY KEY (metal, date);


--
-- Имя: risk_free_curve pk_core_risk_free_curve; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.risk_free_curve
    ADD CONSTRAINT pk_core_risk_free_curve PRIMARY KEY (date, maturity_years);


--
-- Имя: instruments uq_core_instrument; Тип: ОГРАНИЧЕНИЕ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.instruments
    ADD CONSTRAINT uq_core_instrument UNIQUE (ticker);


--
-- Имя: asset_correlation asset_correlation_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.asset_correlation
    ADD CONSTRAINT asset_correlation_pkey PRIMARY KEY (ticker_a, ticker_b);


--
-- Имя: asset_returns asset_returns_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.asset_returns
    ADD CONSTRAINT asset_returns_pkey PRIMARY KEY (ticker, trading_date);


--
-- Имя: asset_risk_metrics asset_risk_metrics_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.asset_risk_metrics
    ADD CONSTRAINT asset_risk_metrics_pkey PRIMARY KEY (ticker);


--
-- Имя: backtest_daily backtest_daily_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.backtest_daily
    ADD CONSTRAINT backtest_daily_pkey PRIMARY KEY (portfolio_name, trading_date);


--
-- Имя: backtest_metrics backtest_metrics_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.backtest_metrics
    ADD CONSTRAINT backtest_metrics_pkey PRIMARY KEY (portfolio_name);


--
-- Имя: backtest_weights backtest_weights_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.backtest_weights
    ADD CONSTRAINT backtest_weights_pkey PRIMARY KEY (portfolio_name, rebalance_date, ticker);


--
-- Имя: black_litterman black_litterman_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.black_litterman
    ADD CONSTRAINT black_litterman_pkey PRIMARY KEY (ticker, calc_date);


--
-- Имя: code_versions code_versions_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.code_versions
    ADD CONSTRAINT code_versions_pkey PRIMARY KEY (code_version);


--
-- Имя: expected_returns expected_returns_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.expected_returns
    ADD CONSTRAINT expected_returns_pkey PRIMARY KEY (ticker);


--
-- Имя: experiment_results experiment_results_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.experiment_results
    ADD CONSTRAINT experiment_results_pkey PRIMARY KEY (run_id, dataset, row_number);


--
-- Имя: experiment_runs experiment_runs_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.experiment_runs
    ADD CONSTRAINT experiment_runs_pkey PRIMARY KEY (run_id);


--
-- Имя: ff5_assignments ff5_assignments_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.ff5_assignments
    ADD CONSTRAINT ff5_assignments_pkey PRIMARY KEY (effective_date, ticker);


--
-- Имя: ff5_factors ff5_factors_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.ff5_factors
    ADD CONSTRAINT ff5_factors_pkey PRIMARY KEY (trading_date);


--
-- Имя: ff5_regression ff5_regression_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.ff5_regression
    ADD CONSTRAINT ff5_regression_pkey PRIMARY KEY (ticker);


--
-- Имя: market_daily pk_market_daily; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.market_daily
    ADD CONSTRAINT pk_market_daily PRIMARY KEY (ticker, trading_date);


--
-- Имя: portfolio_metrics portfolio_metrics_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.portfolio_metrics
    ADD CONSTRAINT portfolio_metrics_pkey PRIMARY KEY (portfolio_name);


--
-- Имя: portfolio_weights portfolio_weights_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.portfolio_weights
    ADD CONSTRAINT portfolio_weights_pkey PRIMARY KEY (portfolio_name, ticker);


--
-- Имя: rf_zcyc_history rf_zcyc_history_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.rf_zcyc_history
    ADD CONSTRAINT rf_zcyc_history_pkey PRIMARY KEY (trading_date);


--
-- Имя: rl_ensemble_daily rl_ensemble_daily_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.rl_ensemble_daily
    ADD CONSTRAINT rl_ensemble_daily_pkey PRIMARY KEY (run_id, strategy, trading_date);


--
-- Имя: rl_ensemble_metrics rl_ensemble_metrics_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.rl_ensemble_metrics
    ADD CONSTRAINT rl_ensemble_metrics_pkey PRIMARY KEY (run_id, strategy);


--
-- Имя: rl_ensemble_weights rl_ensemble_weights_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.rl_ensemble_weights
    ADD CONSTRAINT rl_ensemble_weights_pkey PRIMARY KEY (run_id, strategy, trading_date, ticker);


--
-- Имя: stock_features stock_features_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.stock_features
    ADD CONSTRAINT stock_features_pkey PRIMARY KEY (trading_date);


--
-- Имя: stock_features_v2 stock_features_v2_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.stock_features_v2
    ADD CONSTRAINT stock_features_v2_pkey PRIMARY KEY (trading_date);


--
-- Имя: stock_features_v3 stock_features_v3_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.stock_features_v3
    ADD CONSTRAINT stock_features_v3_pkey PRIMARY KEY (trading_date);


--
-- Имя: cbr_currency cbr_currency_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_currency
    ADD CONSTRAINT cbr_currency_pkey PRIMARY KEY (id);


--
-- Имя: cbr_key_rate cbr_key_rate_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_key_rate
    ADD CONSTRAINT cbr_key_rate_pkey PRIMARY KEY (id);


--
-- Имя: cbr_metals cbr_metals_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_metals
    ADD CONSTRAINT cbr_metals_pkey PRIMARY KEY (id);


--
-- Имя: cbr_zcyc cbr_zcyc_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_zcyc
    ADD CONSTRAINT cbr_zcyc_pkey PRIMARY KEY (id);


--
-- Имя: finam_fundamentals finam_fundamentals_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.finam_fundamentals
    ADD CONSTRAINT finam_fundamentals_pkey PRIMARY KEY (id);


--
-- Имя: finam_fundamentals finam_fundamentals_ticker_report_year_key; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.finam_fundamentals
    ADD CONSTRAINT finam_fundamentals_ticker_report_year_key UNIQUE (ticker, report_year);


--
-- Имя: moex_candles moex_candles_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_candles
    ADD CONSTRAINT moex_candles_pkey PRIMARY KEY (id);


--
-- Имя: moex_fundamentals moex_fundamentals_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_fundamentals
    ADD CONSTRAINT moex_fundamentals_pkey PRIMARY KEY (id);


--
-- Имя: moex_fundamentals moex_fundamentals_ticker_report_year_key; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_fundamentals
    ADD CONSTRAINT moex_fundamentals_ticker_report_year_key UNIQUE (ticker, report_year);


--
-- Имя: moex_indices moex_indices_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_indices
    ADD CONSTRAINT moex_indices_pkey PRIMARY KEY (id);


--
-- Имя: smartlab_fundamentals smartlab_fundamentals_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.smartlab_fundamentals
    ADD CONSTRAINT smartlab_fundamentals_pkey PRIMARY KEY (id);


--
-- Имя: smartlab_fundamentals smartlab_fundamentals_ticker_report_year_key; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.smartlab_fundamentals
    ADD CONSTRAINT smartlab_fundamentals_ticker_report_year_key UNIQUE (ticker, report_year);


--
-- Имя: cbr_currency uq_cbr_currency; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_currency
    ADD CONSTRAINT uq_cbr_currency UNIQUE (date, currency);


--
-- Имя: cbr_key_rate uq_cbr_key_rate; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_key_rate
    ADD CONSTRAINT uq_cbr_key_rate UNIQUE (date);


--
-- Имя: cbr_metals uq_cbr_metal; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_metals
    ADD CONSTRAINT uq_cbr_metal UNIQUE (date, metal);


--
-- Имя: moex_candles uq_moex_candle; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_candles
    ADD CONSTRAINT uq_moex_candle UNIQUE (ticker, begin);


--
-- Имя: cbr_zcyc uq_raw_cbr_zcyc; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.cbr_zcyc
    ADD CONSTRAINT uq_raw_cbr_zcyc UNIQUE (date, maturity_years);


--
-- Имя: moex_indices uq_raw_moex_indices; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.moex_indices
    ADD CONSTRAINT uq_raw_moex_indices UNIQUE (index_code, trading_date);


--
-- Имя: yahoo_fundamentals yahoo_fundamentals_pkey; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.yahoo_fundamentals
    ADD CONSTRAINT yahoo_fundamentals_pkey PRIMARY KEY (id);


--
-- Имя: yahoo_fundamentals yahoo_fundamentals_ticker_report_year_key; Тип: ОГРАНИЧЕНИЕ; Схема: raw; Владелец: -
--

ALTER TABLE ONLY raw.yahoo_fundamentals
    ADD CONSTRAINT yahoo_fundamentals_ticker_report_year_key UNIQUE (ticker, report_year);


--
-- Имя: job_logs_job_idx; Тип: ИНДЕКС; Схема: app; Владелец: -
--

CREATE INDEX job_logs_job_idx ON app.job_logs USING btree (job_id, log_id);


--
-- Имя: jobs_queue_idx; Тип: ИНДЕКС; Схема: app; Владелец: -
--

CREATE INDEX jobs_queue_idx ON app.jobs USING btree (created_at) WHERE (status = 'queued'::text);


--
-- Имя: jobs_version_idx; Тип: ИНДЕКС; Схема: app; Владелец: -
--

CREATE INDEX jobs_version_idx ON app.jobs USING btree (version_id);


--
-- Имя: portfolio_versions_portfolio_idx; Тип: ИНДЕКС; Схема: app; Владелец: -
--

CREATE INDEX portfolio_versions_portfolio_idx ON app.portfolio_versions USING btree (portfolio_id, created_at);


--
-- Имя: idx_asset_returns_date; Тип: ИНДЕКС; Схема: mart; Владелец: -
--

CREATE INDEX idx_asset_returns_date ON mart.asset_returns USING btree (trading_date);


--
-- Имя: idx_asset_returns_ticker; Тип: ИНДЕКС; Схема: mart; Владелец: -
--

CREATE INDEX idx_asset_returns_ticker ON mart.asset_returns USING btree (ticker);


--
-- Имя: input_rows input_rows_snapshot_id_fkey; Тип: ВНЕШНИЙ КЛЮЧ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.input_rows
    ADD CONSTRAINT input_rows_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES app.input_snapshots(snapshot_id);


--
-- Имя: job_logs job_logs_job_id_fkey; Тип: ВНЕШНИЙ КЛЮЧ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.job_logs
    ADD CONSTRAINT job_logs_job_id_fkey FOREIGN KEY (job_id) REFERENCES app.jobs(job_id);


--
-- Имя: jobs jobs_input_snapshot_fk; Тип: ВНЕШНИЙ КЛЮЧ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.jobs
    ADD CONSTRAINT jobs_input_snapshot_fk FOREIGN KEY (snapshot_id) REFERENCES app.input_snapshots(snapshot_id);


--
-- Имя: jobs jobs_result_fk; Тип: ВНЕШНИЙ КЛЮЧ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.jobs
    ADD CONSTRAINT jobs_result_fk FOREIGN KEY (run_id) REFERENCES mart.experiment_runs(run_id);


--
-- Имя: jobs jobs_version_id_fkey; Тип: ВНЕШНИЙ КЛЮЧ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.jobs
    ADD CONSTRAINT jobs_version_id_fkey FOREIGN KEY (version_id) REFERENCES app.portfolio_versions(version_id);


--
-- Имя: portfolio_versions portfolio_versions_portfolio_id_fkey; Тип: ВНЕШНИЙ КЛЮЧ; Схема: app; Владелец: -
--

ALTER TABLE ONLY app.portfolio_versions
    ADD CONSTRAINT portfolio_versions_portfolio_id_fkey FOREIGN KEY (portfolio_id) REFERENCES app.portfolios(portfolio_id);


--
-- Имя: fundamentals fk_fundamentals_instrument; Тип: ВНЕШНИЙ КЛЮЧ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.fundamentals
    ADD CONSTRAINT fk_fundamentals_instrument FOREIGN KEY (instrument_id) REFERENCES core.instruments(instrument_id);


--
-- Имя: market_prices fk_market_prices_instrument; Тип: ВНЕШНИЙ КЛЮЧ; Схема: core; Владелец: -
--

ALTER TABLE ONLY core.market_prices
    ADD CONSTRAINT fk_market_prices_instrument FOREIGN KEY (instrument_id) REFERENCES core.instruments(instrument_id);


--
-- Имя: experiment_results experiment_results_run_id_fkey; Тип: ВНЕШНИЙ КЛЮЧ; Схема: mart; Владелец: -
--

ALTER TABLE ONLY mart.experiment_results
    ADD CONSTRAINT experiment_results_run_id_fkey FOREIGN KEY (run_id) REFERENCES mart.experiment_runs(run_id);


--
-- Выгрузка схемы PostgreSQL завершена
--
