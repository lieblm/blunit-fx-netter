"""Pricing model for EUR/CZK, EUR/USD, and synthetic USD/CZK with inventory skewing."""

from dataclasses import dataclass
from typing import Optional
from .models import CurrencyPair, OrderSide


@dataclass
class PricingModel:
    """
    Market pricing model for EUR/CZK, EUR/USD, and synthetic USD/CZK
    with symmetric bid/ask spread and optional inventory-based price skewing.

    EUR/CZK serves as the CEE anchor and EUR/USD as the global major liquid hub.
    Synthetic USD/CZK is derived directly as EUR/CZK / EUR/USD.
    """
    mid_rate: float = 24.50
    spread_pct: float = 0.004
    skew_factor: float = 0.0
    hedge_limit: float = 25_000.0
    eur_usd_mid_rate: float = 1.08
    eur_usd_spread_pct: Optional[float] = None
    usd_czk_spread_pct: Optional[float] = None
    usd_skew_factor: Optional[float] = None
    usd_hedge_limit: float = 15_000.0

    @property
    def half_spread(self) -> float:
        """Half-spread margin applied to mid rate."""
        return self.spread_pct / 2.0

    @property
    def bid_rate(self) -> float:
        """Client sell rate (Internalizer buys EUR from client) at base mid rate."""
        return self.mid_rate * (1.0 - self.half_spread)

    @property
    def ask_rate(self) -> float:
        """Client buy rate (Internalizer sells EUR to client) at base mid rate."""
        return self.mid_rate * (1.0 + self.half_spread)

    def get_skewed_mid(self, mid_rate: Optional[float] = None, current_nop: float = 0.0) -> float:
        """
        Calculate skewed reference mid rate for EUR/CZK based on EUR inventory position.
        - When long EUR (NOP > 0): Skew mid downwards to attract buyers of EUR and deter sellers.
        - When short EUR (NOP < 0): Skew mid upwards to attract sellers of EUR and deter buyers.
        """
        base_mid = mid_rate if mid_rate is not None else self.mid_rate
        if self.skew_factor > 0.0 and self.hedge_limit > 0.0:
            inv_ratio = max(-1.0, min(1.0, current_nop / self.hedge_limit))
            return base_mid * (1.0 - self.skew_factor * inv_ratio)
        return base_mid

    def get_client_rate(
        self,
        side: OrderSide,
        mid_rate: Optional[float] = None,
        current_nop: float = 0.0,
    ) -> float:
        """
        Get execution rate for client on EUR/CZK based on order side and inventory skew.
        - BUY: Client buys EUR at Ask.
        - SELL: Client sells EUR at Bid.
        """
        ref_mid = self.get_skewed_mid(mid_rate=mid_rate, current_nop=current_nop)
        if side == OrderSide.BUY:
            return ref_mid * (1.0 + self.half_spread)
        return ref_mid * (1.0 - self.half_spread)

    def calculate_spread_profit(
        self,
        volume_eur: float,
        side: OrderSide = OrderSide.BUY,
        mid_rate: Optional[float] = None,
        current_nop: float = 0.0,
    ) -> float:
        """
        Calculate internalized spread profit in CZK for EUR/CZK against market mid.
        """
        base_mid = mid_rate if mid_rate is not None else self.mid_rate
        client_rate = self.get_client_rate(side=side, mid_rate=base_mid, current_nop=current_nop)

        if side == OrderSide.BUY:
            return volume_eur * (client_rate - base_mid)
        return volume_eur * (base_mid - client_rate)

    def get_pair_spread(self, pair: CurrencyPair) -> float:
        """Return configured client spread fraction for the requested currency pair."""
        if pair == CurrencyPair.EUR_USD and self.eur_usd_spread_pct is not None:
            return self.eur_usd_spread_pct
        if pair == CurrencyPair.USD_CZK and self.usd_czk_spread_pct is not None:
            return self.usd_czk_spread_pct
        return self.spread_pct

    def get_pair_mid_rate(
        self,
        pair: CurrencyPair,
        eur_czk_mid: Optional[float] = None,
        eur_usd_mid: Optional[float] = None,
    ) -> float:
        """Return unskewed mid rate for EUR/CZK, EUR/USD, or synthetic USD/CZK."""
        ez = eur_czk_mid if eur_czk_mid is not None else self.mid_rate
        eu = eur_usd_mid if eur_usd_mid is not None else self.eur_usd_mid_rate
        if pair == CurrencyPair.EUR_CZK:
            return ez
        if pair == CurrencyPair.EUR_USD:
            return eu
        # Synthetic USD/CZK = EUR/CZK / EUR/USD
        return ez / eu if eu > 0 else ez

    def get_pair_skewed_mid(
        self,
        pair: CurrencyPair,
        eur_czk_mid: Optional[float] = None,
        eur_usd_mid: Optional[float] = None,
        nop_eur: float = 0.0,
        nop_usd: float = 0.0,
    ) -> float:
        """
        Calculate skewed mid rate for a currency pair reflecting EUR and USD inventory pressure.
        """
        ez_base = eur_czk_mid if eur_czk_mid is not None else self.mid_rate
        eu_base = eur_usd_mid if eur_usd_mid is not None else self.eur_usd_mid_rate

        if pair == CurrencyPair.EUR_CZK:
            return self.get_skewed_mid(mid_rate=ez_base, current_nop=nop_eur)

        eff_usd_skew = self.usd_skew_factor if self.usd_skew_factor is not None else self.skew_factor
        eur_ratio = max(-1.0, min(1.0, nop_eur / self.hedge_limit)) if self.hedge_limit > 0 else 0.0
        usd_ratio = max(-1.0, min(1.0, nop_usd / self.usd_hedge_limit)) if self.usd_hedge_limit > 0 else 0.0

        # Long EUR pushes EUR/USD down; long USD pushes EUR/USD up (makes USD cheaper to buy)
        if pair == CurrencyPair.EUR_USD:
            net_pressure = max(-1.0, min(1.0, usd_ratio - eur_ratio))
            return eu_base * (1.0 + eff_usd_skew * net_pressure)

        # Synthetic USD/CZK = skewed(EUR/CZK) / skewed(EUR/USD)
        skewed_ez = self.get_skewed_mid(mid_rate=ez_base, current_nop=nop_eur)
        skewed_eu = eu_base * (1.0 + eff_usd_skew * usd_ratio)
        return skewed_ez / skewed_eu if skewed_eu > 0 else skewed_ez

    def get_pair_client_rate(
        self,
        pair: CurrencyPair,
        side: OrderSide,
        eur_czk_mid: Optional[float] = None,
        eur_usd_mid: Optional[float] = None,
        nop_eur: float = 0.0,
        nop_usd: float = 0.0,
    ) -> float:
        """Quote Ask (BUY base) or Bid (SELL base) for any supported currency pair."""
        if pair == CurrencyPair.EUR_CZK:
            return self.get_client_rate(side=side, mid_rate=eur_czk_mid, current_nop=nop_eur)

        ref_mid = self.get_pair_skewed_mid(
            pair=pair,
            eur_czk_mid=eur_czk_mid,
            eur_usd_mid=eur_usd_mid,
            nop_eur=nop_eur,
            nop_usd=nop_usd,
        )
        half = self.get_pair_spread(pair) / 2.0
        return ref_mid * (1.0 + half) if side == OrderSide.BUY else ref_mid * (1.0 - half)

    def calculate_pair_spread_profit_czk(
        self,
        pair: CurrencyPair,
        volume_base: float,
        side: OrderSide,
        eur_czk_mid: Optional[float] = None,
        eur_usd_mid: Optional[float] = None,
        nop_eur: float = 0.0,
        nop_usd: float = 0.0,
    ) -> float:
        """Calculate internalized spread profit converted to accounting currency (CZK)."""
        ez_base = eur_czk_mid if eur_czk_mid is not None else self.mid_rate
        eu_base = eur_usd_mid if eur_usd_mid is not None else self.eur_usd_mid_rate
        base_mid = self.get_pair_mid_rate(pair=pair, eur_czk_mid=ez_base, eur_usd_mid=eu_base)
        client_rate = self.get_pair_client_rate(
            pair=pair,
            side=side,
            eur_czk_mid=ez_base,
            eur_usd_mid=eu_base,
            nop_eur=nop_eur,
            nop_usd=nop_usd,
        )

        quote_profit = (
            volume_base * (client_rate - base_mid)
            if side == OrderSide.BUY
            else volume_base * (base_mid - client_rate)
        )
        if pair in (CurrencyPair.EUR_CZK, CurrencyPair.USD_CZK):
            return quote_profit
        # Pair is EUR/USD -> profit is denominated in USD, convert to CZK via USD/CZK
        usd_czk_mid = ez_base / eu_base if eu_base > 0 else ez_base
        return quote_profit * usd_czk_mid


@dataclass
class InventorySkewPricingModel(PricingModel):
    """Convenience subclass with active inventory skewing defaults."""
    skew_factor: float = 0.0005  # 5 bps max skew
    hedge_limit: float = 25_000.0
