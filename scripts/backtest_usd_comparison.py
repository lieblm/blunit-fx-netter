"""
Compare multi-currency USD extension architectures on real historical 2025 data
and 2020-2025 (6-year period) using aligned EUR/CZK and EUR/USD candles.

Compares:
1. EUR Hub Strategy: Client trades across EUR/CZK (60%), EUR/USD (25%), USD/CZK (15%).
   USD risk hedges exclusively via liquid EUR/USD (0.2 bps ext spread) into EUR hub.
2. Direct USD/CZK Baseline: Same client mix, but USD hedges directly via wider USD/CZK (5.0 bps ext spread).
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from blunit_fx.models import CurrencyPair
from blunit_fx.pricing import PricingModel
from blunit_fx.engine import NetterEngine
from blunit_fx.simulator import SimulationRunner
from blunit_fx.data_loader import load_aligned_market_data

EURCZK_FILE = Path("fxdata/eurczk-h4-bid-2017-01-02-2026-10-15.csv")
EURUSD_FILE = Path("fxdata/eurusd-h4-bid-2000-01-03-2026-10-15.csv")

PAIR_MIX = {
    CurrencyPair.EUR_CZK: 0.60,
    CurrencyPair.EUR_USD: 0.25,
    CurrencyPair.USD_CZK: 0.15,
}


def run_strategy(start_yr: int, end_yr: int, via_hub: bool, sparse: bool = False):
    start_dt = datetime(start_yr, 1, 1, tzinfo=timezone.utc)
    end_dt = datetime(end_yr, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    aligned = load_aligned_market_data(EURCZK_FILE, EURUSD_FILE, start_dt, end_dt)
    ez_candles = [ez for ez, _ in aligned]
    eu_candles = [eu for _, eu in aligned]

    pricing = PricingModel(
        mid_rate=ez_candles[0].mid_price,
        eur_usd_mid_rate=eu_candles[0].mid_price,
        spread_pct=0.004,
        skew_factor=0.0005,
        hedge_limit=25_000.0,
        usd_hedge_limit=15_000.0,
    )
    engine = NetterEngine(
        pricing_model=pricing,
        hedge_limit=25_000.0,
        hedge_target_ratio=0.5,
        enable_opportunistic_hedge=True,
        opportunistic_threshold=17_500.0,
        timing_window=20,
        timing_k=0.75,
        max_holding_hours=48.0 if sparse else None,
        enable_time_decay=sparse,
        enable_weekend_flattening=sparse,
        usd_hedge_limit=15_000.0,
        usd_hedge_target_ratio=0.0,
        usd_opportunistic_threshold=5_000.0,
        usd_timing_k=0.5,
        usd_max_holding_hours=24.0,
        usd_large_order_threshold=10_000.0,
        hedge_usd_via_eur_usd=via_hub,
        eur_czk_ext_spread_bps=3.0,
        eur_usd_ext_spread_bps=0.2,
        usd_czk_ext_spread_bps=5.0,
    )
    runner = SimulationRunner(engine=engine)
    orders_per_candle = 1.0 / 12.0 if sparse else 1.0
    summary = runner.run_historical(
        candles=ez_candles,
        eur_usd_candles=eu_candles,
        orders_per_candle=orders_per_candle,
        pair_weights=PAIR_MIX,
        seed=42,
    )
    return summary


def print_row(label: str, s: dict):
    print(
        f"{label:<36} | Orders: {s['total_orders']:5d} | "
        f"Intern: {s['internalization_rate_pct']:5.2f}% | "
        f"Hedges (EUR/USD | EUR/CZK | USD/CZK): {s['eur_usd_hedge_count']:3d} | {s['eur_czk_hedge_count']:3d} | {s['usd_czk_hedge_count']:3d} | "
        f"Ext Cost: {s['total_hedge_cost_czk']:8,.0f} CZK | "
        f"Spread: {s['accumulated_spread_czk']:9,.0f} CZK | "
        f"Net PnL: {s['total_pnl_czk']:+10,.0f} CZK"
    )


if __name__ == "__main__":
    print("=== 2025 High-Frequency Multi-Currency Comparison ===")
    print_row("1. EUR Hub (via EUR/USD 0.2 bps)", run_strategy(2025, 2025, via_hub=True, sparse=False))
    print_row("2. Direct USD/CZK (5.0 bps)", run_strategy(2025, 2025, via_hub=False, sparse=False))

    print("\n=== 2025 Sparse Corporate Flow Comparison (1 order / 2 days) ===")
    print_row("1. EUR Hub (Sparse + 24h USD)", run_strategy(2025, 2025, via_hub=True, sparse=True))
    print_row("2. Direct USD/CZK (Sparse)", run_strategy(2025, 2025, via_hub=False, sparse=True))

    print("\n=== 2020-2025 (6 Years) Multi-Currency Comparison ===")
    print_row("1. EUR Hub (2020-2025)", run_strategy(2020, 2025, via_hub=True, sparse=False))
    print_row("2. Direct USD/CZK (2020-2025)", run_strategy(2020, 2025, via_hub=False, sparse=False))
