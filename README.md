# mt5-risk-lot-calculator

A small lot-size calculator for MetaTrader 5, written in Python by TequilaDev.

I wrote it to size trades for my own bots. You tell it how much of the account you're willing to lose, where your stop is, and it gives you the lot. The part I cared about: it counts spread, commission and slippage in that loss, because a calculator that ignores them quietly makes you risk more than you think.

It also never rounds the lot up. If the smallest lot your broker allows would already risk more than you asked for, it returns 0 and tells you why. It doesn't sneak you into a bigger trade.

New to it? Read [GUIDE.md](GUIDE.md), it walks through the first run step by step.

## The spread thing

A buy fills at the ask, but the stop is hit when the bid reaches it. A sell fills at the bid and gets stopped when the ask reaches the stop. So the real distance to your stop starts at the fill price, not at the price on your chart. Measure from the chart and you lose a spread's worth of risk without noticing.

Gold-like example, 50,000 account, risk 0.20% (so 100), bid 2650.00, ask 2650.30, buy with the stop at 2645.00:

| How you measure | Distance | Lot | What you lose if the stop hits |
|---|---|---|---|
| From the bid | 5.00 | 0.20 | 106, over your 100 |
| From the real fill (this tool) | 5.30 | 0.18 | 95.40 |

## Install

```bash
git clone https://github.com/sebastiansocials31-lang/mt5-risk-lot-calculator
cd mt5-risk-lot-calculator
pip install -e .            # the calculator alone, no dependencies
pip install -e ".[mt5]"     # plus the MetaTrader5 package (Windows only)
```

## Quick use

With MT5 open and logged in, this reads the live price, your equity, the contract data and your margin by itself:

```bash
risklot --side buy --risk 0.20 --stop 2645.00 --tp 2660.00 --symbol XAUUSD --commission-auto
```

No MT5 on the machine? Type the numbers yourself:

```bash
risklot --side buy --risk 0.20 --stop 2645.00 --balance 50000 \
        --bid 2650.00 --ask 2650.30 --tick-size 0.01 --tick-value 1.0 --commission 7
```

Add `--json` and you get something a bot can parse.

## Commission: use your own number

MT5 doesn't tell programs what commission your account type charges, so the calculator can't guess it. Raw accounts usually charge per lot, Standard accounts usually charge nothing (the cost is in the spread). The 7 in the examples is only an example.

The easy way is to let it read what you really paid:

```bash
risklot-commission --days 90
```

That prints commission per lot (round turn) per symbol and per magic number, so you see it bot by bot. Then either pass that number with `--commission`, or add `--commission-auto` to `risklot` and it does it for you. Closed trades only, open ones haven't paid their full commission yet.

## Using it inside a bot

```python
from risklot import SymbolSpec, size_position

spec = SymbolSpec(tick_size=0.01, tick_value=1.0,
                  volume_min=0.01, volume_max=100.0, volume_step=0.01)

plan = size_position(
    balance=50_000, risk_pct=0.20, side="buy",
    bid=2650.00, ask=2650.30, stop=2645.00, spec=spec,
    take_profit=2660.00,
    commission_per_lot=7.0,
    slippage_ticks=5,
    free_margin=45_000, margin_per_lot=2_000,
)

if plan.lot > 0 and not plan.warnings:
    print("send order for", plan.lot, "lots")
else:
    print("skip:", plan.notes, plan.warnings)
```

In a live bot, get the spec and quote from `risklot.mt5_helper.fetch_market_state("XAUUSD")` instead of typing them.

## What comes back

| Field | Meaning |
|---|---|
| `lot` | Final lot. 0.0 means don't trade. |
| `entry` | Real fill: ask for buys, bid for sells |
| `risk_actual` | Planned loss at that lot, costs included. Never above your target. |
| `net_rr` | Reward to risk after costs (needs a take profit) |
| `breakeven_win_rate` | Win rate in % you need just to not lose, after costs |
| `notes` | `capped_at_volume_max`, `limited_by_margin`, `below_volume_min ...` |
| `warnings` | Spread too wide, take profit doesn't pay the costs, tick value mismatch |

The math behind it:

```
entry         = ask (buy) or bid (sell)
loss_per_lot  = distance to stop / tick_size * tick_value + commission + slippage
lot           = floor(risk_amount / loss_per_lot to the volume step)
lot           = min(lot, volume_max, free_margin * usage / margin_per_lot)
break-even %  = loss / (loss + profit)
```

## Options

| Option | What it does |
|---|---|
| `--commission` | Round-turn commission per 1.0 lot, in account currency |
| `--commission-auto` | Take the commission from your own trade history (live mode) |
| `--magic` | With `--commission-auto`, only count one bot |
| `--slippage-ticks` | Slippage you want to allow for on each fill, in ticks |
| `--margin-usage` | Share of free margin you allow, default 0.8 |
| `--max-spread-pct` | Warn when the spread is above this % of the stop distance, default 10 |

## Live mode checks itself

In live mode it asks MT5 to price the same move with `order_calc_profit` and compares it with its own tick math. If they differ by more than 2% you get a warning, which usually means the symbol's tick value isn't what you think it is.

## Things that can still bite you

- It sizes the planned loss. Gaps, requotes and slippage worse than you allowed for can lose more.
- Live mode needs the `MetaTrader5` package, so Windows, with the terminal open and logged in. If the market is closed the quote can be stale.
- It doesn't know your prop firm's rules (daily loss, max drawdown). That's a different layer.
- I've tested the logic against a fake terminal, not against every broker. Try it on a demo first and compare the lot with what you'd calculate by hand.

Not financial advice, use it at your own risk.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT, see `LICENSE`.
