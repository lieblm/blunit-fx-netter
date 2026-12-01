"""Data models for Blunit FX Internalizer."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class CurrencyPair(str, Enum):
    """Supported FX currency pairs in the EUR-Hub multi-currency netter."""
    EUR_CZK = "EUR/CZK"
    EUR_USD = "EUR/USD"
    USD_CZK = "USD/CZK"

    @property
    def base_currency(self) -> str:
        """Return base currency code (e.g. EUR in EUR/CZK)."""
        return self.value.split("/")[0]

    @property
    def quote_currency(self) -> str:
        """Return quote currency code (e.g. CZK in EUR/CZK)."""
        return self.value.split("/")[1]


class OrderSide(str, Enum):
    """Side of the order from the client's perspective for the base currency."""
    BUY = "BUY"    # Client buys base currency, pays quote currency
    SELL = "SELL"  # Client sells base currency, receives quote currency

    @property
    def opposite(self) -> "OrderSide":
        """Return opposite side."""
        return OrderSide.SELL if self == OrderSide.BUY else OrderSide.BUY


@dataclass(frozen=True)
class ClientOrder:
    """Incoming client FX order."""
    order_id: str
    timestamp: datetime
    side: OrderSide
    volume_eur: float  # Base currency volume (EUR for EUR/CZK & EUR/USD, USD for USD/CZK)
    currency_pair: CurrencyPair = CurrencyPair.EUR_CZK

    @property
    def volume_base(self) -> float:
        """Base currency volume (alias for backwards-compatible volume_eur)."""
        return self.volume_eur


@dataclass(frozen=True)
class ExecutionReport:
    """Result of internalizing a client order."""
    order_id: str
    timestamp: datetime
    side: OrderSide
    volume_eur: float
    client_rate: float
    mid_rate: float
    volume_czk: float
    spread_profit_czk: float
    nop_after_eur: float
    currency_pair: CurrencyPair = CurrencyPair.EUR_CZK
    volume_quote: float = 0.0
    nop_after_usd: float = 0.0


@dataclass(frozen=True)
class HedgeTrade:
    """External hedge execution to neutralize Net Open Position (NOP)."""
    hedge_id: str
    timestamp: datetime
    side: OrderSide   # Side of hedge trade for base currency on external market
    volume_eur: float # Base currency volume hedged (EUR on EUR/CZK or EUR/USD; USD if direct)
    hedge_rate: float # Executed external rate
    volume_czk: float # Quote/equivalent CZK value
    nop_before_eur: float
    nop_after_eur: float
    hedge_type: str = "HARD_STOP"  # "HARD_STOP", "OPPORTUNISTIC", "TIME_STOP", "WEEKEND_FLATTEN", "BLOCK_SPLIT"
    currency_pair: CurrencyPair = CurrencyPair.EUR_CZK
    hedge_cost_czk: float = 0.0


@dataclass
class AccountState:
    """Current state of multi-currency omnibus internalizer account."""
    balance_eur: float = 0.0
    balance_czk: float = 0.0
    total_spread_profit_czk: float = 0.0
    balance_usd: float = 0.0
    total_hedge_cost_czk: float = 0.0

    @property
    def nop_eur(self) -> float:
        """Net Open Position in EUR."""
        return self.balance_eur

    @property
    def nop_usd(self) -> float:
        """Net Open Position in USD."""
        return self.balance_usd

    def mtm_pnl_czk(
        self,
        mid_rate: float,
        usd_czk_rate: Optional[float] = None,
        eur_usd_rate: Optional[float] = None,
    ) -> float:
        """
        Mark-to-Market total PnL in accounting currency (CZK).
        MtM PnL = balance_czk + balance_eur * eur_czk + balance_usd * usd_czk.
        """
        total = self.balance_czk + (self.balance_eur * mid_rate)
        if abs(self.balance_usd) > 1e-9:
            eff_usd_czk = (
                usd_czk_rate
                if usd_czk_rate is not None
                else (mid_rate / eur_usd_rate if eur_usd_rate and eur_usd_rate > 0 else 0.0)
            )
            total += self.balance_usd * eff_usd_czk
        return total


@dataclass(frozen=True)
class TradeRecord:
    """
    Unified ledger record of an executed transaction (client trade or hedge)
    including resulting account balances and running Mark-to-Market PnL.
    """
    trade_id: str
    timestamp: datetime
    event_type: str         # "CLIENT" or "HEDGE"
    side: OrderSide
    volume_eur: float
    execution_rate: float
    volume_czk: float
    spread_profit_czk: float
    balance_eur: float
    balance_czk: float
    nop_eur: float
    market_rate: float
    running_pnl_czk: float
    running_pnl_eur: float
    event_subtype: str = "" # "HARD_STOP", "OPPORTUNISTIC", "TIME_STOP", "WEEKEND_FLATTEN", "BLOCK_SPLIT"
    currency_pair: str = "EUR/CZK"
    balance_usd: float = 0.0
