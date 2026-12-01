"""Netter engine implementation for Blunit FX (EUR/CZK and EUR-Hub USD extension)."""

import csv
from pathlib import Path
from typing import List, Optional, Tuple, Dict, Any, Union
from .models import (
    CurrencyPair,
    ClientOrder,
    ExecutionReport,
    HedgeTrade,
    OrderSide,
    AccountState,
    TradeRecord,
)
from .pricing import PricingModel


class NetterEngine:
    """
    Core netting and risk management engine for EUR/CZK with EUR-Hub multi-currency USD support.

    Acts as an internal netter and market maker:
    - Nets client flows across EUR/CZK, EUR/USD, and synthetic USD/CZK on one omnibus multi-currency wallet.
    - Charges bid/ask spread and accumulates spread revenue in CZK equivalent.
    - Tracks Net Open Position in EUR (nop_eur) and USD (nop_usd).
    - Hedges USD residual risk exclusively via liquid EUR/USD (or optionally direct USD/CZK for comparisons),
      sweeping USD imbalances into the EUR hub before evaluating EUR/CZK triggers.
    - Supports full/partial hedging, opportunistic Bollinger timing, Position Aging Time-Stop,
      dynamic Time-Decay, Friday Weekend Flattening, and Block Order Splitting.
    """

    def __init__(
        self,
        pricing_model: Optional[PricingModel] = None,
        hedge_limit: float = 25_000.0,
        hedge_target_ratio: float = 0.0,
        enable_opportunistic_hedge: bool = False,
        opportunistic_threshold: float = 17_500.0,
        timing_window: int = 20,
        timing_k: float = 0.75,
        max_holding_hours: Optional[float] = None,
        enable_time_decay: bool = False,
        enable_weekend_flattening: bool = False,
        weekend_flatten_hour: int = 16,
        weekend_flatten_threshold: float = 5_000.0,
        large_order_threshold: Optional[float] = None,
        large_order_split_ratio: float = 0.5,
        # USD branch (EUR/USD Hub) configuration
        usd_hedge_limit: float = 15_000.0,
        usd_hedge_target_ratio: float = 0.0,
        usd_opportunistic_threshold: float = 5_000.0,
        usd_timing_k: float = 0.5,
        usd_max_holding_hours: Optional[float] = 24.0,
        usd_weekend_flatten_threshold: float = 2_000.0,
        usd_large_order_threshold: Optional[float] = 10_000.0,
        usd_large_order_split_ratio: float = 0.5,
        hedge_usd_via_eur_usd: bool = True,
        eur_czk_ext_spread_bps: float = 0.0,
        eur_usd_ext_spread_bps: float = 0.0,
        usd_czk_ext_spread_bps: float = 0.0,
    ) -> None:
        self.pricing_model: PricingModel = pricing_model or PricingModel(
            hedge_limit=hedge_limit,
            usd_hedge_limit=usd_hedge_limit,
        )
        self.hedge_limit: float = hedge_limit
        self.hedge_target_ratio: float = max(0.0, min(0.9, hedge_target_ratio))
        self.enable_opportunistic_hedge: bool = enable_opportunistic_hedge
        self.opportunistic_threshold: float = opportunistic_threshold
        self.timing_window: int = timing_window
        self.timing_k: float = timing_k
        self.max_holding_hours: Optional[float] = max_holding_hours
        self.enable_time_decay: bool = enable_time_decay
        self.enable_weekend_flattening: bool = enable_weekend_flattening
        self.weekend_flatten_hour: int = weekend_flatten_hour
        self.weekend_flatten_threshold: float = weekend_flatten_threshold
        self.large_order_threshold: Optional[float] = large_order_threshold
        self.large_order_split_ratio: float = large_order_split_ratio

        # USD Hub settings
        self.usd_hedge_limit: float = usd_hedge_limit
        self.usd_hedge_target_ratio: float = max(0.0, min(0.9, usd_hedge_target_ratio))
        self.usd_opportunistic_threshold: float = usd_opportunistic_threshold
        self.usd_timing_k: float = usd_timing_k
        self.usd_max_holding_hours: Optional[float] = usd_max_holding_hours
        self.usd_weekend_flatten_threshold: float = usd_weekend_flatten_threshold
        self.usd_large_order_threshold: Optional[float] = usd_large_order_threshold
        self.usd_large_order_split_ratio: float = usd_large_order_split_ratio
        self.hedge_usd_via_eur_usd: bool = hedge_usd_via_eur_usd
        self.eur_czk_ext_spread_bps: float = eur_czk_ext_spread_bps
        self.eur_usd_ext_spread_bps: float = eur_usd_ext_spread_bps
        self.usd_czk_ext_spread_bps: float = usd_czk_ext_spread_bps

        self.rate_history: List[float] = []
        self.eur_usd_rate_history: List[float] = []

        self.account: AccountState = AccountState()
        self.executions: List[ExecutionReport] = []
        self.hedges: List[HedgeTrade] = []
        self.trade_log: List[TradeRecord] = []
        self._hedge_sequence: int = 0
        self.last_market_rate: float = self.pricing_model.mid_rate
        self.last_eur_usd_rate: float = self.pricing_model.eur_usd_mid_rate
        self.position_open_time: Optional[Any] = None
        self.usd_position_open_time: Optional[Any] = None

    @property
    def nop_eur(self) -> float:
        """Current Net Open Position in EUR."""
        return self.account.nop_eur

    @property
    def nop_usd(self) -> float:
        """Current Net Open Position in USD."""
        return self.account.nop_usd

    @staticmethod
    def _next_open_time(
        open_time: Optional[Any],
        previous_nop: float,
        current_nop: float,
        timestamp: Any,
    ) -> Optional[Any]:
        """Update position open timestamp when opened or flipped across zero."""
        if abs(current_nop) < 1e-4:
            return None
        if abs(previous_nop) < 1e-4:
            return timestamp
        if (previous_nop > 0 and current_nop < 0) or (previous_nop < 0 and current_nop > 0):
            return timestamp
        return open_time

    def _update_position_tracking(
        self,
        timestamp: Any,
        previous_eur_nop: float,
        previous_usd_nop: Optional[float] = None,
    ) -> None:
        """Track opening timestamps for EUR and USD positions."""
        self.position_open_time = self._next_open_time(
            self.position_open_time, previous_eur_nop, self.account.nop_eur, timestamp
        )
        if previous_usd_nop is not None:
            self.usd_position_open_time = self._next_open_time(
                self.usd_position_open_time, previous_usd_nop, self.account.nop_usd, timestamp
            )

    def get_holding_duration_hours(self, current_time: Any) -> float:
        """Return holding duration of current open EUR position in hours."""
        if self.position_open_time is None or abs(self.account.nop_eur) < 1e-4:
            return 0.0
        return max(0.0, (current_time - self.position_open_time).total_seconds() / 3600.0)

    def get_usd_holding_duration_hours(self, current_time: Any) -> float:
        """Return holding duration of current open USD position in hours."""
        if self.usd_position_open_time is None or abs(self.account.nop_usd) < 1e-4:
            return 0.0
        return max(0.0, (current_time - self.usd_position_open_time).total_seconds() / 3600.0)

    def _evaluate_branch_triggers(
        self,
        timestamp: Any,
        nop: float,
        hedge_limit: float,
        opp_threshold: float,
        timing_k: float,
        max_holding_hours: Optional[float],
        holding_hours: float,
        weekend_threshold: float,
        target_ratio: float,
        rate_history: List[float],
        ref_rate: float,
        invert_opportunistic: bool = False,
    ) -> Optional[Tuple[str, Optional[float]]]:
        """
        Shared risk-trigger evaluator for both EUR/CZK and EUR/USD branches.
        Returns (hedge_type, target_nop_override) if triggered, else None.
        """
        if abs(nop) < 1e-4:
            return None

        # 1. Hard Stop emergency hedge
        if abs(nop) >= hedge_limit:
            return ("HARD_STOP", None)

        # 2. Weekend Flattening (Friday >= weekend_flatten_hour UTC)
        if (
            self.enable_weekend_flattening
            and hasattr(timestamp, "weekday")
            and timestamp.weekday() == 4
            and getattr(timestamp, "hour", 0) >= self.weekend_flatten_hour
        ):
            if abs(nop) > weekend_threshold:
                return ("WEEKEND_FLATTEN", weekend_threshold)

        # 3. Position Aging / Time-Stop: flatten stale inventory cleanly to 0 in one trade
        if max_holding_hours is not None and max_holding_hours > 0:
            if holding_hours >= max_holding_hours:
                return ("TIME_STOP", 0.0)

        # 4. Opportunistic Hedging with dynamic Time-Decay
        eff_threshold = opp_threshold
        eff_k = timing_k
        if self.enable_time_decay and max_holding_hours and max_holding_hours > 0:
            tau = min(1.0, holding_hours / max_holding_hours)
            min_allowed_thresh = hedge_limit * target_ratio
            eff_threshold = max(min_allowed_thresh, opp_threshold * (1.0 - 0.5 * tau))
            eff_k = max(0.0, timing_k * (1.0 - tau))

        if self.enable_opportunistic_hedge and abs(nop) >= eff_threshold:
            if len(rate_history) >= max(5, self.timing_window // 2):
                recent_rates = rate_history[-self.timing_window:]
                mean_rate = sum(recent_rates) / len(recent_rates)
                variance = sum((r - mean_rate) ** 2 for r in recent_rates) / len(recent_rates)
                std_rate = variance ** 0.5 or 0.0001

                want_high = (nop < 0) if invert_opportunistic else (nop > 0)
                if want_high and ref_rate >= (mean_rate + eff_k * std_rate):
                    return ("OPPORTUNISTIC", None)
                if not want_high and ref_rate <= (mean_rate - eff_k * std_rate):
                    return ("OPPORTUNISTIC", None)

        return None

    def evaluate_market_tick(
        self,
        timestamp: Any,
        market_rate: Optional[float] = None,
        update_rate_history: bool = True,
        eur_usd_rate: Optional[float] = None,
    ) -> Optional[HedgeTrade]:
        """
        Evaluate risk triggers on market tick/candle (with or without orders).
        Evaluates USD branch first (hedging via EUR/USD into EUR hub), then evaluates EUR branch.
        """
        ez_mid = market_rate if market_rate is not None else self.last_market_rate
        eu_mid = eur_usd_rate if eur_usd_rate is not None else self.last_eur_usd_rate
        self.last_market_rate = ez_mid
        self.last_eur_usd_rate = eu_mid

        if update_rate_history:
            self.rate_history.append(ez_mid)
            self.eur_usd_rate_history.append(eu_mid)

        usd_hedge: Optional[HedgeTrade] = None
        if abs(self.account.nop_usd) >= 1e-4:
            usd_rate_series = (
                self.eur_usd_rate_history
                if self.hedge_usd_via_eur_usd
                else [ez / eu for ez, eu in zip(self.rate_history, self.eur_usd_rate_history)]
            )
            usd_ref = eu_mid if self.hedge_usd_via_eur_usd else (ez_mid / eu_mid if eu_mid > 0 else ez_mid)
            usd_trigger = self._evaluate_branch_triggers(
                timestamp=timestamp,
                nop=self.account.nop_usd,
                hedge_limit=self.usd_hedge_limit,
                opp_threshold=self.usd_opportunistic_threshold,
                timing_k=self.usd_timing_k,
                max_holding_hours=self.usd_max_holding_hours,
                holding_hours=self.get_usd_holding_duration_hours(timestamp),
                weekend_threshold=self.usd_weekend_flatten_threshold,
                target_ratio=self.usd_hedge_target_ratio,
                rate_history=usd_rate_series,
                ref_rate=usd_ref,
                invert_opportunistic=self.hedge_usd_via_eur_usd,
            )
            if usd_trigger is not None:
                hedge_type, target_override = usd_trigger
                usd_hedge = self._execute_usd_hedge(
                    timestamp=timestamp,
                    eur_czk_rate=ez_mid,
                    eur_usd_rate=eu_mid,
                    hedge_type=hedge_type,
                    target_nop_override=target_override,
                )

        eur_hedge: Optional[HedgeTrade] = None
        eur_trigger = self._evaluate_branch_triggers(
            timestamp=timestamp,
            nop=self.account.nop_eur,
            hedge_limit=self.hedge_limit,
            opp_threshold=self.opportunistic_threshold,
            timing_k=self.timing_k,
            max_holding_hours=self.max_holding_hours,
            holding_hours=self.get_holding_duration_hours(timestamp),
            weekend_threshold=self.weekend_flatten_threshold,
            target_ratio=self.hedge_target_ratio,
            rate_history=self.rate_history,
            ref_rate=ez_mid,
            invert_opportunistic=False,
        )
        if eur_trigger is not None:
            hedge_type, target_override = eur_trigger
            eur_hedge = self._execute_hedge(
                timestamp=timestamp,
                market_rate=ez_mid,
                hedge_type=hedge_type,
                target_nop_override=target_override,
            )

        return eur_hedge or usd_hedge

    def process_order(
        self,
        order: ClientOrder,
        current_market_rate: Optional[float] = None,
        current_eur_usd_rate: Optional[float] = None,
    ) -> Tuple[ExecutionReport, Optional[HedgeTrade]]:
        """
        Process an incoming client order across EUR/CZK, EUR/USD, or synthetic USD/CZK,
        update omnibus balances, and evaluate hedge triggers.
        """
        nop_eur_before = self.account.nop_eur
        nop_usd_before = self.account.nop_usd

        ez_mid = current_market_rate if current_market_rate is not None else self.pricing_model.mid_rate
        eu_mid = current_eur_usd_rate if current_eur_usd_rate is not None else self.last_eur_usd_rate
        self.last_market_rate = ez_mid
        self.last_eur_usd_rate = eu_mid
        self.rate_history.append(ez_mid)
        self.eur_usd_rate_history.append(eu_mid)

        pair = order.currency_pair
        pair_mid = self.pricing_model.get_pair_mid_rate(pair, eur_czk_mid=ez_mid, eur_usd_mid=eu_mid)
        rate = self.pricing_model.get_pair_client_rate(
            pair=pair,
            side=order.side,
            eur_czk_mid=ez_mid,
            eur_usd_mid=eu_mid,
            nop_eur=nop_eur_before,
            nop_usd=nop_usd_before,
        )
        quote_amount = order.volume_base * rate
        spread_profit_czk = self.pricing_model.calculate_pair_spread_profit_czk(
            pair=pair,
            volume_base=order.volume_base,
            side=order.side,
            eur_czk_mid=ez_mid,
            eur_usd_mid=eu_mid,
            nop_eur=nop_eur_before,
            nop_usd=nop_usd_before,
        )

        # Update omnibus multi-currency balances
        if pair == CurrencyPair.EUR_CZK:
            if order.side == OrderSide.BUY:
                self.account.balance_eur -= order.volume_base
                self.account.balance_czk += quote_amount
            else:
                self.account.balance_eur += order.volume_base
                self.account.balance_czk -= quote_amount
            czk_notional = quote_amount
        elif pair == CurrencyPair.EUR_USD:
            if order.side == OrderSide.BUY:
                self.account.balance_eur -= order.volume_base
                self.account.balance_usd += quote_amount
            else:
                self.account.balance_eur += order.volume_base
                self.account.balance_usd -= quote_amount
            czk_notional = order.volume_base * ez_mid
        else:  # USD/CZK
            if order.side == OrderSide.BUY:
                self.account.balance_usd -= order.volume_base
                self.account.balance_czk += quote_amount
            else:
                self.account.balance_usd += order.volume_base
                self.account.balance_czk -= quote_amount
            czk_notional = quote_amount

        self.account.total_spread_profit_czk += spread_profit_czk
        self._update_position_tracking(order.timestamp, nop_eur_before, nop_usd_before)

        exec_report = ExecutionReport(
            order_id=order.order_id,
            timestamp=order.timestamp,
            side=order.side,
            volume_eur=order.volume_base,
            client_rate=rate,
            mid_rate=pair_mid,
            volume_czk=czk_notional,
            spread_profit_czk=spread_profit_czk,
            nop_after_eur=self.account.nop_eur,
            currency_pair=pair,
            volume_quote=quote_amount,
            nop_after_usd=self.account.nop_usd,
        )
        self.executions.append(exec_report)

        running_mtm_czk = self.account.mtm_pnl_czk(ez_mid, eur_usd_rate=eu_mid)
        running_mtm_eur = running_mtm_czk / ez_mid if ez_mid > 0 else 0.0

        self.trade_log.append(
            TradeRecord(
                trade_id=order.order_id,
                timestamp=order.timestamp,
                event_type="CLIENT",
                side=order.side,
                volume_eur=order.volume_base,
                execution_rate=rate,
                volume_czk=czk_notional,
                spread_profit_czk=spread_profit_czk,
                balance_eur=self.account.balance_eur,
                balance_czk=self.account.balance_czk,
                nop_eur=self.account.nop_eur,
                market_rate=pair_mid,
                running_pnl_czk=running_mtm_czk,
                running_pnl_eur=running_mtm_eur,
                event_subtype="",
                currency_pair=pair.value,
                balance_usd=self.account.balance_usd,
            )
        )

        # Block split check for large orders
        split_hedge: Optional[HedgeTrade] = None
        if (
            pair == CurrencyPair.EUR_CZK
            and self.large_order_threshold is not None
            and order.volume_base >= self.large_order_threshold
            and self.large_order_split_ratio > 0.0
        ):
            split_vol = order.volume_base * self.large_order_split_ratio
            split_hedge = self._execute_hedge(
                timestamp=order.timestamp,
                market_rate=ez_mid,
                hedge_type="BLOCK_SPLIT",
                target_nop_override=max(0.0, abs(self.account.nop_eur) - split_vol),
            )
        elif (
            pair in (CurrencyPair.EUR_USD, CurrencyPair.USD_CZK)
            and self.usd_large_order_threshold is not None
            and self.usd_large_order_split_ratio > 0.0
        ):
            usd_leg_mag = quote_amount if pair == CurrencyPair.EUR_USD else order.volume_base
            if usd_leg_mag >= self.usd_large_order_threshold:
                split_usd_vol = usd_leg_mag * self.usd_large_order_split_ratio
                split_hedge = self._execute_usd_hedge(
                    timestamp=order.timestamp,
                    eur_czk_rate=ez_mid,
                    eur_usd_rate=eu_mid,
                    hedge_type="BLOCK_SPLIT",
                    target_nop_override=max(0.0, abs(self.account.nop_usd) - split_usd_vol),
                )

        # Evaluate auto-hedging triggers (USD branch -> EUR hub -> EUR/CZK)
        hedge_trade = self.evaluate_market_tick(
            timestamp=order.timestamp,
            market_rate=ez_mid,
            update_rate_history=False,
            eur_usd_rate=eu_mid,
        )

        return exec_report, (hedge_trade or split_hedge)

    def _record_hedge_execution(
        self,
        timestamp: Any,
        pair: CurrencyPair,
        hedge_side: OrderSide,
        volume_base: float,
        exec_rate: float,
        volume_czk_equiv: float,
        nop_before_eur: float,
        hedge_type: str,
        hedge_cost_czk: float,
    ) -> HedgeTrade:
        """Record an executed hedge trade into self.hedges and self.trade_log."""
        hedge = HedgeTrade(
            hedge_id=f"HEDGE-{self._hedge_sequence:04d}",
            timestamp=timestamp,
            side=hedge_side,
            volume_eur=volume_base,
            hedge_rate=exec_rate,
            volume_czk=volume_czk_equiv,
            nop_before_eur=nop_before_eur,
            nop_after_eur=self.account.nop_eur,
            hedge_type=hedge_type,
            currency_pair=pair,
            hedge_cost_czk=hedge_cost_czk,
        )
        self.hedges.append(hedge)

        running_mtm_czk = self.account.mtm_pnl_czk(
            self.last_market_rate, eur_usd_rate=self.last_eur_usd_rate
        )
        running_mtm_eur = (
            running_mtm_czk / self.last_market_rate if self.last_market_rate > 0 else 0.0
        )
        pair_mid = self.pricing_model.get_pair_mid_rate(
            pair, eur_czk_mid=self.last_market_rate, eur_usd_mid=self.last_eur_usd_rate
        )

        self.trade_log.append(
            TradeRecord(
                trade_id=hedge.hedge_id,
                timestamp=timestamp,
                event_type="HEDGE",
                side=hedge_side,
                volume_eur=volume_base,
                execution_rate=exec_rate,
                volume_czk=volume_czk_equiv,
                spread_profit_czk=0.0,
                balance_eur=self.account.balance_eur,
                balance_czk=self.account.balance_czk,
                nop_eur=self.account.nop_eur,
                market_rate=pair_mid,
                running_pnl_czk=running_mtm_czk,
                running_pnl_eur=running_mtm_eur,
                event_subtype=hedge_type,
                currency_pair=pair.value,
                balance_usd=self.account.balance_usd,
            )
        )
        return hedge

    def _execute_hedge(
        self,
        timestamp: Any,
        market_rate: Optional[float] = None,
        hedge_type: str = "HARD_STOP",
        target_nop_override: Optional[float] = None,
    ) -> HedgeTrade:
        """
        Execute an external EUR/CZK hedge trade at prevailing market rate (minus optional external spread).
        """
        self._hedge_sequence += 1
        nop_before = self.account.nop_eur
        target_nop_mag = (
            target_nop_override
            if target_nop_override is not None
            else self.hedge_limit * self.hedge_target_ratio
        )

        hedge_volume = abs(nop_before) - abs(target_nop_mag)
        if hedge_volume <= 0:
            hedge_volume = abs(nop_before)

        mid_rate = market_rate if market_rate is not None else self.last_market_rate
        half_ext = self.eur_czk_ext_spread_bps / 10000.0

        if nop_before > 0:
            hedge_side = OrderSide.SELL
            exec_rate = mid_rate * (1.0 - half_ext)
            czk_amount = hedge_volume * exec_rate
            self.account.balance_eur -= hedge_volume
            self.account.balance_czk += czk_amount
        else:
            hedge_side = OrderSide.BUY
            exec_rate = mid_rate * (1.0 + half_ext)
            czk_amount = hedge_volume * exec_rate
            self.account.balance_eur += hedge_volume
            self.account.balance_czk -= czk_amount

        hedge_cost_czk = hedge_volume * mid_rate * half_ext
        self.account.total_hedge_cost_czk += hedge_cost_czk
        self._update_position_tracking(timestamp, nop_before)
        if abs(self.account.nop_eur) >= 1e-4:
            # Refresh holding clock for remaining buffer after an intentional hedge rebalance
            self.position_open_time = timestamp

        return self._record_hedge_execution(
            timestamp=timestamp,
            pair=CurrencyPair.EUR_CZK,
            hedge_side=hedge_side,
            volume_base=hedge_volume,
            exec_rate=exec_rate,
            volume_czk_equiv=czk_amount,
            nop_before_eur=nop_before,
            hedge_type=hedge_type,
            hedge_cost_czk=hedge_cost_czk,
        )

    def _execute_usd_hedge(
        self,
        timestamp: Any,
        eur_czk_rate: Optional[float] = None,
        eur_usd_rate: Optional[float] = None,
        hedge_type: str = "HARD_STOP",
        target_nop_override: Optional[float] = None,
    ) -> HedgeTrade:
        """
        Execute an external hedge for USD exposure:
        - By default (hedge_usd_via_eur_usd=True): trades EUR/USD (liquid major hub) to sweep USD into EUR.
        - Otherwise: trades direct USD/CZK (comparison mode for exotic cross baseline).
        """
        self._hedge_sequence += 1
        nop_eur_before = self.account.nop_eur
        nop_usd_before = self.account.nop_usd

        target_usd_mag = (
            target_nop_override
            if target_nop_override is not None
            else self.usd_hedge_limit * self.usd_hedge_target_ratio
        )
        hedge_usd_vol = abs(nop_usd_before) - abs(target_usd_mag)
        if hedge_usd_vol <= 0:
            hedge_usd_vol = abs(nop_usd_before)

        ez_mid = eur_czk_rate if eur_czk_rate is not None else self.last_market_rate
        eu_mid = eur_usd_rate if eur_usd_rate is not None else self.last_eur_usd_rate
        usd_czk_mid = ez_mid / eu_mid if eu_mid > 0 else ez_mid

        if self.hedge_usd_via_eur_usd:
            half_ext = self.eur_usd_ext_spread_bps / 10000.0
            if nop_usd_before > 0:
                # Long USD -> sell USD / buy EUR on EUR/USD
                hedge_side = OrderSide.BUY
                exec_rate = eu_mid * (1.0 + half_ext)
                eur_vol = hedge_usd_vol / exec_rate if exec_rate > 0 else 0.0
                self.account.balance_usd -= hedge_usd_vol
                self.account.balance_eur += eur_vol
            else:
                # Short USD -> buy USD / sell EUR on EUR/USD
                hedge_side = OrderSide.SELL
                exec_rate = eu_mid * (1.0 - half_ext)
                eur_vol = hedge_usd_vol / exec_rate if exec_rate > 0 else 0.0
                self.account.balance_usd += hedge_usd_vol
                self.account.balance_eur -= eur_vol

            hedge_cost_czk = eur_vol * abs(exec_rate - eu_mid) * usd_czk_mid
            self.account.total_hedge_cost_czk += hedge_cost_czk
            self._update_position_tracking(timestamp, nop_eur_before, nop_usd_before)
            if abs(self.account.nop_usd) >= 1e-4:
                self.usd_position_open_time = timestamp

            return self._record_hedge_execution(
                timestamp=timestamp,
                pair=CurrencyPair.EUR_USD,
                hedge_side=hedge_side,
                volume_base=eur_vol,
                exec_rate=exec_rate,
                volume_czk_equiv=hedge_usd_vol * usd_czk_mid,
                nop_before_eur=nop_eur_before,
                hedge_type=hedge_type,
                hedge_cost_czk=hedge_cost_czk,
            )

        # Direct USD/CZK comparison mode
        half_ext = self.usd_czk_ext_spread_bps / 10000.0
        if nop_usd_before > 0:
            hedge_side = OrderSide.SELL
            exec_rate = usd_czk_mid * (1.0 - half_ext)
            czk_amount = hedge_usd_vol * exec_rate
            self.account.balance_usd -= hedge_usd_vol
            self.account.balance_czk += czk_amount
        else:
            hedge_side = OrderSide.BUY
            exec_rate = usd_czk_mid * (1.0 + half_ext)
            czk_amount = hedge_usd_vol * exec_rate
            self.account.balance_usd += hedge_usd_vol
            self.account.balance_czk -= czk_amount

        hedge_cost_czk = hedge_usd_vol * usd_czk_mid * half_ext
        self.account.total_hedge_cost_czk += hedge_cost_czk
        self._update_position_tracking(timestamp, nop_eur_before, nop_usd_before)
        if abs(self.account.nop_usd) >= 1e-4:
            self.usd_position_open_time = timestamp

        return self._record_hedge_execution(
            timestamp=timestamp,
            pair=CurrencyPair.USD_CZK,
            hedge_side=hedge_side,
            volume_base=hedge_usd_vol,
            exec_rate=exec_rate,
            volume_czk_equiv=czk_amount,
            nop_before_eur=nop_eur_before,
            hedge_type=hedge_type,
            hedge_cost_czk=hedge_cost_czk,
        )

    def export_csv(self, filepath: Union[str, Path]) -> Path:
        """Export chronological trade ledger with balances and running PnL to CSV."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        fieldnames = [
            "trade_id",
            "timestamp",
            "event_type",
            "event_subtype",
            "currency_pair",
            "side",
            "volume_eur",
            "execution_rate",
            "volume_czk",
            "spread_profit_czk",
            "balance_eur",
            "balance_usd",
            "balance_czk",
            "nop_eur",
            "market_rate",
            "running_pnl_czk",
            "running_pnl_eur",
        ]

        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for record in self.trade_log:
                writer.writerow({
                    "trade_id": record.trade_id,
                    "timestamp": record.timestamp.isoformat(),
                    "event_type": record.event_type,
                    "event_subtype": record.event_subtype,
                    "currency_pair": record.currency_pair,
                    "side": record.side.value,
                    "volume_eur": f"{record.volume_eur:.2f}",
                    "execution_rate": f"{record.execution_rate:.4f}",
                    "volume_czk": f"{record.volume_czk:.2f}",
                    "spread_profit_czk": f"{record.spread_profit_czk:.2f}",
                    "balance_eur": f"{record.balance_eur:.2f}",
                    "balance_usd": f"{record.balance_usd:.2f}",
                    "balance_czk": f"{record.balance_czk:.2f}",
                    "nop_eur": f"{record.nop_eur:.2f}",
                    "market_rate": f"{record.market_rate:.4f}",
                    "running_pnl_czk": f"{record.running_pnl_czk:.2f}",
                    "running_pnl_eur": f"{record.running_pnl_eur:.2f}",
                })

        return path

    def get_summary(self) -> Dict[str, Any]:
        """Generate comprehensive execution and performance summary."""
        total_orders = len(self.executions)
        total_vol_eur = sum(e.volume_eur for e in self.executions)
        total_vol_czk = sum(e.volume_czk for e in self.executions)

        buy_orders = [e for e in self.executions if e.side == OrderSide.BUY]
        sell_orders = [e for e in self.executions if e.side == OrderSide.SELL]

        buy_vol_eur = sum(e.volume_eur for e in buy_orders)
        sell_vol_eur = sum(e.volume_eur for e in sell_orders)

        eur_czk_hedges = [h for h in self.hedges if h.currency_pair == CurrencyPair.EUR_CZK]
        eur_usd_hedges = [h for h in self.hedges if h.currency_pair == CurrencyPair.EUR_USD]
        usd_czk_hedges = [h for h in self.hedges if h.currency_pair == CurrencyPair.USD_CZK]

        total_hedged_eur = sum(h.volume_eur for h in self.hedges if h.currency_pair != CurrencyPair.USD_CZK)
        if usd_czk_hedges and self.last_eur_usd_rate > 0:
            total_hedged_eur += sum(h.volume_eur / self.last_eur_usd_rate for h in usd_czk_hedges)

        total_client_eur_equiv = 0.0
        for e in self.executions:
            if e.currency_pair == CurrencyPair.USD_CZK:
                total_client_eur_equiv += e.volume_czk / self.last_market_rate if self.last_market_rate > 0 else e.volume_eur
            else:
                total_client_eur_equiv += e.volume_eur

        hard_hedges = [h for h in self.hedges if h.hedge_type == "HARD_STOP"]
        opp_hedges = [h for h in self.hedges if h.hedge_type == "OPPORTUNISTIC"]
        time_stop_hedges = [h for h in self.hedges if h.hedge_type == "TIME_STOP"]
        weekend_hedges = [h for h in self.hedges if h.hedge_type == "WEEKEND_FLATTEN"]
        block_split_hedges = [h for h in self.hedges if h.hedge_type == "BLOCK_SPLIT"]

        mtm_pnl_czk = self.account.mtm_pnl_czk(
            self.last_market_rate, eur_usd_rate=self.last_eur_usd_rate
        )
        mtm_pnl_eur = mtm_pnl_czk / self.last_market_rate if self.last_market_rate else 0.0

        netted_vol_eur = max(0.0, total_client_eur_equiv - total_hedged_eur)
        netting_rate = (
            (netted_vol_eur / total_client_eur_equiv * 100.0)
            if total_client_eur_equiv > 0
            else 0.0
        )

        usd_orders = [
            e for e in self.executions if e.currency_pair in (CurrencyPair.EUR_USD, CurrencyPair.USD_CZK)
        ]

        return {
            "total_orders": total_orders,
            "buy_orders_count": len(buy_orders),
            "sell_orders_count": len(sell_orders),
            "usd_orders_count": len(usd_orders),
            "total_volume_eur": total_client_eur_equiv if usd_orders else total_vol_eur,
            "total_volume_czk": total_vol_czk,
            "buy_volume_eur": buy_vol_eur,
            "sell_volume_eur": sell_vol_eur,
            "hedge_count": len(self.hedges),
            "eur_czk_hedge_count": len(eur_czk_hedges),
            "eur_usd_hedge_count": len(eur_usd_hedges),
            "usd_czk_hedge_count": len(usd_czk_hedges),
            "hard_hedge_count": len(hard_hedges),
            "opportunistic_hedge_count": len(opp_hedges),
            "time_stop_hedge_count": len(time_stop_hedges),
            "weekend_flatten_hedge_count": len(weekend_hedges),
            "block_split_hedge_count": len(block_split_hedges),
            "total_hedged_eur": total_hedged_eur,
            "netted_volume_eur": netted_vol_eur,
            "netting_rate_pct": netting_rate,
            # Backwards compatibility aliases
            "internalized_volume_eur": netted_vol_eur,
            "internalization_rate_pct": netting_rate,
            "final_nop_eur": self.account.nop_eur,
            "final_nop_usd": self.account.nop_usd,
            "final_balance_eur": self.account.balance_eur,
            "final_balance_usd": self.account.balance_usd,
            "final_balance_czk": self.account.balance_czk,
            "accumulated_spread_czk": self.account.total_spread_profit_czk,
            "total_hedge_cost_czk": self.account.total_hedge_cost_czk,
            "total_pnl_czk": mtm_pnl_czk,
            "total_pnl_eur": mtm_pnl_eur,
            "mid_rate": self.last_market_rate,
            "eur_usd_mid_rate": self.last_eur_usd_rate,
            "spread_pct": self.pricing_model.spread_pct,
            "hedge_limit_eur": self.hedge_limit,
            "usd_hedge_limit": self.usd_hedge_limit,
            "hedge_target_ratio": self.hedge_target_ratio,
            "enable_opportunistic_hedge": self.enable_opportunistic_hedge,
            "opportunistic_threshold": self.opportunistic_threshold,
            "skew_factor": self.pricing_model.skew_factor,
            "max_holding_hours": self.max_holding_hours,
            "usd_max_holding_hours": self.usd_max_holding_hours,
            "enable_time_decay": self.enable_time_decay,
            "enable_weekend_flattening": self.enable_weekend_flattening,
            "weekend_flatten_threshold": self.weekend_flatten_threshold,
            "large_order_threshold": self.large_order_threshold,
            "hedge_usd_via_eur_usd": self.hedge_usd_via_eur_usd,
            "total_records": len(self.trade_log),
        }


# Backwards compatibility alias
InternalizerEngine = NetterEngine
