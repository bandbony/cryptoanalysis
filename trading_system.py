#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import Dict, List, Literal, Tuple

Market = Literal["spot", "futures", "options", "polymarket"]
Side = Literal["buy", "sell"]


@dataclass
class Signal:
    market: Market
    symbol: str
    side: Side
    entry: float
    stop: float
    confidence: float
    leverage: float = 1.0


@dataclass
class RiskConfig:
    risk_per_trade: float = 0.01      # 1% equity max per trade
    daily_loss_limit: float = 0.02    # 2% equity max daily loss
    weekly_dd_limit: float = 0.05     # 5% max weekly drawdown
    max_leverage: float = 3.0
    max_correlated_positions: int = 3


@dataclass
class PortfolioConfig:
    buckets: Dict[Market, float]


DEFAULT_BUCKETS: Dict[Market, float] = {
    "spot": 0.50,
    "futures": 0.20,
    "options": 0.20,
    "polymarket": 0.10,
}


class RiskManager:
    def __init__(self, equity: float, config: RiskConfig):
        self.start_equity = equity
        self.equity = equity
        self.config = config
        self.realized_pnl_today = 0.0
        self.peak_equity_week = equity

    def can_trade(self) -> Tuple[bool, str]:
        if abs(self.realized_pnl_today) >= self.start_equity * self.config.daily_loss_limit and self.realized_pnl_today < 0:
            return False, "daily_loss_limit_reached"

        dd = (self.peak_equity_week - self.equity) / max(self.peak_equity_week, 1e-9)
        if dd >= self.config.weekly_dd_limit:
            return False, "weekly_drawdown_limit_reached"

        return True, "ok"

    def max_risk_dollars(self) -> float:
        return self.equity * self.config.risk_per_trade

    def register_closed_pnl(self, pnl: float) -> None:
        self.realized_pnl_today += pnl
        self.equity += pnl
        if self.equity > self.peak_equity_week:
            self.peak_equity_week = self.equity


class PositionSizer:
    @staticmethod
    def size_by_stop(max_risk_dollars: float, entry: float, stop: float) -> float:
        stop_distance = abs(entry - stop)
        if stop_distance <= 0:
            return 0.0
        return max_risk_dollars / stop_distance


class TradingSystem:
    def __init__(self, capital: float, risk_cfg: RiskConfig, portfolio_cfg: PortfolioConfig):
        self.capital = capital
        self.risk = RiskManager(capital, risk_cfg)
        self.portfolio_cfg = portfolio_cfg
        self.open_positions: List[dict] = []

    def _bucket_capital(self, market: Market) -> float:
        return self.risk.equity * self.portfolio_cfg.buckets[market]

    def _market_exposure(self, market: Market) -> float:
        return sum(pos["notional"] for pos in self.open_positions if pos["market"] == market)

    def process_signal(self, signal: Signal, last_price: float) -> dict:
        ok, reason = self.risk.can_trade()
        if not ok:
            return {"status": "rejected", "reason": reason, "symbol": signal.symbol}

        if signal.market == "futures" and signal.leverage > self.risk.config.max_leverage:
            return {
                "status": "rejected",
                "reason": f"leverage>{self.risk.config.max_leverage}",
                "symbol": signal.symbol,
            }

        max_risk = self.risk.max_risk_dollars() * max(min(signal.confidence, 1.0), 0.1)
        qty = PositionSizer.size_by_stop(max_risk, signal.entry, signal.stop)
        notional = qty * signal.entry

        bucket_cap = self._bucket_capital(signal.market)
        if self._market_exposure(signal.market) + notional > bucket_cap:
            return {
                "status": "rejected",
                "reason": "bucket_limit_exceeded",
                "symbol": signal.symbol,
                "requested_notional": round(notional, 2),
                "bucket_remaining": round(max(bucket_cap - self._market_exposure(signal.market), 0.0), 2),
            }

        # basic correlation guard: same base (e.g., BTC*) counts together
        base = signal.symbol.split("-")[0][:3]
        corr_count = sum(1 for p in self.open_positions if p.get("base") == base)
        if corr_count >= self.risk.config.max_correlated_positions:
            return {"status": "rejected", "reason": "max_correlated_positions", "symbol": signal.symbol}

        side_mult = 1 if signal.side == "buy" else -1
        position = {
            "market": signal.market,
            "symbol": signal.symbol,
            "base": base,
            "side": signal.side,
            "qty": qty,
            "entry": signal.entry,
            "stop": signal.stop,
            "mark": last_price,
            "leverage": signal.leverage,
            "notional": notional * (signal.leverage if signal.market == "futures" else 1.0),
            "unrealized": qty * (last_price - signal.entry) * side_mult,
        }
        self.open_positions.append(position)

        return {
            "status": "accepted",
            "symbol": signal.symbol,
            "market": signal.market,
            "qty": round(qty, 6),
            "notional": round(position["notional"], 2),
            "risk_dollars": round(max_risk, 2),
        }

    def summary(self) -> dict:
        return {
            "equity": round(self.risk.equity, 2),
            "open_positions": len(self.open_positions),
            "market_exposures": {
                m: round(self._market_exposure(m), 2) for m in self.portfolio_cfg.buckets
            },
            "risk": {
                "daily_realized_pnl": round(self.risk.realized_pnl_today, 2),
                "max_risk_per_trade": round(self.risk.max_risk_dollars(), 2),
            },
        }


def load_signals(path: str) -> List[Signal]:
    raw = json.loads(open(path, "r", encoding="utf-8").read())
    signals = []
    for s in raw:
        signals.append(
            Signal(
                market=s["market"],
                symbol=s["symbol"],
                side=s["side"],
                entry=float(s["entry"]),
                stop=float(s["stop"]),
                confidence=float(s.get("confidence", 0.5)),
                leverage=float(s.get("leverage", 1.0)),
            )
        )
    return signals


def load_prices(path: str) -> Dict[str, float]:
    raw = json.loads(open(path, "r", encoding="utf-8").read())
    return {k: float(v) for k, v in raw.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Risk-managed multi-market crypto system")
    parser.add_argument("--capital", type=float, required=True)
    parser.add_argument("--signals", type=str, required=True)
    parser.add_argument("--prices", type=str, required=True)
    args = parser.parse_args()

    risk_cfg = RiskConfig()
    portfolio_cfg = PortfolioConfig(DEFAULT_BUCKETS)
    system = TradingSystem(args.capital, risk_cfg, portfolio_cfg)

    signals = load_signals(args.signals)
    prices = load_prices(args.prices)

    decisions = []
    for s in signals:
        last_price = prices.get(s.symbol, s.entry)
        decisions.append(system.process_signal(s, last_price))

    print(json.dumps({"decisions": decisions, "summary": system.summary()}, indent=2))


if __name__ == "__main__":
    main()
