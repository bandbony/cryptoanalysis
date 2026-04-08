# Crypto Multi-Market Risk-Managed System

A practical Python implementation of a **2-month, risk-managed trading framework** across:
- Spot
- Futures
- Options
- Polymarket

## What it does
- Uses fixed portfolio buckets (`spot/futures/options/polymarket`).
- Enforces strict risk rules (risk per trade, daily stop, weekly drawdown stop).
- Converts strategy signals into executable position sizes.
- Logs decisions and can run in paper mode.

## Quick start
```bash
python3 trading_system.py --capital 10000 --signals examples/signals.json --prices examples/prices.json
```

## Example output
- Accepted/rejected orders
- Position size per market
- Risk usage summary

## Notes
- This is a framework for execution logic and risk controls, **not financial advice**.
- Connect your own exchange/data adapters for production use.
