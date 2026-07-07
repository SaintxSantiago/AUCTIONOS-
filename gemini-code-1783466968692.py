"""
auctionos_v4_5.py

AuctionOS V4.5 — Reliability, Execution & Architecture Hardening.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


# =============================================================================
# PART A — Auction interpretation core, carried over unchanged from v4.2.
# With integrated HVN first-appearance timestamp bookkeeping.
# =============================================================================

class AuctionClassification(Enum):
    UNCLASSIFIED = "UNCLASSIFIED"
    OPENING_ROTATION = "OPENING_ROTATION"
    DOUBLE_DISTRIBUTION = "DOUBLE_DISTRIBUTION"
    BALANCED_AUCTION = "BALANCED_AUCTION"


class InternalAuctionState(Enum):
    OBSERVING = "OBSERVING"
    TESTING_ACCEPTANCE = "TESTING_ACCEPTANCE"
    ROTATION_UNDERWAY = "ROTATION_UNDERWAY"
    ROTATION_COMPLETE = "ROTATION_COMPLETE"
    STRUCTURAL_INVALIDATION = "STRUCTURAL_INVALIDATION"


class DistributionType(Enum):
    UPPER = "UPPER"
    LOWER = "LOWER"
    SINGLE = "SINGLE"


class AcceptanceBehaviorState(Enum):
    OUTSIDE = "OUTSIDE"
    ENTERED = "ENTERED"
    TESTING = "TESTING"
    BUSINESS_DEVELOPING = "BUSINESS_DEVELOPING"
    ACCEPTED = "ACCEPTED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"


class RotationalIntent(Enum):
    RESPONSIVE = "RESPONSIVE"
    INITIATIVE = "INITIATIVE"
    UNKNOWN = "UNKNOWN"


class StructuralObjectiveType(Enum):
    PREVIOUS_POC = "PREVIOUS_POC"
    OPPOSING_DISTRIBUTION_POC = "OPPOSING_DISTRIBUTION_POC"
    VALUE_AREA_HIGH = "VALUE_AREA_HIGH"
    VALUE_AREA_LOW = "VALUE_AREA_LOW"
    SESSION_POC = "SESSION_POC"


@dataclass(frozen=True)
class AuctionObjective:
    objective_type: StructuralObjectiveType
    target_price: float
    invalidation_price: float


@dataclass(frozen=True)
class StructuralConfig:
    opening_proximity_pct: float = 0.0025
    value_area_pct: float = 0.70
    hvn_pct: float = 0.50
    distribution_merge_ticks: int = 15
    balanced_range_max_pct: float = 0.008
    atr_period: int = 14


@dataclass(frozen=True)
class ExecutionConfig:
    min_risk_pct: float = 0.0025
    max_risk_pct: float = 0.0060
    min_reward_pct: float = 0.00333
    max_reward_pct: float = 0.0060
    account_equity: float = 100_000.0


@dataclass(frozen=True)
class Candle:
    timestamp: str
    session_id: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    sub_footprint_deltas: Tuple[Tuple[float, float], ...] = ()


@dataclass(frozen=True)
class VolumeNode:
    price: float
    volume: float
    first_appeared_timestamp: Optional[str] = None


@dataclass(frozen=True)
class DistributionCluster:
    cluster_id: str
    dist_type: DistributionType
    price_low: float
    price_high: float
    peak_price: float
    total_volume: float


@dataclass(frozen=True)
class FairValueGap:
    upper_dist_id: str
    lower_dist_id: str
    price_low: float
    price_high: float
    lvn_center: float
    lvn_width: float
    behavioral_state: AcceptanceBehaviorState
    intent: RotationalIntent


@dataclass(frozen=True)
class SessionAuctionObjects:
    vah: float
    val: float
    poc: float
    high: float
    low: float
    distributions: Dict[str, DistributionCluster]
    fair_value_gap: Optional[FairValueGap]


@dataclass
class ObserverAssessment:
    classification: AuctionClassification
    state: InternalAuctionState
    objective: Optional[AuctionObjective]
    is_eligible_for_trading: bool
    reasoning: str


class AuctionAcceptanceEngine:
    def __init__(self):
        self.state = AcceptanceBehaviorState.OUTSIDE
        self.ticks_spent_in_state = 0
        self.volume_accumulated_in_zone = 0.0

    def process_auction_step(self, bar: Candle, lvn_low: float, lvn_high: float, baseline_vol: float) -> AcceptanceBehaviorState:
        is_inside = (lvn_low <= bar.close <= lvn_high) or (lvn_low <= bar.open <= lvn_high)
        zone_volume = 0.0
        if bar.sub_footprint_deltas:
            for prc, vol in bar.sub_footprint_deltas:
                if lvn_low <= prc <= lvn_high:
                    zone_volume += vol
        elif is_inside:
            zone_volume = bar.volume

        if self.state == AcceptanceBehaviorState.OUTSIDE:
            if is_inside:
                self.state = AcceptanceBehaviorState.ENTERED
                self.ticks_spent_in_state = 1
                self.volume_accumulated_in_zone = zone_volume
            else:
                self.ticks_spent_in_state = 0
        elif self.state == AcceptanceBehaviorState.ENTERED:
            self.ticks_spent_in_state += 1
            self.volume_accumulated_in_zone += zone_volume
            self.state = AcceptanceBehaviorState.TESTING if is_inside else AcceptanceBehaviorState.FAILED
        elif self.state == AcceptanceBehaviorState.TESTING:
            self.ticks_spent_in_state += 1
            self.volume_accumulated_in_zone += zone_volume
            if not is_inside:
                self.state = AcceptanceBehaviorState.FAILED
            elif self.volume_accumulated_in_zone > (baseline_vol * 1.1) or self.ticks_spent_in_state >= 3:
                self.state = AcceptanceBehaviorState.BUSINESS_DEVELOPING
        elif self.state == AcceptanceBehaviorState.BUSINESS_DEVELOPING:
            self.ticks_spent_in_state += 1
            self.volume_accumulated_in_zone += zone_volume
            if not is_inside:
                self.state = AcceptanceBehaviorState.ACCEPTED if (bar.close > lvn_high or bar.close < lvn_low) else AcceptanceBehaviorState.FAILED
            elif self.volume_accumulated_in_zone >= (baseline_vol * 2.0):
                self.state = AcceptanceBehaviorState.ACCEPTED
        elif self.state in (AcceptanceBehaviorState.ACCEPTED, AcceptanceBehaviorState.REJECTED):
            if not is_inside:
                self.state = AcceptanceBehaviorState.OUTSIDE
                self.ticks_spent_in_state = 0
                self.volume_accumulated_in_zone = 0.0
        elif self.state == AcceptanceBehaviorState.FAILED:
            self.state = AcceptanceBehaviorState.REJECTED if not is_inside else AcceptanceBehaviorState.TESTING

        return self.state

    def reset(self):
        self.state = AcceptanceBehaviorState.OUTSIDE
        self.ticks_spent_in_state = 0
        self.volume_accumulated_in_zone = 0.0


class AuctionClassificationEngine:
    def __init__(self):
        self.current_classification = AuctionClassification.UNCLASSIFIED

    def _is_genuine_initiative_split(self, current_obj: SessionAuctionObjects, prior_obj: Optional[SessionAuctionObjects]) -> bool:
        if prior_obj is None or prior_obj.vah <= 0:
            return False
        lower = current_obj.distributions.get("DIST_LOWER_VAL")
        upper = current_obj.distributions.get("DIST_UPPER_VAL")
        if lower is None or upper is None:
            return False

        origin_is_lower = lower.price_low <= prior_obj.vah and lower.price_high >= prior_obj.val
        new_extreme_is_upper = upper.price_low > prior_obj.vah
        origin_is_upper = upper.price_low <= prior_obj.vah and upper.price_high >= prior_obj.val
        new_extreme_is_lower = lower.price_high < prior_obj.val

        return (origin_is_lower and new_extreme_is_upper) or (origin_is_upper and new_extreme_is_lower)

    def classify_session_topology(self, is_first_bar: bool, bar: Candle, current_obj: SessionAuctionObjects,
                                   prior_obj: Optional[SessionAuctionObjects], config: StructuralConfig) -> AuctionClassification:
        if self.current_classification == AuctionClassification.OPENING_ROTATION and prior_obj:
            if current_obj.poc > prior_obj.vah or current_obj.poc < prior_obj.val:
                self.current_classification = AuctionClassification.UNCLASSIFIED

        if self.current_classification == AuctionClassification.DOUBLE_DISTRIBUTION:
            gap = current_obj.fair_value_gap
            if gap is None or len(current_obj.distributions) < 2:
                self.current_classification = AuctionClassification.UNCLASSIFIED
            elif gap.behavioral_state == AcceptanceBehaviorState.ACCEPTED:
                self.current_classification = AuctionClassification.UNCLASSIFIED

        if self.current_classification == AuctionClassification.UNCLASSIFIED:
            if is_first_bar and prior_obj:
                if prior_obj.vah > 0 and abs(bar.open - prior_obj.vah) / prior_obj.vah <= config.opening_proximity_pct:
                    self.current_classification = AuctionClassification.OPENING_ROTATION
                    return self.current_classification
            gap = current_obj.fair_value_gap
            if gap and gap.intent == RotationalIntent.INITIATIVE and self._is_genuine_initiative_split(current_obj, prior_obj):
                self.current_classification = AuctionClassification.DOUBLE_DISTRIBUTION
                return self.current_classification
            if prior_obj:
                mid = (current_obj.high + current_obj.low) / 2.0
                range_pct = (current_obj.high - current_obj.low) / mid if mid > 0 else 0.0
                if len(current_obj.distributions) <= 1 and range_pct <= config.balanced_range_max_pct:
                    self.current_classification = AuctionClassification.BALANCED_AUCTION
                    return self.current_classification

        return self.current_classification


class AuctionObserver:
    def __init__(self):
        self.current_state = InternalAuctionState.OBSERVING

    def observe(self, classification: AuctionClassification, current_obj: SessionAuctionObjects,
                prior_obj: Optional[SessionAuctionObjects], bar: Candle, atm_atr: float) -> ObserverAssessment:
        if classification == AuctionClassification.UNCLASSIFIED:
            self.current_state = InternalAuctionState.OBSERVING
            return ObserverAssessment(classification, self.current_state, None, False, "Context neutral. Accumulating distribution data.")

        if classification == AuctionClassification.OPENING_ROTATION and prior_obj:
            self.current_state = InternalAuctionState.ROTATION_UNDERWAY
            obj = AuctionObjective(
                objective_type=StructuralObjectiveType.PREVIOUS_POC,
                target_price=prior_obj.poc,
                invalidation_price=prior_obj.high + atm_atr if bar.close > prior_obj.poc else prior_obj.low - atm_atr,
            )
            return ObserverAssessment(classification, self.current_state, obj, True, "Opening node rejection confirmed. Target matches historical mean POC.")

        elif classification == AuctionClassification.DOUBLE_DISTRIBUTION and current_obj.fair_value_gap:
            fvg = current_obj.fair_value_gap
            if fvg.behavioral_state in (AcceptanceBehaviorState.ENTERED, AcceptanceBehaviorState.TESTING, AcceptanceBehaviorState.BUSINESS_DEVELOPING):
                self.current_state = InternalAuctionState.TESTING_ACCEPTANCE
                return ObserverAssessment(classification, self.current_state, None, False, "Price testing structural LVN liquidity gap. Neutral execution mode.")
            elif fvg.behavioral_state == AcceptanceBehaviorState.REJECTED:
                self.current_state = InternalAuctionState.ROTATION_UNDERWAY
                if "DIST_LOWER_VAL" in current_obj.distributions and "DIST_UPPER_VAL" in current_obj.distributions:
                    lower_poc = current_obj.distributions["DIST_LOWER_VAL"].peak_price
                    obj = AuctionObjective(
                        objective_type=StructuralObjectiveType.OPPOSING_DISTRIBUTION_POC,
                        target_price=lower_poc, invalidation_price=fvg.price_high + (atm_atr * 0.5),
                    )
                    return ObserverAssessment(classification, self.current_state, obj, True, "LVN structural rejection verified. Rotational destination active.")
            elif fvg.behavioral_state == AcceptanceBehaviorState.ACCEPTED:
                self.current_state = InternalAuctionState.STRUCTURAL_INVALIDATION
                return ObserverAssessment(classification, self.current_state, None, False, "LVN gap filled with volume. Distribution parameters collapsed.")

        elif classification == AuctionClassification.BALANCED_AUCTION:
            if bar.close <= current_obj.vah and bar.high >= current_obj.vah:
                self.current_state = InternalAuctionState.ROTATION_UNDERWAY
                obj = AuctionObjective(
                    objective_type=StructuralObjectiveType.SESSION_POC,
                    target_price=current_obj.poc, invalidation_price=current_obj.high + (atm_atr * 0.5),
                )
                return ObserverAssessment(classification, self.current_state, obj, True, "Responsive boundary defense confirmed at range ceiling.")

        self.current_state = InternalAuctionState.OBSERVING
        return ObserverAssessment(classification, self.current_state, None, False, "Awaiting valid structural confirmation vectors.")


class PlaybookLibrary:
    @staticmethod
    def extract_trade_plan(assessment: ObserverAssessment, current_bar: Candle) -> Optional[Tuple[float, float, float]]:
        if not assessment.is_eligible_for_trading or not assessment.objective:
            return None
        objective_price = assessment.objective.target_price
        invalidation_price = assessment.objective.invalidation_price
        entry_price = current_bar.close
        is_long = objective_price > entry_price
        if is_long and invalidation_price >= entry_price:
            return None
        if not is_long and invalidation_price <= entry_price:
            return None
        return entry_price, invalidation_price, objective_price


class VolumeProfileEngine:
    def __init__(self, tick_size: float, config: StructuralConfig):
        self.tick_size = tick_size
        self.config = config
        self.volume_by_price: Dict[float, float] = {}
        self.total_volume = 0.0
        self.session_high = float("-inf")
        self.session_low = float("inf")

    def snap(self, price: float) -> float:
        return round(round(price / self.tick_size) * self.tick_size, 5)

    def reset(self):
        self.volume_by_price.clear()
        self.total_volume = 0.0
        self.session_high = float("-inf")
        self.session_low = float("inf")

    def integrate_bar(self, bar: Candle):
        self.session_high = max(self.session_high, bar.high)
        self.session_low = min(self.session_low, bar.low)
        if bar.sub_footprint_deltas:
            for exact_price, volume_weight in bar.sub_footprint_deltas:
                snapped_p = self.snap(exact_price)
                self.volume_by_price[snapped_p] = self.volume_by_price.get(snapped_p, 0.0) + volume_weight
                self.total_volume += volume_weight
        else:
            price_span = max(bar.high - bar.low, self.tick_size)
            ticks_count = max(int(price_span / self.tick_size), 1)
            vol_per_tick = bar.volume / ticks_count
            for i in range(ticks_count):
                snapped_p = self.snap(bar.low + (i * self.tick_size))
                self.volume_by_price[snapped_p] = self.volume_by_price.get(snapped_p, 0.0) + vol_per_tick
                self.total_volume += vol_per_tick

    def compute_value_structures(self) -> Tuple[float, float, float]:
        if not self.volume_by_price:
            return 0.0, 0.0, 0.0
        poc = max(self.volume_by_price, key=self.volume_by_price.get)
        sorted_prices = sorted(self.volume_by_price.keys())
        poc_idx = sorted_prices.index(poc)
        lo_idx, hi_idx = poc_idx, poc_idx
        accumulated_vol = self.volume_by_price[poc]
        target_vol = self.total_volume * self.config.value_area_pct
        while accumulated_vol < target_vol and (lo_idx > 0 or hi_idx < len(sorted_prices) - 1):
            up_vol = self.volume_by_price[sorted_prices[hi_idx + 1]] if hi_idx < len(sorted_prices) - 1 else -1.0
            dn_vol = self.volume_by_price[sorted_prices[lo_idx - 1]] if lo_idx > 0 else -1.0
            if up_vol >= dn_vol and up_vol >= 0:
                hi_idx += 1
                accumulated_vol += up_vol
            elif dn_vol >= 0:
                lo_idx -= 1
                accumulated_vol += dn_vol
            else:
                break
        return poc, sorted_prices[hi_idx], sorted_prices[lo_idx]


class AuctionObjectEngine:
    def __init__(self, tick_size: float, config: StructuralConfig):
        self.tick_size = tick_size
        self.config = config
        self.hvn_timestamps: Dict[float, str] = {}

    def reset(self):
        self.hvn_timestamps.clear()

    def compile(self, profile: VolumeProfileEngine, behavior_state: AcceptanceBehaviorState,
                prior_obj: Optional[SessionAuctionObjects], current_timestamp: str = "") -> SessionAuctionObjects:
        poc, vah, val = profile.compute_value_structures()
        sorted_prices = sorted(profile.volume_by_price.keys())
        if len(sorted_prices) < 3:
            return SessionAuctionObjects(vah=vah, val=val, poc=poc, high=profile.session_high, low=profile.session_low, distributions={}, fair_value_gap=None)

        max_vol = max(profile.volume_by_price.values())
        hvns = []
        for i in range(len(sorted_prices)):
            v = profile.volume_by_price[sorted_prices[i]]
            left = profile.volume_by_price[sorted_prices[i - 1]] if i > 0 else v
            right = profile.volume_by_price[sorted_prices[i + 1]] if i < len(sorted_prices) - 1 else v
            if v >= left and v >= right and v >= max_vol * self.config.hvn_pct:
                price_snapped = sorted_prices[i]
                if price_snapped not in self.hvn_timestamps and current_timestamp:
                    self.hvn_timestamps[price_snapped] = current_timestamp
                ts = self.hvn_timestamps.get(price_snapped, current_timestamp if current_timestamp else None)
                hvns.append(VolumeNode(price_snapped, v, first_appeared_timestamp=ts))

        distribution_map: Dict[str, DistributionCluster] = {}
        fvg_obj = None

        if not hvns:
            dist_id = "DIST_SINGLE_CORE"
            distribution_map[dist_id] = DistributionCluster(dist_id, DistributionType.SINGLE, profile.session_low, profile.session_high, poc, profile.total_volume)
            return SessionAuctionObjects(vah=vah, val=val, poc=poc, high=profile.session_high, low=profile.session_low, distributions=distribution_map, fair_value_gap=None)

        clusters = [[hvns[0]]]
        for node in hvns[1:]:
            if node.price - clusters[-1][-1].price <= (self.tick_size * self.config.distribution_merge_ticks):
                clusters[-1].append(node)
            else:
                clusters.append([node])

        compiled_clusters = []
        for c in clusters:
            p_low, p_high = min(n.price for n in c), max(n.price for n in c)
            peak = max(c, key=lambda x: x.volume).price
            tot_v = sum(profile.volume_by_price[p] for p in profile.volume_by_price if p_low <= p <= p_high)
            compiled_clusters.append((p_low, p_high, peak, tot_v))

        by_volume_desc = sorted(compiled_clusters, key=lambda x: -x[3])

        if len(by_volume_desc) == 1:
            dist_id = "DIST_SINGLE_CORE"
            distribution_map[dist_id] = DistributionCluster(dist_id, DistributionType.SINGLE, by_volume_desc[0][0], by_volume_desc[0][1], by_volume_desc[0][2], by_volume_desc[0][3])
        elif len(by_volume_desc) >= 2:
            top_two_by_volume = sorted(by_volume_desc[:2], key=lambda x: x[2])
            lower_data, upper_data = top_two_by_volume[0], top_two_by_volume[1]
            id_lower, id_upper = "DIST_LOWER_VAL", "DIST_UPPER_VAL"
            distribution_map[id_lower] = DistributionCluster(id_lower, DistributionType.LOWER, lower_data[0], lower_data[1], lower_data[2], lower_data[3])
            distribution_map[id_upper] = DistributionCluster(id_upper, DistributionType.UPPER, upper_data[0], upper_data[1], upper_data[2], upper_data[3])
            for idx, extra in enumerate(by_volume_desc[2:]):
                extra_id = f"DIST_EXTRA_{idx+1}"
                distribution_map[extra_id] = DistributionCluster(extra_id, DistributionType.SINGLE, extra[0], extra[1], extra[2], extra[3])

            lvn_low = distribution_map[id_lower].price_high
            lvn_high = distribution_map[id_upper].price_low
            lvn_width = lvn_high - lvn_low
            lvn_center = lvn_low + (lvn_width / 2.0)

            intent = RotationalIntent.UNKNOWN
            if prior_obj:
                if profile.session_high > prior_obj.high and poc > prior_obj.poc:
                    intent = RotationalIntent.INITIATIVE
                elif profile.session_low < prior_obj.low and poc < prior_obj.poc:
                    intent = RotationalIntent.INITIATIVE
                else:
                    intent = RotationalIntent.RESPONSIVE

            fvg_obj = FairValueGap(
                upper_dist_id=id_upper, lower_dist_id=id_lower, price_low=lvn_low, price_high=lvn_high,
                lvn_center=lvn_center, lvn_width=lvn_width, behavioral_state=behavior_state, intent=intent,
            )

        return SessionAuctionObjects(vah=vah, val=val, poc=poc, high=profile.session_high, low=profile.session_low, distributions=distribution_map, fair_value_gap=fvg_obj)


class SessionManager:
    def __init__(self, tick_size: float, config: StructuralConfig):
        self.tick_size = tick_size
        self.config = config
        self.current_profile = VolumeProfileEngine(tick_size, config)
        self.object_engine = AuctionObjectEngine(tick_size, config)
        self.acceptance_engine = AuctionAcceptanceEngine()
        self.previous_objects: Optional[SessionAuctionObjects] = None
        self.current_session_id: Optional[str] = None
        self.rolling_volume_history: List[float] = []
        self._last_fvg_bounds: Optional[Tuple[float, float]] = None

    def get_baseline_volume(self) -> float:
        return sum(self.rolling_volume_history) / len(self.rolling_volume_history) if self.rolling_volume_history else 1.0

    def process_candle(self, bar: Candle) -> Tuple[SessionAuctionObjects, bool, bool]:
        is_new_session = False
        is_first_bar = False

        self.rolling_volume_history.append(bar.volume)
        if len(self.rolling_volume_history) > 60:
            self.rolling_volume_history.pop(0)

        if self.current_session_id is None:
            self.current_session_id = bar.session_id
            is_new_session = True
            is_first_bar = True
        elif bar.session_id != self.current_session_id:
            self.previous_objects = self.object_engine.compile(self.current_profile, AcceptanceBehaviorState.OUTSIDE, None)
            self.current_profile.reset()
            self.object_engine.reset()
            self.acceptance_engine.reset()
            self._last_fvg_bounds = None
            self.current_session_id = bar.session_id
            is_new_session = True
            is_first_bar = True

        self.current_profile.integrate_bar(bar)
        vol_baseline = self.get_baseline_volume()
        temp_obj = self.object_engine.compile(self.current_profile, AcceptanceBehaviorState.OUTSIDE, self.previous_objects, bar.timestamp)

        behavior_state = AcceptanceBehaviorState.OUTSIDE
        if temp_obj.fair_value_gap:
            bounds = (temp_obj.fair_value_gap.price_low, temp_obj.fair_value_gap.price_high)
            if self._last_fvg_bounds is not None:
                shifted = (abs(bounds[0] - self._last_fvg_bounds[0]) > self.tick_size * 2 or
                           abs(bounds[1] - self._last_fvg_bounds[1]) > self.tick_size * 2)
                if shifted:
                    self.acceptance_engine.reset()
            self._last_fvg_bounds = bounds
            behavior_state = self.acceptance_engine.process_auction_step(bar, bounds[0], bounds[1], vol_baseline)
        else:
            self._last_fvg_bounds = None

        final_objects = self.object_engine.compile(self.current_profile, behavior_state, self.previous_objects, bar.timestamp)
        return final_objects, is_new_session, is_first_bar


class VolatilityEngine:
    def __init__(self, period: int = 14):
        self.period = period
        self.history: List[float] = []
        self.prev_close: Optional[float] = None

    def update(self, bar: Candle) -> float:
        tr = (bar.high - bar.low) if self.prev_close is None else max(
            bar.high - bar.low, abs(bar.high - self.prev_close), abs(bar.low - self.prev_close))
        self.history.append(tr)
        if len(self.history) > self.period * 3:
            self.history.pop(0)
        self.prev_close = bar.close
        return sum(self.history[-self.period:]) / self.period if len(self.history) >= self.period else max(tr, 1.0)


# =============================================================================
# PART B — NEW in v4.5: architecture hardening
# =============================================================================

@dataclass(frozen=True)
class MarketSnapshot:
    tick_index: int
    bar: Candle
    current_objects: SessionAuctionObjects
    previous_objects: Optional[SessionAuctionObjects]
    is_new_session: bool
    is_first_bar: bool
    atr: float


class PositionState(str, Enum):
    PLANNED = "PLANNED"
    PENDING_ENTRY = "PENDING_ENTRY"
    OPEN = "OPEN"
    PENDING_EXIT = "PENDING_EXIT"
    CLOSED = "CLOSED"


ALLOWED_TRANSITIONS: Dict[PositionState, set] = {
    PositionState.PLANNED: {PositionState.PENDING_ENTRY, PositionState.CLOSED},
    PositionState.PENDING_ENTRY: {PositionState.OPEN, PositionState.CLOSED},
    PositionState.OPEN: {PositionState.PENDING_EXIT, PositionState.CLOSED},
    PositionState.PENDING_EXIT: {PositionState.CLOSED},
    PositionState.CLOSED: set(),
}


class IllegalTransitionError(Exception):
    pass


@dataclass(frozen=True)
class TradeThesis:
    thesis_id: str
    playbook_id: str
    auction_state: InternalAuctionState
    structural_entry: float
    structural_objective: float
    structural_invalidation: float
    session_id: str
    created_tick: int
    bias: str


@dataclass
class Position:
    position_id: str
    thesis: TradeThesis
    state: PositionState = PositionState.PLANNED
    quantity: float = 0.0
    exit_price: Optional[float] = None
    close_reason: Optional[str] = None

    def transition_to(self, new_state: PositionState):
        if new_state not in ALLOWED_TRANSITIONS[self.state]:
            raise IllegalTransitionError(
                f"Position {self.position_id}: illegal transition {self.state.value} -> {new_state.value}"
            )
        self.state = new_state


@dataclass(frozen=True)
class JournalEvent:
    tick_index: int
    event_type: str
    reason: str
    source_component: str
    related_position: Optional[str]
    related_session: Optional[str]


class EventJournal:
    def __init__(self):
        self.events: List[JournalEvent] = []

    def log(self, tick_index: int, event_type: str, reason: str, source_component: str,
            related_position: Optional[str] = None, related_session: Optional[str] = None):
        self.events.append(JournalEvent(tick_index, event_type, reason, source_component, related_position, related_session))

    def events_for_position(self, position_id: str) -> List[JournalEvent]:
        return [e for e in self.events if e.related_position == position_id]

    def has_duplicate_orders(self) -> bool:
        submitted = [e.related_position for e in self.events if e.event_type == "ENTRY_SUBMITTED"]
        return len(submitted) != len(set(submitted))


class BrokerGateway(ABC):
    @abstractmethod
    def get_live_equity(self) -> float: ...

    @abstractmethod
    def submit_entry(self, side: str, price: float, quantity: float) -> str: ...


class MockPaperBroker(BrokerGateway):
    def __init__(self, cash: float = 100_000.0):
        self.cash = cash

    def get_live_equity(self) -> float:
        return self.cash

    def submit_entry(self, side: str, price: float, quantity: float) -> str:
        return f"ord_{uuid.uuid4().hex[:8]}"


class PositionManager:
    EXIT_PRIORITY = ("THESIS_INVALIDATED", "STOP_HIT", "TARGET_HIT", "TIME_EXIT", "MANUAL_EXIT")

    def __init__(self, broker: BrokerGateway, journal: EventJournal, execution_config: ExecutionConfig, max_bars_held: int = 20):
        self.broker = broker
        self.journal = journal
        self.execution_config = execution_config
        self.max_bars_held = max_bars_held
        self.positions: Dict[str, Position] = {}
        self._bars_held: Dict[str, int] = {}
        self.run_count = 0

    def has_active_position(self) -> bool:
        return any(p.state in (PositionState.PLANNED, PositionState.PENDING_ENTRY, PositionState.OPEN, PositionState.PENDING_EXIT)
                   for p in self.positions.values())

    def open_planned_position(self, thesis: TradeThesis, tick_index: int) -> Position:
        position_id = f"pos_{uuid.uuid4().hex[:8]}"
        risk_pct = min(max(abs(thesis.structural_entry - thesis.structural_invalidation) / thesis.structural_entry,
                            self.execution_config.min_risk_pct), self.execution_config.max_risk_pct)
        quantity = (self.broker.get_live_equity() * risk_pct) / abs(thesis.structural_entry - thesis.structural_invalidation)

        position = Position(position_id=position_id, thesis=thesis, state=PositionState.PLANNED, quantity=quantity)
        self.positions[position_id] = position
        self._bars_held[position_id] = 0
        self.journal.log(tick_index, "POSITION_CREATED", f"Thesis {thesis.thesis_id} authorized", "PositionManager",
                          related_position=position_id, related_session=thesis.session_id)

        position.transition_to(PositionState.PENDING_ENTRY)
        order_id = self.broker.submit_entry(thesis.bias, thesis.structural_entry, quantity)
        self.journal.log(tick_index, "ENTRY_SUBMITTED", f"order={order_id}", "PositionManager",
                          related_position=position_id, related_session=thesis.session_id)
        return position

    def run_tick(self, snapshot: MarketSnapshot, assessment: Optional[ObserverAssessment]):
        self.run_count += 1
        bar = snapshot.bar

        for position in list(self.positions.values()):
            if position.state == PositionState.CLOSED:
                continue

            if position.state == PositionState.PENDING_ENTRY:
                position.transition_to(PositionState.OPEN)
                self.journal.log(snapshot.tick_index, "ENTRY_FILLED", "Paper fill at requested price", "PositionManager",
                                  related_position=position.position_id, related_session=position.thesis.session_id)
                continue

            if position.state == PositionState.OPEN:
                self._bars_held[position.position_id] = self._bars_held.get(position.position_id, 0) + 1
                self._evaluate_exit_priority(position, bar, snapshot.tick_index, assessment)

    def _evaluate_exit_priority(self, position: Position, bar: Candle, tick_index: int, assessment: Optional[ObserverAssessment]):
        thesis = position.thesis
        bias = thesis.bias

        thesis_invalidated = (
            assessment is not None and assessment.state == InternalAuctionState.STRUCTURAL_INVALIDATION
        ) or (
            bias == "LONG" and bar.close < thesis.structural_invalidation
        ) or (
            bias == "SHORT" and bar.close > thesis.structural_invalidation
        )
        if thesis_invalidated:
            self._close(position, bar.close, "THESIS_INVALIDATED", tick_index)
            return

        hit_stop = (bar.low <= thesis.structural_invalidation) if bias == "LONG" else (bar.high >= thesis.structural_invalidation)
        if hit_stop:
            self._close(position, thesis.structural_invalidation, "STOP_HIT", tick_index)
            return

        hit_target = (bar.high >= thesis.structural_objective) if bias == "LONG" else (bar.low <= thesis.structural_objective)
        if hit_target:
            self._close(position, thesis.structural_objective, "TARGET_HIT", tick_index)
            return

        if self._bars_held.get(position.position_id, 0) >= self.max_bars_held:
            self._close(position, bar.close, "TIME_EXIT", tick_index)
            return

    def _close(self, position: Position, exit_price: float, reason: str, tick_index: int):
        position.exit_price = exit_price
        position.close_reason = reason
        if position.state == PositionState.OPEN:
            position.transition_to(PositionState.PENDING_EXIT)
        position.transition_to(PositionState.CLOSED)
        self.journal.log(tick_index, f"POSITION_CLOSED", f"reason={reason} price={exit_price:.2f}", "PositionManager",
                          related_position=position.position_id, related_session=position.thesis.session_id)


class SystemGuardianViolation(Exception):
    pass


class SystemGuardian:
    def __init__(self, position_manager: PositionManager, journal: EventJournal):
        self.position_manager = position_manager
        self.journal = journal
        self._last_verified_run_count = 0

    def verify(self, tick_index: int):
        pm = self.position_manager

        if pm.run_count <= self._last_verified_run_count:
            raise SystemGuardianViolation(f"tick {tick_index}: Position Manager did not execute this tick")
        self._last_verified_run_count = pm.run_count

        active_by_session_playbook: Dict[Tuple[str, str], List[str]] = {}
        for pos in pm.positions.values():
            if pos.state == PositionState.CLOSED:
                continue
            key = (pos.thesis.session_id, pos.thesis.playbook_id)
            active_by_session_playbook.setdefault(key, []).append(pos.position_id)
        for key, ids in active_by_session_playbook.items():
            if len(ids) > 1:
                raise SystemGuardianViolation(f"tick {tick_index}: duplicate active positions for {key}: {ids}")

        for pos in pm.positions.values():
            if pos.state in (PositionState.OPEN, PositionState.PENDING_EXIT, PositionState.CLOSED):
                t = pos.thesis
                missing = [f for f in ("playbook_id", "structural_entry", "structural_objective",
                                       "structural_invalidation", "session_id") if getattr(t, f) in (None, "")]
                if missing:
                    raise SystemGuardianViolation(f"tick {tick_index}: position {pos.position_id} missing thesis fields: {missing}")

        if self.journal.has_duplicate_orders():
            raise SystemGuardianViolation(f"tick {tick_index}: duplicate entry orders detected in journal")

        for pos in pm.positions.values():
            if pos.state == PositionState.CLOSED:
                closed_events = [e for e in self.journal.events_for_position(pos.position_id) if e.event_type == "POSITION_CLOSED"]
                if not closed_events:
                    raise SystemGuardianViolation(f"tick {tick_index}: position {pos.position_id} is CLOSED with no journal record")


class TradeAuthorization:
    @staticmethod
    def authorize(assessment: ObserverAssessment, snapshot: MarketSnapshot, playbook_id: str,
                   journal: EventJournal) -> Optional[TradeThesis]:
        plan = PlaybookLibrary.extract_trade_plan(assessment, snapshot.bar)
        if plan is None:
            return None
        entry, invalidation, objective = plan
        bias = "LONG" if objective > entry else "SHORT"
        thesis = TradeThesis(
            thesis_id=f"th_{uuid.uuid4().hex[:8]}", playbook_id=playbook_id, auction_state=assessment.state,
            structural_entry=entry, structural_objective=objective, structural_invalidation=invalidation,
            session_id=snapshot.bar.session_id, created_tick=snapshot.tick_index, bias=bias,
        )
        journal.log(snapshot.tick_index, "TRADE_AUTHORIZED", assessment.reasoning, "TradeAuthorization",
                    related_session=snapshot.bar.session_id)
        return thesis


class Scheduler:
    def __init__(self, tick_size: float, structural_config: StructuralConfig, execution_config: ExecutionConfig):
        self.structural_config = structural_config
        self.session_manager = SessionManager(tick_size, structural_config)
        self.volatility_engine = VolatilityEngine(period=structural_config.atr_period)
        self.classification_engine = AuctionClassificationEngine()
        self.observer = AuctionObserver()
        self.journal = EventJournal()
        self.broker = MockPaperBroker()
        self.position_manager = PositionManager(self.broker, self.journal, execution_config)
        self.guardian = SystemGuardian(self.position_manager, self.journal)
        self._tick_index = 0
        self._processed_bar_keys: set = set()

    def process_tick(self, bar: Candle, playbook_id: str = "STATE_DRIVEN_REVERSION") -> MarketSnapshot:
        atr = self.volatility_engine.update(bar)
        current_objects, is_new_session, is_first_bar = self.session_manager.process_candle(bar)
        snapshot = MarketSnapshot(
            tick_index=self._tick_index, bar=bar, current_objects=current_objects,
            previous_objects=self.session_manager.previous_objects, is_new_session=is_new_session,
            is_first_bar=is_first_bar, atr=atr,
        )
        self._tick_index += 1

        latest_assessment = getattr(self, "_latest_assessment", None)
        self.position_manager.run_tick(snapshot, latest_assessment)

        self.guardian.verify(snapshot.tick_index)

        bar_key = (bar.session_id, bar.timestamp)
        if bar_key in self._processed_bar_keys:
            return snapshot

        active_classification = self.classification_engine.classify_session_topology(
            is_first_bar, bar, current_objects, self.session_manager.previous_objects, self.structural_config
        )
        assessment = self.observer.observe(active_classification, current_objects, self.session_manager.previous_objects, bar, atr)
        self._latest_assessment = assessment
        self.journal.log(snapshot.tick_index, "AUCTION_CLASSIFIED", assessment.reasoning, "AuctionStateEngine",
                          related_session=bar.session_id)

        if assessment.is_eligible_for_trading and not self.position_manager.has_active_position():
            self.journal.log(snapshot.tick_index, "PLAYBOOK_ACTIVATED", assessment.reasoning, "PlaybookEngine",
                              related_session=bar.session_id)
            thesis = TradeAuthorization.authorize(assessment, snapshot, playbook_id, self.journal)
            if thesis is not None:
                self.position_manager.open_planned_position(thesis, snapshot.tick_index)

        self._processed_bar_keys.add(bar_key)
        return snapshot


class ReplayCertificationFailure(Exception):
    pass


class ReplayCertifier:
    def certify(self, candles: List[Candle], tick_size: float, structural_config: StructuralConfig,
                execution_config: ExecutionConfig) -> Scheduler:
        scheduler = Scheduler(tick_size, structural_config, execution_config)
        for bar in candles:
            scheduler.process_tick(bar)

        pm = scheduler.position_manager
        failures = []

        if pm.run_count != len(candles):
            failures.append(f"Position Manager ran {pm.run_count} times but there were {len(candles)} ticks")

        for pos in pm.positions.values():
            if pos.state not in (PositionState.CLOSED,):
                if pos.state == PositionState.PLANNED:
                    continue
                failures.append(f"Position {pos.position_id} ended replay in non-terminal state {pos.state.value} (orphaned)")

        if scheduler.journal.has_duplicate_orders():
            failures.append("Duplicate entry orders found in journal")

        for pos in pm.positions.values():
            if pos.state == PositionState.CLOSED:
                events = [e.event_type for e in scheduler.journal.events_for_position(pos.position_id)]
                if "POSITION_CLOSED" not in events:
                    failures.append(f"Position {pos.position_id} closed without a journal record")

        if failures:
            raise ReplayCertificationFailure("REPLAY FAILED:\n  " + "\n  ".join(failures))

        return scheduler


# =============================================================================
# Self-tests
# =============================================================================

def run_self_tests():
    print("Running self-tests...")

    thesis = TradeThesis("th1", "P1", InternalAuctionState.ROTATION_UNDERWAY, 100.0, 110.0, 95.0, "S1", 0, "LONG")
    pos = Position("p1", thesis, state=PositionState.CLOSED)
    try:
        pos.transition_to(PositionState.OPEN)
        raise AssertionError("FAIL: illegal transition CLOSED -> OPEN was not rejected")
    except IllegalTransitionError:
        print("  [PASS] Illegal transition CLOSED -> OPEN raises IllegalTransitionError")

    pos2 = Position("p2", thesis, state=PositionState.OPEN)
    try:
        pos2.transition_to(PositionState.PLANNED)
        raise AssertionError("FAIL: illegal transition OPEN -> PLANNED was not rejected")
    except IllegalTransitionError:
        print("  [PASS] Illegal transition OPEN -> PLANNED raises IllegalTransitionError")

    cfg_s, cfg_e = StructuralConfig(), ExecutionConfig()
    sched = Scheduler(1.0, cfg_s, cfg_e)
    c1 = Candle("t1", "SESS_X", 100, 101, 99, 100, 500)
    sched.process_tick(c1)
    run_count_after_first = sched.position_manager.run_count
    sched.process_tick(c1)
    assert sched.position_manager.run_count == run_count_after_first + 1, \
        "FAIL: Position Manager did not execute on a re-triggered/duplicate-session tick"
    print("  [PASS] Position Manager executes on every tick, even a duplicate-session re-trigger")

    journal = EventJournal()
    broker = MockPaperBroker()
    pm = PositionManager(broker, journal, cfg_e)
    thesis3 = TradeThesis("th3", "P1", InternalAuctionState.ROTATION_UNDERWAY, 100.0, 110.0, 98.0, "S1", 0, "LONG")
    pos3 = pm.open_planned_position(thesis3, tick_index=0)
    snap3 = MarketSnapshot(1, Candle("t2", "S1", 100, 100, 90, 95, 500),
                            SessionAuctionObjects(100, 90, 95, 100, 90, {}, None), None, False, False, 1.0)
    pm.run_tick(snap3, None)
    bad_assessment = ObserverAssessment(AuctionClassification.DOUBLE_DISTRIBUTION, InternalAuctionState.STRUCTURAL_INVALIDATION, None, False, "collapsed")
    snap4 = MarketSnapshot(2, Candle("t3", "S1", 95, 96, 80, 85, 500),
                            SessionAuctionObjects(100, 90, 95, 100, 80, {}, None), None, False, False, 1.0)
    pm.run_tick(snap4, bad_assessment)
    assert pos3.close_reason == "THESIS_INVALIDATED", f"FAIL: expected THESIS_INVALIDATED, got {pos3.close_reason}"
    print("  [PASS] Exit priority: thesis invalidation takes precedence over stop when both apply")

    journal5 = EventJournal()
    pm5 = PositionManager(MockPaperBroker(), journal5, cfg_e)
    guardian5 = SystemGuardian(pm5, journal5)
    thesis5 = TradeThesis("th5", "P1", InternalAuctionState.ROTATION_UNDERWAY, 100.0, 110.0, 95.0, "S1", 0, "LONG")
    pos5 = pm5.open_planned_position(thesis5, tick_index=0)
    pos5.state = PositionState.OPEN
    pm5.run_count += 1
    guardian5.verify(1)
    dup = Position("p_dup", thesis5, state=PositionState.OPEN, quantity=1.0)
    pm5.positions[dup.position_id] = dup
    pm5.run_count += 1
    try:
        guardian5.verify(2)
        raise AssertionError("FAIL: Guardian did not catch duplicate active positions")
    except SystemGuardianViolation:
        print("  [PASS] System Guardian catches duplicate active positions and raises")

    def build_dataset():
        return [
            Candle("09:30", "SESS_D", 100.0, 102.0, 99.0, 101.0, 1000),
            Candle("10:00", "SESS_D", 101.0, 103.0, 100.0, 102.5, 1200),
            Candle("10:30", "SESS_D", 102.5, 104.0, 101.0, 103.0, 900),
        ]
    sched_a = Scheduler(0.5, StructuralConfig(), ExecutionConfig())
    sched_b = Scheduler(0.5, StructuralConfig(), ExecutionConfig())
    for bar in build_dataset():
        sched_a.process_tick(bar)
    for bar in build_dataset():
        sched_b.process_tick(bar)
    events_a = [(e.event_type, e.reason, e.source_component) for e in sched_a.journal.events]
    events_b = [(e.event_type, e.reason, e.source_component) for e in sched_b.journal.events]
    assert events_a == events_b, "FAIL: identical input produced different journals — non-deterministic"
    print("  [PASS] Identical input produces an identical journal across independent Scheduler instances")

    certifier = ReplayCertifier()
    certifier.certify(build_dataset(), 0.5, StructuralConfig(), ExecutionConfig())
    print("  [PASS] Replay Certification passes on a clean dataset")

    sched7 = Scheduler(1.0, StructuralConfig(), ExecutionConfig())
    c7 = Candle("09:30", "SESS_DUP", 100, 101, 99, 100, 500)
    sched7.process_tick(c7)
    count_after_first = len(sched7.journal.events)
    sched7.process_tick(c7)
    count_after_second = len(sched7.journal.events)
    assert count_after_second == count_after_first, \
        f"FAIL: re-processing an identical bar duplicated journal entries ({count_after_first} -> {count_after_second})"
    print("  [PASS] Re-triggering an identical bar no longer duplicates journal entries")

    c7b = Candle("10:00", "SESS_DUP", 100, 102, 99, 101, 600)
    sched7.process_tick(c7b)
    assert len(sched7.journal.events) > count_after_second, \
        "FAIL: a legitimate new bar in an ongoing session was incorrectly skipped"
    print("  [PASS] A legitimate new bar within an ongoing session is never blocked")

    cfg8 = StructuralConfig(hvn_pct=0.5, distribution_merge_ticks=2)
    prev_profile8 = VolumeProfileEngine(1.0, cfg8)
    for p in range(95, 106):
        prev_profile8.volume_by_price[float(p)] = 300.0
    prev_profile8.volume_by_price[100.0] = 900.0
    prev_profile8.total_volume = sum(prev_profile8.volume_by_price.values())
    prev_profile8.session_high, prev_profile8.session_low = 105, 95
    prev_obj8 = AuctionObjectEngine(1.0, cfg8).compile(prev_profile8, AcceptanceBehaviorState.OUTSIDE, None)

    today_profile8 = VolumeProfileEngine(1.0, cfg8)
    for p in range(96, 100):
        today_profile8.volume_by_price[float(p)] = 300.0
    today_profile8.volume_by_price[97.0] = 900.0
    for p in range(101, 105):
        today_profile8.volume_by_price[float(p)] = 300.0
    today_profile8.volume_by_price[103.0] = 850.0
    today_profile8.total_volume = sum(today_profile8.volume_by_price.values())
    today_profile8.session_high, today_profile8.session_low = 104, 96
    today_obj8 = AuctionObjectEngine(1.0, cfg8).compile(today_profile8, AcceptanceBehaviorState.OUTSIDE, prev_obj8)

    ce8 = AuctionClassificationEngine()
    result8 = ce8.classify_session_topology(False, Candle("t", "SESS_TODAY", 100, 101, 99, 100, 500), today_obj8, prev_obj8, cfg8)
    assert result8 != AuctionClassification.DOUBLE_DISTRIBUTION, \
        f"FAIL: Double Distribution fired on a purely responsive/choppy profile that never left value"
    print("  [PASS] Double Distribution no longer fires on a responsive/choppy structure that stayed inside value")

    cfg9 = StructuralConfig(hvn_pct=0.5, distribution_merge_ticks=2)
    prev_profile9 = VolumeProfileEngine(1.0, cfg9)
    for p in range(95, 106):
        prev_profile9.volume_by_price[float(p)] = 300.0
    prev_profile9.volume_by_price[100.0] = 900.0
    prev_profile9.total_volume = sum(prev_profile9.volume_by_price.values())
    prev_profile9.session_high, prev_profile9.session_low = 105, 95
    prev_obj9 = AuctionObjectEngine(1.0, cfg9).compile(prev_profile9, AcceptanceBehaviorState.OUTSIDE, None)

    today_profile9 = VolumeProfileEngine(1.0, cfg9)
    for p in range(97, 104):
        today_profile9.volume_by_price[float(p)] = 300.0
    today_profile9.volume_by_price[100.0] = 900.0
    for p in range(85, 97):
        today_profile9.volume_by_price[float(p)] = 40.0
    for p in range(75, 82):
        today_profile9.volume_by_price[float(p)] = 300.0
    today_profile9.volume_by_price[78.0] = 950.0
    today_profile9.total_volume = sum(today_profile9.volume_by_price.values())
    today_profile9.session_high, today_profile9.session_low = 103, 75
    today_obj9 = AuctionObjectEngine(1.0, cfg9).compile(today_profile9, AcceptanceBehaviorState.OUTSIDE, prev_obj9)

    ce9 = AuctionClassificationEngine()
    result9 = ce9.classify_session_topology(False, Candle("t", "SESS_INIT", 100, 101, 99, 100, 500), today_obj9, prev_obj9, cfg9)
    assert result9 == AuctionClassification.DOUBLE_DISTRIBUTION, \
        f"FAIL: a genuine initiative Double Distribution Day was not recognized, got {result9}"
    print("  [PASS] A genuine initiative Double Distribution (price initiates from value, forms a new distribution beyond it) still fires correctly")

    # --- Test 10: HVN creation timestamp bookkeeping verification ---
    cfg10 = StructuralConfig(hvn_pct=0.5)
    obj_engine10 = AuctionObjectEngine(1.0, cfg10)
    profile10 = VolumeProfileEngine(1.0, cfg10)
    profile10.volume_by_price[100.0] = 1000.0
    profile10.session_high, profile10.session_low = 105, 95
    
    # Check that compiler notes and maps first appearance
    res10 = obj_engine10.compile(profile10, AcceptanceBehaviorState.OUTSIDE, None, current_timestamp="09:30")
    core_hvn = [node for node in res10.distributions.values() or []]
    assert 100.0 in obj_engine10.hvn_timestamps, "FAIL: Snapshotted HVN price not added to tracking dictionary"
    assert obj_engine10.hvn_timestamps[100.0] == "09:30", "FAIL: Wrong creation timestamp tracked"
    
    # Ensure subsequent bars preserve original timestamp even if called later
    res10_lat = obj_engine10.compile(profile10, AcceptanceBehaviorState.OUTSIDE, None, current_timestamp="09:45")
    assert obj_engine10.hvn_timestamps[100.0] == "09:30", "FAIL: Subsequent ticks corrupted historical origin timestamp"
    print("  [PASS] HVN Bookkeeping: creation timestamps correctly tracked and historically invariant")

    print("All self-tests passed.\n")


if __name__ == "__main__":
    run_self_tests()

    print("=== AUCTIONOS V4.5 — RELIABILITY-HARDENED PAPER RUNTIME ===\n")

    structural_config = StructuralConfig()
    execution_config = ExecutionConfig()

    footprint_open = tuple((60000.0 + (i * 10), 1500.0) for i in range(20))
    footprint_test = tuple((60180.0 + (i * 5), 4500.0) for i in range(5))

    feed = [
        Candle("09:30", "SESS_01", 60000.0, 60200.0, 59900.0, 60150.0, 50000, sub_footprint_deltas=footprint_open),
        Candle("09:45", "SESS_01", 60150.0, 60250.0, 60100.0, 60220.0, 65000, sub_footprint_deltas=footprint_test),
        Candle("10:00", "SESS_01", 60220.0, 60300.0, 59800.0, 59850.0, 95000),
    ]

    scheduler = Scheduler(tick_size=0.50, structural_config=structural_config, execution_config=execution_config)
    for candle in feed:
        snapshot = scheduler.process_tick(candle)
        print(f"[{candle.timestamp}] classification={scheduler.classification_engine.current_classification.value} "
              f"positions={len(scheduler.position_manager.positions)}")

    print(f"\nGuardian checks passed every tick: {scheduler.guardian._last_verified_run_count} ticks verified")
    print(f"Total journal events: {len(scheduler.journal.events)}")
    for e in scheduler.journal.events:
        print(f"  tick={e.tick_index:<3} {e.event_type:<20} [{e.source_component}] {e.reason}")

    print("\n=== Certifying this exact feed via ReplayCertifier ===")
    ReplayCertifier().certify(feed, 0.50, structural_config, execution_config)
    print("REPLAY CERTIFIED — no orphaned positions, no duplicate orders, no illegal transitions, journal consistent.")