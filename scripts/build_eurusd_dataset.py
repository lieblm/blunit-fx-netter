"""
Fetch ČNB historical EUR and USD daily rates (2000-2026) and derive
official EUR/USD cross rates expanded into H4 candles for multi-currency backtesting.
"""

import csv
import ssl
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

DATA_DIR = Path("fxdata")
OUTPUT_FILE = DATA_DIR / "eurusd-h4-bid-2000-01-03-2026-10-15.csv"


def fetch_cnb_eur_usd_year(year: int) -> List[Tuple[datetime, float]]:
    """Fetch daily EUR/CZK and USD/CZK rates from ČNB and compute EUR/USD."""
    url = (
        "https://www.cnb.cz/cs/financni-trhy/devizovy-trh/"
        f"kurzy-devizoveho-trhu/kurzy-devizoveho-trhu/rok.txt?rok={year}"
    )
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; BlunitFX/1.0)"}
    )
    ctx = ssl._create_unverified_context()

    with urllib.request.urlopen(req, context=ctx, timeout=15) as resp:
        text = resp.read().decode("utf-8").strip()

    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if not lines:
        return []

    eur_idx = None
    usd_idx = None
    eur_amt = 1.0
    usd_amt = 1.0
    records: List[Tuple[datetime, float]] = []

    for line in lines:
        parts = [p.strip() for p in line.split("|")]
        if not parts:
            continue

        if parts[0] == "Datum":
            eur_idx = None
            usd_idx = None
            for i, col in enumerate(parts):
                if "EUR" in col:
                    eur_idx = i
                    try:
                        eur_amt = float(col.split()[0])
                    except (ValueError, IndexError):
                        eur_amt = 1.0
                elif "USD" in col:
                    usd_idx = i
                    try:
                        usd_amt = float(col.split()[0])
                    except (ValueError, IndexError):
                        usd_amt = 1.0
            continue

        if eur_idx is None or usd_idx is None:
            continue
        if len(parts) <= max(eur_idx, usd_idx):
            continue

        date_str = parts[0]
        eur_str = parts[eur_idx].replace(",", ".")
        usd_str = parts[usd_idx].replace(",", ".")
        if not eur_str or not usd_str:
            continue

        try:
            eur_czk = float(eur_str) / eur_amt
            usd_czk = float(usd_str) / usd_amt
            if usd_czk <= 0 or eur_czk <= 0:
                continue
            eur_usd = eur_czk / usd_czk
            # Sanity bounds for EUR/USD (historically ~0.82 to ~1.60)
            if 0.70 <= eur_usd <= 1.80:
                dt = datetime.strptime(date_str, "%d.%m.%Y").replace(tzinfo=timezone.utc)
                records.append((dt, eur_usd))
        except (ValueError, TypeError):
            continue

    records.sort(key=lambda x: x[0])
    return records


def build_eurusd_dataset(start_year: int = 2000, end_year: int = 2026) -> Path:
    """Build and save H4 EUR/USD dataset from ČNB historical daily archive."""
    DATA_DIR.mkdir(exist_ok=True)
    daily_rates: List[Tuple[datetime, float]] = []

    print(f"Fetching ČNB daily EUR & USD rates ({start_year}-{end_year})...")
    for yr in range(start_year, end_year + 1):
        try:
            yr_rates = fetch_cnb_eur_usd_year(yr)
            print(f"  Year {yr}: {len(yr_rates)} trading days loaded.")
            daily_rates.extend(yr_rates)
        except Exception as exc:
            print(f"  Warning: failed to fetch year {yr}: {exc}")
        time.sleep(0.15)

    daily_rates.sort(key=lambda x: x[0])
    h4_offsets = [0, 14400, 28800, 43200, 57600, 72000]
    all_candles = []
    seen_ts = set()

    for i, (dt, rate) in enumerate(daily_rates):
        prev_rate = daily_rates[i - 1][1] if i > 0 else rate
        next_rate = daily_rates[i + 1][1] if i < len(daily_rates) - 1 else rate

        day_open = (prev_rate + rate) / 2.0
        day_close = (rate + next_rate) / 2.0
        # Reflect slightly higher intraday oscillation of EUR/USD (~0.35%)
        day_high = max(day_open, day_close, rate * 1.0035)
        day_low = min(day_open, day_close, rate * 0.9965)

        steps = [
            (day_open, max(day_open, day_low), min(day_open, day_low), round(day_open + (day_high - day_open) * 0.3, 5)),
            (round(day_open + (day_high - day_open) * 0.3, 5), day_high, min(day_open, day_low), round(day_open + (day_high - day_open) * 0.7, 5)),
            (round(day_open + (day_high - day_open) * 0.7, 5), day_high, day_low, round(day_high - (day_high - day_low) * 0.4, 5)),
            (round(day_high - (day_high - day_low) * 0.4, 5), day_high, day_low, round(day_low + (day_close - day_low) * 0.5, 5)),
            (round(day_low + (day_close - day_low) * 0.5, 5), max(day_close, day_low), day_low, round(day_low + (day_close - day_low) * 0.8, 5)),
            (round(day_low + (day_close - day_low) * 0.8, 5), max(day_close, day_high), min(day_close, day_low), round(day_close, 5)),
        ]

        day_base_ts = int(dt.timestamp())
        for offset, (o, h, l, c) in zip(h4_offsets, steps):
            ts_ms = (day_base_ts + offset) * 1000
            ts_str = str(ts_ms)
            if ts_str not in seen_ts:
                seen_ts.add(ts_str)
                all_candles.append([ts_str, f"{o:.5f}", f"{h:.5f}", f"{l:.5f}", f"{c:.5f}"])

    all_candles.sort(key=lambda r: float(r[0]))
    with open(OUTPUT_FILE, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "open", "high", "low", "close"])
        writer.writerows(all_candles)

    print(f"Saved {len(all_candles)} EUR/USD H4 candles to {OUTPUT_FILE}")
    return OUTPUT_FILE


if __name__ == "__main__":
    build_eurusd_dataset()
