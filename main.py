#!/usr/bin/env python3
"""
Blunit FX Netter - Main Execution Script.

Runs simulation of EUR/CZK netting engine with real market rates
from historical data, start/end date range, auto-hedging, and CSV export.

Usage:
    python3 main.py --start-date 2023-01-01 --end-date 2023-12-31
    python3 main.py --print-csv --csv-limit 30
    python3 main.py --export-csv fxdata/my_results.csv
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Ensure src is on Python path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from blunit_fx.models import CurrencyPair
from blunit_fx.pricing import PricingModel
from blunit_fx.engine import NetterEngine
from blunit_fx.simulator import OrderGenerator, SimulationRunner
from blunit_fx.data_loader import load_market_data, load_aligned_market_data


def parse_date(date_str: Optional[str]) -> Optional[datetime]:
    """Parse date from CLI string into UTC datetime."""
    if not date_str:
        return None
    date_str = date_str.strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y.%m.%d",
        "%d.%m.%Y",
    ):
        try:
            return datetime.strptime(date_str, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(date_str).replace(tzinfo=timezone.utc)
    except Exception as exc:
        raise ValueError(
            f"Invalid date format: '{date_str}'. Expected YYYY-MM-DD or YYYY-MM-DD HH:MM:SS."
        ) from exc


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Blunit FX Netter - Backtest & Simulation on Real FX Data",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument(
        "--data-file",
        type=str,
        default="fxdata/eurczk-h4-bid-2017-01-02-2026-10-15.csv",
        help="Path to real historical FX market quotes CSV file",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=None,
        help="Počátek testu / Start date filter (e.g. 2023-01-01 or 2024-01-01 00:00:00)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="Konec testu / End date filter (e.g. 2023-12-31)",
    )
    parser.add_argument(
        "--orders-per-candle",
        type=int,
        default=1,
        help="Number of client orders generated per market candle interval",
    )
    parser.add_argument(
        "--spread",
        type=float,
        default=0.004,
        help="Full client spread percentage (0.004 = 0.40%%, half-spread = 0.20%%)",
    )
    parser.add_argument(
        "--hedge-limit",
        type=float,
        default=25_000.0,
        help="Net Open Position (NOP) threshold in EUR that triggers auto-hedging",
    )
    parser.add_argument(
        "--hedge-target-ratio",
        type=float,
        default=0.5,
        help="Target buffer ratio to retain after hedge (0.0 = full reset to 0, 0.5 = partial hedge to 50%%)",
    )
    parser.add_argument(
        "--skew-factor",
        type=float,
        default=0.0005,
        help="Inventory skew intensity (0.0005 = 5 bps max skew for price shade)",
    )
    parser.add_argument(
        "--opportunistic-hedge",
        action="store_true",
        help="Enable opportunistic market-timed hedging before reaching hard limit",
    )
    parser.add_argument(
        "--opportunistic-threshold",
        type=float,
        default=17_500.0,
        help="Minimum NOP magnitude in EUR to qualify for opportunistic timing",
    )
    parser.add_argument(
        "--timing-window",
        type=int,
        default=20,
        help="Rolling window of market rates for timing calculation",
    )
    parser.add_argument(
        "--timing-k",
        type=float,
        default=0.75,
        help="Standard deviation multiplier for timing trigger",
    )
    parser.add_argument(
        "--max-holding-hours",
        type=float,
        default=None,
        help="Maximum hours to hold an unbalanced position before triggering Time-Stop hedge",
    )
    parser.add_argument(
        "--time-decay",
        action="store_true",
        help="Enable dynamic decay of opportunistic threshold and k-factor over holding duration",
    )
    parser.add_argument(
        "--weekend-flatten",
        action="store_true",
        help="Enable flattening of position on Friday before market close (16:00 UTC)",
    )
    parser.add_argument(
        "--weekend-flatten-threshold",
        type=float,
        default=5_000.0,
        help="Target maximum NOP in EUR allowed over the weekend",
    )
    parser.add_argument(
        "--large-order-threshold",
        type=float,
        default=None,
        help="Order volume threshold in EUR to trigger block order pass-through splitting",
    )
    parser.add_argument(
        "--enable-usd",
        action="store_true",
        help="Enable 3-currency mode (EUR/CZK, EUR/USD, USD/CZK) using EUR Hub + EUR/USD hedging",
    )
    parser.add_argument(
        "--eurusd-file",
        type=str,
        default="fxdata/eurusd-h4-bid-2000-01-03-2026-10-15.csv",
        help="Path to historical EUR/USD candles CSV file (used when --enable-usd is active)",
    )
    parser.add_argument(
        "--usd-hedge-limit",
        type=float,
        default=15_000.0,
        help="USD NOP limit triggering EUR/USD hub sweep",
    )
    parser.add_argument(
        "--export-csv",
        type=str,
        default="fxdata/simulation_results.csv",
        help="Path to save individual trades, balances, and running PnL in CSV format",
    )
    parser.add_argument(
        "--print-csv",
        action="store_true",
        help="Print CSV output of trades, balances, and running PnL to stdout",
    )
    parser.add_argument(
        "--csv-limit",
        type=int,
        default=None,
        help="Limit number of CSV rows printed to console when --print-csv is used",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducible order stream generation",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Print order-by-order execution log and hedge events",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    start_dt = parse_date(args.start_date)
    end_dt = parse_date(args.end_date)

    data_path = Path(args.data_file)

    # 1. Load real historical data if available
    if data_path.exists() and data_path.stat().st_size > 0:
        eur_usd_candles = None
        pair_weights = None
        if args.enable_usd and Path(args.eurusd_file).exists():
            aligned = load_aligned_market_data(
                eur_czk_path=data_path,
                eur_usd_path=args.eurusd_file,
                start_date=start_dt,
                end_date=end_dt,
            )
            candles = [ez for ez, _ in aligned]
            eur_usd_candles = [eu for _, eu in aligned]
            pair_weights = {
                CurrencyPair.EUR_CZK: 0.60,
                CurrencyPair.EUR_USD: 0.25,
                CurrencyPair.USD_CZK: 0.15,
            }
        else:
            candles = load_market_data(
                filepath=data_path,
                start_date=start_dt,
                end_date=end_dt,
            )

        if not candles:
            print(f"Error: No candles found in {data_path} for date range {args.start_date} -> {args.end_date}")
            sys.exit(1)

        initial_mid = candles[0].mid_price
        initial_eur_usd = eur_usd_candles[0].mid_price if eur_usd_candles else 1.08
        pricing = PricingModel(
            mid_rate=initial_mid,
            eur_usd_mid_rate=initial_eur_usd,
            spread_pct=args.spread,
            skew_factor=args.skew_factor,
            hedge_limit=args.hedge_limit,
            usd_hedge_limit=args.usd_hedge_limit,
        )
        engine = NetterEngine(
            pricing_model=pricing,
            hedge_limit=args.hedge_limit,
            hedge_target_ratio=args.hedge_target_ratio,
            enable_opportunistic_hedge=args.opportunistic_hedge,
            opportunistic_threshold=args.opportunistic_threshold,
            timing_window=args.timing_window,
            timing_k=args.timing_k,
            max_holding_hours=args.max_holding_hours,
            enable_time_decay=args.time_decay,
            enable_weekend_flattening=args.weekend_flatten,
            weekend_flatten_hour=16,
            weekend_flatten_threshold=args.weekend_flatten_threshold,
            large_order_threshold=args.large_order_threshold,
            usd_hedge_limit=args.usd_hedge_limit,
        )
        runner = SimulationRunner(engine=engine)

        summary = runner.run_historical(
            candles=candles,
            orders_per_candle=args.orders_per_candle,
            seed=args.seed,
            verbose=args.verbose,
            eur_usd_candles=eur_usd_candles,
            pair_weights=pair_weights,
        )
    else:
        # Fallback to synthetic mode if CSV not provided
        pricing = PricingModel(
            mid_rate=24.50,
            spread_pct=args.spread,
            skew_factor=args.skew_factor,
            hedge_limit=args.hedge_limit,
        )
        engine = NetterEngine(
            pricing_model=pricing,
            hedge_limit=args.hedge_limit,
            hedge_target_ratio=args.hedge_target_ratio,
            enable_opportunistic_hedge=args.opportunistic_hedge,
            opportunistic_threshold=args.opportunistic_threshold,
            timing_window=args.timing_window,
            timing_k=args.timing_k,
            max_holding_hours=args.max_holding_hours,
            enable_time_decay=args.time_decay,
            enable_weekend_flattening=args.weekend_flatten,
            weekend_flatten_hour=16,
            weekend_flatten_threshold=args.weekend_flatten_threshold,
            large_order_threshold=args.large_order_threshold,
        )
        generator = OrderGenerator(seed=args.seed)
        runner = SimulationRunner(engine=engine)

        orders = generator.generate_orders(count=100)
        summary = runner.run(orders=orders, verbose=args.verbose)


    # 2. Export trades, balances, and running PnL to CSV
    if args.export_csv:
        export_path = runner.export_csv(args.export_csv)
        summary["exported_csv_path"] = str(export_path)

    # 3. Print report to console
    runner.print_report(summary)

    # 4. If requested or as primary presentation, output CSV to console
    if args.print_csv:
        print("\n" + "=" * 72)
        print("          INDIVIDUAL TRADES, BALANCES & RUNNING PNL (CSV)")
        print("=" * 72)
        runner.print_csv(max_rows=args.csv_limit)
        print("=" * 72 + "\n")

    if "exported_csv_path" in summary:
        print(f"Full CSV results saved to: {summary['exported_csv_path']}")


if __name__ == "__main__":
    main()
