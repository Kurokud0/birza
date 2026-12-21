from datetime import datetime

from portfolio_app.db import get_connection
from portfolio_app.settings import COMPANIES

QUERIES = [
    (
        "staging.moex_candles",
        """
        INSERT INTO staging.moex_candles (
            ticker, trading_date, open, close, high, low, value, volume
        )
        SELECT
            ticker, begin::DATE, open, close, high, low, value, volume
        FROM raw.moex_candles
        WHERE ticker IS NOT NULL
          AND begin IS NOT NULL
          AND open IS NOT NULL
          AND close IS NOT NULL
          AND high IS NOT NULL
          AND low IS NOT NULL
          AND volume IS NOT NULL
          AND open > 0
          AND close > 0
          AND high > 0
          AND low > 0
          AND high >= low
          AND close BETWEEN low AND high
          AND volume >= 0
        ON CONFLICT (ticker, trading_date)
        DO UPDATE SET
            open = EXCLUDED.open,
            close = EXCLUDED.close,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            value = EXCLUDED.value,
            volume = EXCLUDED.volume
        """,
    ),
    (
        "staging.moex_indices",
        """
        INSERT INTO staging.moex_indices (
            index_code, trading_date, close
        )
        SELECT
            index_code, trading_date::DATE, close
        FROM raw.moex_indices
        WHERE index_code IS NOT NULL
          AND trading_date IS NOT NULL
          AND close IS NOT NULL
          AND close > 0
        ON CONFLICT (index_code, trading_date)
        DO UPDATE SET close = EXCLUDED.close
        """,
    ),
    (
        "staging.cbr_currency",
        """
        INSERT INTO staging.cbr_currency (
            currency, date, currency_id, value
        )
        SELECT
            currency, date::DATE, TRIM(currency_id), value
        FROM raw.cbr_currency
        WHERE currency IS NOT NULL
          AND date IS NOT NULL
          AND value IS NOT NULL
          AND value > 0
        ON CONFLICT (date, currency)
        DO UPDATE SET
            currency_id = EXCLUDED.currency_id,
            value = EXCLUDED.value
        """,
    ),
    (
        "staging.cbr_metals",
        """
        INSERT INTO staging.cbr_metals (
            metal, date, metal_id, price
        )
        SELECT
            metal, date::DATE, metal_id, price
        FROM raw.cbr_metals
        WHERE metal IS NOT NULL
          AND date IS NOT NULL
          AND price IS NOT NULL
          AND price > 0
        ON CONFLICT (date, metal)
        DO UPDATE SET
            metal_id = EXCLUDED.metal_id,
            price = EXCLUDED.price
        """,
    ),
    (
        "staging.cbr_key_rate",
        """
        INSERT INTO staging.cbr_key_rate (
            date, key_rate
        )
        SELECT
            date::DATE, key_rate
        FROM raw.cbr_key_rate
        WHERE date IS NOT NULL
          AND key_rate >= 0
        ON CONFLICT (date)
        DO UPDATE SET key_rate = EXCLUDED.key_rate
        """,
    ),
    (
        "staging.cbr_zcyc",
        """
        INSERT INTO staging.cbr_zcyc (
            date, maturity_years, yield_percent
        )
        SELECT
            date::DATE, maturity_years, yield_percent
        FROM raw.cbr_zcyc
        WHERE date IS NOT NULL
          AND maturity_years IS NOT NULL
          AND yield_percent IS NOT NULL
          AND maturity_years > 0
        ON CONFLICT (date, maturity_years)
        DO UPDATE SET
            yield_percent = EXCLUDED.yield_percent
        """,
    ),
    (
        "core.instruments",
        """
        INSERT INTO core.instruments (
            ticker, instrument_name, market, currency
        )
        VALUES (%s, %s, 'MOEX', 'RUB')
        ON CONFLICT (ticker)
        DO UPDATE SET
            instrument_name = EXCLUDED.instrument_name,
            market = EXCLUDED.market,
            currency = EXCLUDED.currency
        """,
    ),
    (
        "core.market_prices",
        """
        INSERT INTO core.market_prices (
            instrument_id, trading_date,
            open, close, high, low, value, volume
        )
        SELECT
            i.instrument_id, s.trading_date,
            s.open, s.close, s.high, s.low, s.value, s.volume
        FROM staging.moex_candles s
        JOIN core.instruments i
            ON i.ticker = s.ticker
        ON CONFLICT (instrument_id, trading_date)
        DO UPDATE SET
            open = EXCLUDED.open,
            close = EXCLUDED.close,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            value = EXCLUDED.value,
            volume = EXCLUDED.volume
        """,
    ),
    (
        "core.market_indices",
        """
        INSERT INTO core.market_indices (
            index_code, trading_date, close
        )
        SELECT
            index_code, trading_date, close
        FROM staging.moex_indices
        ON CONFLICT (index_code, trading_date)
        DO UPDATE SET close = EXCLUDED.close
        """,
    ),
    (
        "core.currency_rates",
        """
        INSERT INTO core.currency_rates (
            currency, date, currency_id, value
        )
        SELECT
            currency, date, currency_id, value
        FROM staging.cbr_currency
        ON CONFLICT (currency, date)
        DO UPDATE SET
            currency_id = EXCLUDED.currency_id,
            value = EXCLUDED.value
        """,
    ),
    (
        "core.metal_prices",
        """
        INSERT INTO core.metal_prices (
            metal, date, metal_id, price
        )
        SELECT
            metal, date, metal_id, price
        FROM staging.cbr_metals
        ON CONFLICT (metal, date)
        DO UPDATE SET
            metal_id = EXCLUDED.metal_id,
            price = EXCLUDED.price
        """,
    ),
    (
        "core.key_rates",
        """
        INSERT INTO core.key_rates (
            date, key_rate
        )
        SELECT
            date, key_rate
        FROM staging.cbr_key_rate
        ON CONFLICT (date)
        DO UPDATE SET key_rate = EXCLUDED.key_rate
        """,
    ),
    (
        "core.risk_free_curve",
        """
        INSERT INTO core.risk_free_curve (
            date, maturity_years, yield_percent
        )
        SELECT
            date, maturity_years, yield_percent
        FROM staging.cbr_zcyc
        ON CONFLICT (date, maturity_years)
        DO UPDATE SET
            yield_percent = EXCLUDED.yield_percent
        """,
    ),
    (
        "mart.market_daily",
        """
        INSERT INTO mart.market_daily (
            ticker, trading_date,
            open, close, high, low, volume,
            usd_rate, eur_rate, gold_price, key_rate
        )
        SELECT
            i.ticker,
            mp.trading_date,
            mp.open,
            mp.close,
            mp.high,
            mp.low,
            mp.volume,
            usd.value,
            eur.value,
            gold.price,
            kr.key_rate
        FROM core.market_prices mp
        JOIN core.instruments i
            ON i.instrument_id = mp.instrument_id
        LEFT JOIN core.currency_rates usd
            ON usd.date = mp.trading_date
            AND usd.currency = 'USD'
        LEFT JOIN core.currency_rates eur
            ON eur.date = mp.trading_date
            AND eur.currency = 'EUR'
        LEFT JOIN core.metal_prices gold
            ON gold.date = mp.trading_date
            AND gold.metal = 'GOLD'
        LEFT JOIN core.key_rates kr
            ON kr.date = mp.trading_date
        ON CONFLICT (ticker, trading_date)
        DO UPDATE SET
            open = EXCLUDED.open,
            close = EXCLUDED.close,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            volume = EXCLUDED.volume,
            usd_rate = EXCLUDED.usd_rate,
            eur_rate = EXCLUDED.eur_rate,
            gold_price = EXCLUDED.gold_price,
            key_rate = EXCLUDED.key_rate,
            loaded_at = CURRENT_TIMESTAMP
        """,
    ),
]


def log_transform(cursor, table, start_time, status, rows, error=None):
    cursor.execute(
        """
        INSERT INTO etl.transform_log (
            table_name, start_time, end_time,
            status, rows_affected, error_message
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (table, start_time, datetime.now(), status, rows, error),
    )


def main():
    print("ЗАПУСК TRANSFORM")

    connection = get_connection()

    try:
        with connection.cursor() as cursor:
            for table, query in QUERIES:
                start_time = datetime.now()

                try:
                    if table == "core.instruments":
                        cursor.executemany(query, list(COMPANIES.items()))
                    else:
                        cursor.execute(query)
                    rows = cursor.rowcount

                    log_transform(cursor, table, start_time, "SUCCESS", rows)

                    print(f"{table}: {rows}")

                except Exception as error:
                    log_transform(cursor, table, start_time, "FAILED", 0, str(error))
                    raise

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

    print("TRANSFORM ЗАВЕРШЕН")


if __name__ == "__main__":
    main()
