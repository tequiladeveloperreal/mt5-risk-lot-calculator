# First run, step by step

This takes about 15 minutes. Do it on a demo account.

## 1. Get it running

You need Python 3.9 or newer. On the Windows machine where MT5 runs:

```bash
git clone https://github.com/sebastiansocials31-lang/mt5-risk-lot-calculator
cd mt5-risk-lot-calculator
pip install -e ".[mt5]"
```

Check it works without touching MT5:

```bash
python -m unittest discover -s tests
```

You should see `OK`.

## 2. Try it with typed numbers first

This doesn't need MT5. It's the quickest way to see what the output looks like:

```bash
risklot --side buy --risk 0.20 --stop 2645.00 --balance 50000 --bid 2650.00 --ask 2650.30 --tick-size 0.01 --tick-value 1.0
```

Read the lines one by one:

- **Lot size** is what you'd trade.
- **Entry (real fill)** is the ask for a buy. Note it's higher than the bid.
- **Planned loss** is what you lose if the stop is hit, costs included. It should be at or under **Risk target**.

## 3. Find out your real commission

Open MT5, log into your account and let some trades close first (the bots count). Then:

```bash
risklot-commission --days 90
```

You get one row per symbol and magic number. The last column is the commission per lot, round turn. If it's `0.00` your account charges none and the cost sits in the spread.

Magic number is the ID your bot puts on its orders. If you don't know it, it's in the History tab of MT5 (add the Magic column) or in your bot's code.

## 4. Run it live

With MT5 open and logged in:

```bash
risklot --side buy --risk 0.25 --stop 2645.00 --symbol XAUUSD --commission-auto --magic 111
```

Replace `111` with your bot's magic number, or drop `--magic` to average all bots on the symbol.

It reads the quote, your equity, the lot limits and your free margin from the terminal. At the bottom check there's no `WARNING` line. If there is, read it before doing anything else.

## 5. Check it against MT5 by hand

Do this once on the demo, it's worth it. Open a trade with the lot the tool gave you and the same stop. Once the position is open, the stop line on the chart shows the loss in money. It should match the planned loss within a few cents (MT5 doesn't know about your slippage allowance or commission, so add those to compare).

If it doesn't match, don't use it for real money yet. Open an issue with the symbol and the numbers.

## 6. Put it in a bot

```python
from risklot import size_position
from risklot.mt5_helper import fetch_market_state

st = fetch_market_state("XAUUSD")
margin = {}
if st.margin_per_lot_buy:                   # MT5 can't always calculate it
    margin = dict(free_margin=st.free_margin, margin_per_lot=st.margin_per_lot_buy)

plan = size_position(
    balance=st.equity, risk_pct=0.25, side="buy",
    bid=st.bid, ask=st.ask, stop=2645.00, spec=st.spec,
    commission_per_lot=7.0,                 # your own number from step 3
    **margin,
)

if plan.lot == 0 or plan.warnings:
    print("not trading:", plan.notes, plan.warnings)
else:
    print("lot", plan.lot)
```

`fetch_market_state` opens and closes its own connection to MT5, so if your bot already keeps one open, read the values from that connection instead and pass them in.

## Rules of thumb

- If `lot` is 0, believe it. Widen the stop, lower the risk or skip the trade. Don't force the minimum lot.
- A `spread is X% of the stop` warning means the trade is too tight for the cost. In short-term trading this is often the whole problem.
- Size from equity, not balance, if you trade several things at once.
- Re-check the commission every few months, brokers change it.
