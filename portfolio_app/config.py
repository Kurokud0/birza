import math
from dataclasses import asdict, dataclass
from datetime import date

# Начальные настройки продукта; будущий уровень риска ими не гарантируется.
from .settings import PORTFOLIO_DEFAULTS, PRESETS


@dataclass(frozen=True)
class PortfolioConfig:
    tickers: tuple[str, ...]
    start: str
    end: str
    capital: float = PORTFOLIO_DEFAULTS["capital"]
    preset: str = PORTFOLIO_DEFAULTS["preset"]
    exposure: float | None = None
    max_weight: float = PORTFOLIO_DEFAULTS["max_weight"]
    method: str = PORTFOLIO_DEFAULTS["method"]
    rebalance_sessions: int = PORTFOLIO_DEFAULTS["rebalance_sessions"]
    lookback: int = PORTFOLIO_DEFAULTS["lookback"]
    commission: float = PORTFOLIO_DEFAULTS["commission"]
    slippage: float = PORTFOLIO_DEFAULTS["slippage"]
    dividend_tax: float = PORTFOLIO_DEFAULTS["dividend_tax"]
    return_mode: str = PORTFOLIO_DEFAULTS["return_mode"]

    def __post_init__(self):
        tickers = tuple(str(t).strip().upper() for t in self.tickers)
        # frozen защищает готовую конфигурацию; нормализация разрешена только при создании.
        object.__setattr__(self, "tickers", tickers)
        if (
            not tickers
            or len(set(tickers)) != len(tickers)
            or any(not t or not t.isalnum() for t in tickers)
        ):
            raise ValueError("Укажите уникальные непустые тикеры")
        if self.preset not in PRESETS and self.preset != "custom":
            raise ValueError("Неизвестный профиль стратегии")
        if self.preset == "custom" and self.exposure is None:
            raise ValueError("Для пользовательского профиля нужно указать долю акций")
        exposure = self.exposure
        if exposure is None:
            exposure = PRESETS[self.preset]
        object.__setattr__(self, "exposure", exposure)
        numbers = [
            self.capital,
            exposure,
            self.max_weight,
            self.commission,
            self.slippage,
            self.dividend_tax,
        ]
        for value in numbers:
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Параметры должны быть конечными числами")
        if self.capital <= 0:
            raise ValueError("Капитал должен быть положительным")
        if not 0 <= exposure <= 1:
            raise ValueError("Доля акций должна быть от 0 до 1")
        if not 0 < self.max_weight <= 1:
            raise ValueError("Лимит одной бумаги должен быть больше 0 и не больше 1")
        if len(tickers) * self.max_weight < exposure - 1e-10:
            raise ValueError(
                "Недостаточно компаний для указанной доли акций и лимита бумаги"
            )
        if (
            not 0 <= self.commission + self.slippage < 0.10
            or min(self.commission, self.slippage) < 0
        ):
            raise ValueError("Некорректные торговые издержки")
        if not 0 <= self.dividend_tax < 1:
            raise ValueError("Некорректная ставка налога на дивиденды")
        if self.method not in {"equal_weight", "min_variance", "rf_only"}:
            raise ValueError("Метод не проверен для использования в приложении")
        if self.method == "rf_only" and exposure != 0:
            raise ValueError("Режим rf_only требует exposure=0")
        if self.return_mode not in {"total_return", "price_only"}:
            raise ValueError("Неизвестный режим доходности")
        if not isinstance(self.rebalance_sessions, int) or self.rebalance_sessions < 1:
            raise ValueError("Некорректный интервал ребалансировки")
        if not isinstance(self.lookback, int) or self.lookback < 60:
            raise ValueError("Историческое окно должно содержать не менее 60 сессий")
        if date.fromisoformat(self.start) >= date.fromisoformat(self.end):
            raise ValueError("Дата start должна предшествовать end")

    def to_dict(self):
        return asdict(self)
