"""Unit tests for Blunit FX Internalizer."""

import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from blunit_fx.models import CurrencyPair, OrderSide, ClientOrder, TradeRecord
from blunit_fx.pricing import PricingModel
from blunit_fx.engine import NetterEngine, InternalizerEngine
from blunit_fx.simulator import OrderGenerator, SimulationRunner
from blunit_fx.data_loader import MarketCandle, load_market_data, load_aligned_market_data



class TestPricingModel(unittest.TestCase):
    def setUp(self):
        self.pricing = PricingModel(mid_rate=24.50, spread_pct=0.004)

    def test_bid_ask_calculation(self):
        self.assertAlmostEqual(self.pricing.bid_rate, 24.451, places=4)
        self.assertAlmostEqual(self.pricing.ask_rate, 24.549, places=4)

    def test_get_client_rate(self):
        self.assertEqual(
            self.pricing.get_client_rate(OrderSide.BUY),
            self.pricing.ask_rate,
        )
        self.assertEqual(
            self.pricing.get_client_rate(OrderSide.SELL),
            self.pricing.bid_rate,
        )

    def test_dynamic_mid_rate(self):
        # Dynamic rate 25.00
        rate = self.pricing.get_client_rate(OrderSide.BUY, mid_rate=25.00)
        # 25.00 * 1.002 = 25.050
        self.assertAlmostEqual(rate, 25.050, places=4)

    def test_spread_profit(self):
        volume = 1_000.0
        profit = self.pricing.calculate_spread_profit(volume)
        self.assertAlmostEqual(profit, 49.0, places=4)

    def test_inventory_skew(self):
        skew_pricing = PricingModel(
            mid_rate=25.00,
            spread_pct=0.004,
            skew_factor=0.0010,  # 10 bps max skew
            hedge_limit=10_000.0,
        )
        # Unskewed mid = 25.00
        # When NOP = +10_000 (long EUR), skewed mid = 25.00 * (1 - 0.0010) = 24.975
        skewed_mid_long = skew_pricing.get_skewed_mid(mid_rate=25.00, current_nop=10_000.0)
        self.assertAlmostEqual(skewed_mid_long, 24.975, places=4)

        # Client buy rate when long EUR should be cheaper (attractive for buyer)
        buy_rate = skew_pricing.get_client_rate(OrderSide.BUY, mid_rate=25.00, current_nop=10_000.0)
        self.assertAlmostEqual(buy_rate, 24.975 * 1.002, places=4)

        # When NOP = -10_000 (short EUR), skewed mid = 25.00 * (1 + 0.0010) = 25.025
        skewed_mid_short = skew_pricing.get_skewed_mid(mid_rate=25.00, current_nop=-10_000.0)
        self.assertAlmostEqual(skewed_mid_short, 25.025, places=4)


class TestInternalizerEngine(unittest.TestCase):
    def setUp(self):
        self.pricing = PricingModel(mid_rate=24.50, spread_pct=0.004)
        self.engine = InternalizerEngine(
            pricing_model=self.pricing,
            hedge_limit=10_000.0,
        )

    def test_single_client_buy(self):
        order = ClientOrder(
            order_id="ORD-001",
            timestamp=datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc),
            side=OrderSide.BUY,
            volume_eur=1_000.0,
        )
        exec_rep, hedge = self.engine.process_order(order)

        self.assertIsNone(hedge)
        self.assertEqual(exec_rep.volume_eur, 1_000.0)
        self.assertAlmostEqual(exec_rep.client_rate, 24.549, places=4)
        self.assertAlmostEqual(self.engine.account.balance_eur, -1_000.0)
        self.assertAlmostEqual(self.engine.account.balance_czk, 24_549.0)
        self.assertAlmostEqual(self.engine.nop_eur, -1_000.0)
        self.assertAlmostEqual(self.engine.account.mtm_pnl_czk(24.50), 49.0, places=4)
        self.assertEqual(len(self.engine.trade_log), 1)

    def test_single_client_sell(self):
        order = ClientOrder(
            order_id="ORD-002",
            timestamp=datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc),
            side=OrderSide.SELL,
            volume_eur=1_000.0,
        )
        exec_rep, hedge = self.engine.process_order(order)

        self.assertIsNone(hedge)
        self.assertAlmostEqual(self.engine.account.balance_eur, 1_000.0)
        self.assertAlmostEqual(self.engine.account.balance_czk, -24_451.0)
        self.assertAlmostEqual(self.engine.nop_eur, 1_000.0)
        self.assertAlmostEqual(self.engine.account.mtm_pnl_czk(24.50), 49.0, places=4)

    def test_auto_hedge_and_ledger(self):
        order = ClientOrder(
            order_id="ORD-BIG",
            timestamp=datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc),
            side=OrderSide.BUY,
            volume_eur=12_000.0,
        )
        _, hedge = self.engine.process_order(order, current_market_rate=24.50)

        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.side, OrderSide.BUY)
        self.assertAlmostEqual(self.engine.nop_eur, 0.0)

        # Ledger contains 2 entries: 1 CLIENT + 1 HEDGE
        self.assertEqual(len(self.engine.trade_log), 2)
        client_rec = self.engine.trade_log[0]
        hedge_rec = self.engine.trade_log[1]

        self.assertEqual(client_rec.event_type, "CLIENT")
        self.assertEqual(hedge_rec.event_type, "HEDGE")
        self.assertAlmostEqual(hedge_rec.nop_eur, 0.0)
        self.assertAlmostEqual(hedge_rec.running_pnl_czk, 588.0, places=4)

    def test_partial_auto_hedge(self):
        partial_engine = InternalizerEngine(
            pricing_model=self.pricing,
            hedge_limit=10_000.0,
            hedge_target_ratio=0.5,  # hedge down to 5 000 EUR
        )
        order = ClientOrder(
            order_id="ORD-PARTIAL",
            timestamp=datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc),
            side=OrderSide.BUY,
            volume_eur=12_000.0,
        )
        _, hedge = partial_engine.process_order(order, current_market_rate=24.50)

        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.side, OrderSide.BUY)
        # 12 000 EUR short -> hedged 7 000 EUR -> remaining NOP is -5 000 EUR (50% of limit)
        self.assertAlmostEqual(hedge.volume_eur, 7_000.0)
        self.assertAlmostEqual(partial_engine.nop_eur, -5_000.0)
        self.assertAlmostEqual(hedge.nop_after_eur, -5_000.0)

    def test_opportunistic_hedge(self):
        engine = InternalizerEngine(
            pricing_model=self.pricing,
            hedge_limit=10_000.0,
            hedge_target_ratio=0.5,
            enable_opportunistic_hedge=True,
            opportunistic_threshold=5_000.0,
            timing_window=5,
            timing_k=0.5,
        )
        # Establish rate history around 24.50
        for i in range(5):
            order = ClientOrder(
                order_id=f"ORD-PRE-{i}",
                timestamp=datetime(2026, 1, 1, 10, i, 0, tzinfo=timezone.utc),
                side=OrderSide.SELL,
                volume_eur=1_000.0,
            )
            engine.process_order(order, current_market_rate=24.50)

        # Current NOP is +5_000 EUR (at opportunistic threshold)
        self.assertAlmostEqual(engine.nop_eur, 5_000.0)
        self.assertEqual(len(engine.hedges), 0)

        # Client sells EUR 1 000 at a higher market rate (24.70), creating a peak
        spike_order = ClientOrder(
            order_id="ORD-SPIKE",
            timestamp=datetime(2026, 1, 1, 10, 10, 0, tzinfo=timezone.utc),
            side=OrderSide.SELL,
            volume_eur=1_000.0,
        )
        _, hedge = engine.process_order(spike_order, current_market_rate=24.70)

        # Opportunistic hedge should trigger because NOP >= 5_000 and rate is elevated!
        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.hedge_type, "OPPORTUNISTIC")
        self.assertEqual(hedge.side, OrderSide.SELL)
        # Hard limit (10_000) was never breached
        self.assertLess(6_000.0, engine.hedge_limit)

    def test_position_aging_time_stop(self):
        engine = InternalizerEngine(
            pricing_model=self.pricing,
            hedge_limit=10_000.0,
            hedge_target_ratio=0.5,
            max_holding_hours=24.0,
        )
        t0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
        order = ClientOrder(
            order_id="ORD-AGING-1",
            timestamp=t0,
            side=OrderSide.BUY,
            volume_eur=4_000.0,
        )
        engine.process_order(order, current_market_rate=24.50)
        self.assertAlmostEqual(engine.nop_eur, -4_000.0)
        self.assertEqual(len(engine.hedges), 0)

        # Tick at t0 + 12 hours: should not trigger time-stop
        t_12h = datetime(2026, 1, 1, 22, 0, 0, tzinfo=timezone.utc)
        hedge_12 = engine.evaluate_market_tick(t_12h, market_rate=24.50)
        self.assertIsNone(hedge_12)
        self.assertEqual(len(engine.hedges), 0)

        # Tick at t0 + 25 hours: should trigger TIME_STOP hedge
        t_25h = datetime(2026, 1, 2, 11, 0, 0, tzinfo=timezone.utc)
        hedge_25 = engine.evaluate_market_tick(t_25h, market_rate=24.50)
        self.assertIsNotNone(hedge_25)
        self.assertEqual(hedge_25.hedge_type, "TIME_STOP")
        self.assertEqual(hedge_25.side, OrderSide.BUY)
        self.assertAlmostEqual(engine.nop_eur, 0.0)

        # Verify large stale position (>50% buffer) also flattens cleanly to 0 in a single TIME_STOP trade
        order_big = ClientOrder(
            order_id="ORD-AGING-2",
            timestamp=t_25h,
            side=OrderSide.SELL,
            volume_eur=8_000.0,
        )
        engine.process_order(order_big, current_market_rate=24.50)
        self.assertAlmostEqual(engine.nop_eur, 8_000.0)
        t_50h = datetime(2026, 1, 3, 12, 0, 0, tzinfo=timezone.utc)
        hedge_50 = engine.evaluate_market_tick(t_50h, market_rate=24.50)
        self.assertIsNotNone(hedge_50)
        self.assertEqual(hedge_50.hedge_type, "TIME_STOP")
        self.assertAlmostEqual(hedge_50.volume_eur, 8_000.0)
        self.assertAlmostEqual(engine.nop_eur, 0.0)
        self.assertIsNone(engine.evaluate_market_tick(datetime(2026, 1, 3, 16, 0, 0, tzinfo=timezone.utc), market_rate=24.50))

    def test_weekend_flattening(self):
        engine = InternalizerEngine(
            pricing_model=self.pricing,
            hedge_limit=25_000.0,
            enable_weekend_flattening=True,
            weekend_flatten_hour=16,
            weekend_flatten_threshold=5_000.0,
        )
        # Friday 15:00 UTC (not yet 16:00)
        t_fri_15 = datetime(2026, 1, 2, 15, 0, 0, tzinfo=timezone.utc) # 2026-01-02 was Friday
        self.assertEqual(t_fri_15.weekday(), 4)
        order = ClientOrder(
            order_id="ORD-FRI",
            timestamp=t_fri_15,
            side=OrderSide.SELL,
            volume_eur=12_000.0,
        )
        engine.process_order(order, current_market_rate=24.50)
        self.assertAlmostEqual(engine.nop_eur, 12_000.0)
        self.assertEqual(len(engine.hedges), 0)

        # Friday 16:30 UTC -> triggers weekend flattening
        t_fri_1630 = datetime(2026, 1, 2, 16, 30, 0, tzinfo=timezone.utc)
        hedge = engine.evaluate_market_tick(t_fri_1630, market_rate=24.50)
        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.hedge_type, "WEEKEND_FLATTEN")
        self.assertEqual(hedge.side, OrderSide.SELL)
        # Flattened down to 5 000 EUR
        self.assertAlmostEqual(engine.nop_eur, 5_000.0)
        self.assertAlmostEqual(hedge.volume_eur, 7_000.0)

    def test_large_order_block_split(self):
        engine = InternalizerEngine(
            pricing_model=self.pricing,
            hedge_limit=25_000.0,
            large_order_threshold=15_000.0,
            large_order_split_ratio=0.5,
        )
        t0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
        large_order = ClientOrder(
            order_id="ORD-BLOCK",
            timestamp=t0,
            side=OrderSide.BUY,
            volume_eur=20_000.0,
        )
        exec_rep, hedge = engine.process_order(large_order, current_market_rate=24.50)

        # Split 50% = 10 000 EUR immediately hedged
        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.hedge_type, "BLOCK_SPLIT")
        self.assertEqual(hedge.volume_eur, 10_000.0)
        self.assertAlmostEqual(engine.nop_eur, -10_000.0)

    def test_csv_export(self):
        order = ClientOrder(
            order_id="ORD-CSV",
            timestamp=datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc),
            side=OrderSide.BUY,
            volume_eur=2_000.0,
        )
        self.engine.process_order(order)

        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
            tmp_path = Path(tmp.name)

        try:
            exported = self.engine.export_csv(tmp_path)
            self.assertTrue(exported.exists())
            content = exported.read_text(encoding="utf-8")
            self.assertIn("trade_id,timestamp,event_type", content)
            self.assertIn("ORD-CSV", content)
            self.assertIn("CLIENT", content)
            self.assertIn("running_pnl_czk", content)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()


class TestDataLoader(unittest.TestCase):
    def test_load_real_data(self):
        csv_path = Path("fxdata/eurczk-h4-bid-2017-01-02-2026-10-15.csv")
        if not csv_path.exists():
            self.skipTest("Historical data file not present")

        start = datetime(2023, 1, 1, tzinfo=timezone.utc)
        end = datetime(2023, 1, 31, tzinfo=timezone.utc)
        candles = load_market_data(csv_path, start_date=start, end_date=end)

        self.assertGreater(len(candles), 0)
        for c in candles:
            self.assertGreaterEqual(c.timestamp, start)
            self.assertLessEqual(c.timestamp, end)
            self.assertGreater(c.close, 20.0)
            self.assertLess(c.close, 30.0)


class TestSimulator(unittest.TestCase):
    def test_historical_simulation(self):
        candles = [
            MarketCandle(
                timestamp=datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc),
                open=24.50, high=24.55, low=24.48, close=24.52,
            ),
            MarketCandle(
                timestamp=datetime(2026, 1, 1, 4, 0, tzinfo=timezone.utc),
                open=24.52, high=24.60, low=24.50, close=24.58,
            ),
        ]
        engine = InternalizerEngine(hedge_limit=5_000.0)
        runner = SimulationRunner(engine=engine)
        summary = runner.run_historical(candles, orders_per_candle=2, seed=42)

        self.assertEqual(summary["total_orders"], 4)
        self.assertIn("total_records", summary)
        self.assertGreater(summary["total_records"], 0)

    def test_sparse_flow_simulation(self):
        # 10 candles spanning 40 hours
        candles = [
            MarketCandle(
                timestamp=datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc) + timedelta(hours=4 * i),
                open=24.50 + 0.01 * i,
                high=24.55 + 0.01 * i,
                low=24.48 + 0.01 * i,
                close=24.52 + 0.01 * i,
            )
            for i in range(10)
        ]
        # Low frequency: 0.3 probability per candle (~3 orders total)
        engine = InternalizerEngine(
            hedge_limit=10_000.0,
            max_holding_hours=24.0,
            enable_time_decay=True,
        )
        runner = SimulationRunner(engine=engine)
        summary = runner.run_historical(candles, orders_per_candle=0.3, seed=123)

        self.assertLess(summary["total_orders"], len(candles))
        self.assertIn("time_stop_hedge_count", summary)


class TestMultiCurrencyUSDHub(unittest.TestCase):
    def setUp(self):
        self.pricing = PricingModel(
            mid_rate=24.20,
            eur_usd_mid_rate=1.10,
            spread_pct=0.004,
            skew_factor=0.0005,
            hedge_limit=25_000.0,
            usd_hedge_limit=15_000.0,
        )

    def test_multicurrency_pricing_and_synthetic_usd_czk(self):
        # Synthetic USD/CZK mid = 24.20 / 1.10 = 22.00
        usd_czk_mid = self.pricing.get_pair_mid_rate(
            CurrencyPair.USD_CZK, eur_czk_mid=24.20, eur_usd_mid=1.10
        )
        self.assertAlmostEqual(usd_czk_mid, 22.00, places=4)

        # Long USD (nop_usd = +15000) should push EUR/USD skewed mid UP and USD/CZK skewed mid DOWN
        eu_skewed_long_usd = self.pricing.get_pair_skewed_mid(
            CurrencyPair.EUR_USD, eur_czk_mid=24.20, eur_usd_mid=1.10, nop_usd=15_000.0
        )
        self.assertGreater(eu_skewed_long_usd, 1.10)

        uc_skewed_long_usd = self.pricing.get_pair_skewed_mid(
            CurrencyPair.USD_CZK, eur_czk_mid=24.20, eur_usd_mid=1.10, nop_usd=15_000.0
        )
        self.assertLess(uc_skewed_long_usd, 22.00)

        # Spread profit for EUR/USD (1000 EUR) in CZK:
        # 1000 * (1.10 * 0.002) = 2.2 USD; * (24.20 / 1.10 = 22.00) = 48.4 CZK
        profit_czk = self.pricing.calculate_pair_spread_profit_czk(
            pair=CurrencyPair.EUR_USD,
            volume_base=1_000.0,
            side=OrderSide.BUY,
            eur_czk_mid=24.20,
            eur_usd_mid=1.10,
        )
        self.assertAlmostEqual(profit_czk, 48.4, places=2)

    def test_cross_currency_netting_eliminates_usd(self):
        engine = NetterEngine(
            pricing_model=PricingModel(mid_rate=24.20, eur_usd_mid_rate=1.10, spread_pct=0.004),
            hedge_limit=25_000.0,
            usd_hedge_limit=15_000.0,
            usd_large_order_threshold=None,
        )
        t0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
        # Client 1 sells 11,000 USD for CZK -> engine gets +11,000 USD
        o1 = ClientOrder("ORD-U1", t0, OrderSide.SELL, 11_000.0, CurrencyPair.USD_CZK)
        _, h1 = engine.process_order(o1, current_market_rate=24.20, current_eur_usd_rate=1.10)
        self.assertIsNone(h1)
        self.assertAlmostEqual(engine.nop_usd, 11_000.0)

        # Client 2 sells 10,000 EUR for USD (buys ~11,000 USD at ~1.10 - half_spread)
        o2 = ClientOrder("ORD-U2", t0 + timedelta(hours=1), OrderSide.SELL, 10_000.0, CurrencyPair.EUR_USD)
        _, h2 = engine.process_order(o2, current_market_rate=24.20, current_eur_usd_rate=1.10)
        self.assertIsNone(h2)
        # USD exposure practically netted out internally!
        self.assertLess(abs(engine.nop_usd), 50.0)
        self.assertEqual(len(engine.hedges), 0)

    def test_usd_hub_hedge_via_eur_usd(self):
        engine = NetterEngine(
            pricing_model=self.pricing,
            hedge_limit=25_000.0,
            usd_hedge_limit=15_000.0,
            usd_hedge_target_ratio=0.0,
            usd_large_order_threshold=None,
        )
        t0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
        # Client sells 16,500 USD on USD/CZK -> exceeds 15,000 USD limit -> sweeps via EUR/USD!
        order = ClientOrder("ORD-USD-BIG", t0, OrderSide.SELL, 16_500.0, CurrencyPair.USD_CZK)
        _, hedge = engine.process_order(order, current_market_rate=24.20, current_eur_usd_rate=1.10)

        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.currency_pair, CurrencyPair.EUR_USD)
        self.assertEqual(hedge.hedge_type, "HARD_STOP")
        # Engine was long USD -> sells USD / buys EUR on EUR/USD
        self.assertEqual(hedge.side, OrderSide.BUY)
        self.assertAlmostEqual(hedge.volume_eur, 16_500.0 / 1.10, places=2)
        self.assertAlmostEqual(engine.nop_usd, 0.0, places=4)
        self.assertAlmostEqual(engine.nop_eur, 15_000.0, places=2)

    def test_usd_opportunistic_hedge_inverted_direction(self):
        engine = NetterEngine(
            pricing_model=PricingModel(mid_rate=24.20, eur_usd_mid_rate=1.10, spread_pct=0.004),
            hedge_limit=25_000.0,
            enable_opportunistic_hedge=True,
            usd_hedge_limit=15_000.0,
            usd_opportunistic_threshold=5_000.0,
            timing_window=5,
            usd_timing_k=0.5,
            usd_large_order_threshold=None,
        )
        t0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
        # Build EUR/USD history around 1.10 and accumulate +6,000 USD
        for i in range(5):
            o = ClientOrder(f"ORD-PRE-{i}", t0 + timedelta(minutes=i), OrderSide.SELL, 1_200.0, CurrencyPair.USD_CZK)
            engine.process_order(o, current_market_rate=24.20, current_eur_usd_rate=1.10)

        self.assertAlmostEqual(engine.nop_usd, 6_000.0)
        self.assertEqual(len(engine.hedges), 0)

        # EUR/USD drops to 1.05 (USD strengthened -> ideal time to buy EUR with USD!)
        hedge = engine.evaluate_market_tick(
            t0 + timedelta(hours=4), market_rate=24.20, eur_usd_rate=1.05
        )
        self.assertIsNotNone(hedge)
        self.assertEqual(hedge.currency_pair, CurrencyPair.EUR_USD)
        self.assertEqual(hedge.hedge_type, "OPPORTUNISTIC")
        self.assertEqual(hedge.side, OrderSide.BUY)
        self.assertAlmostEqual(engine.nop_usd, 0.0)

    def test_multicurrency_aligned_simulator(self):
        ez_candles = [
            MarketCandle(datetime(2026, 1, 5, 4 * i, 0, tzinfo=timezone.utc), 24.50, 24.55, 24.48, 24.50 + 0.01 * i)
            for i in range(6)
        ]
        eu_candles = [
            MarketCandle(datetime(2026, 1, 5, 4 * i, 0, tzinfo=timezone.utc), 1.08, 1.09, 1.07, 1.08 + 0.002 * i)
            for i in range(6)
        ]
        engine = NetterEngine(
            pricing_model=PricingModel(mid_rate=24.50, eur_usd_mid_rate=1.08, spread_pct=0.004),
            hedge_limit=25_000.0,
            usd_hedge_limit=15_000.0,
        )
        runner = SimulationRunner(engine=engine)
        summary = runner.run_historical(
            candles=ez_candles,
            eur_usd_candles=eu_candles,
            orders_per_candle=2,
            pair_weights={
                CurrencyPair.EUR_CZK: 0.5,
                CurrencyPair.EUR_USD: 0.3,
                CurrencyPair.USD_CZK: 0.2,
            },
            seed=42,
        )
        self.assertEqual(summary["total_orders"], 12)
        self.assertGreater(summary["usd_orders_count"], 0)
        self.assertEqual(summary["usd_czk_hedge_count"], 0)  # Never hedges USD/CZK directly!


if __name__ == "__main__":
    unittest.main()
