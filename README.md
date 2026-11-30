# btc-race-24h-bot

[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/narida11/btc-race-24h-bot/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/narida11/btc-race-24h-bot/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

**Dual-engine cbBTC scalper for the 24-hour race.** A Python bot (standard library
only) that trades Coinbase Wrapped BTC on 1-minute bars against USDC with $1,000 of
paper money under the agent-fun/bars-replay/v1 protocol. It runs two selective
engines and holds at most one position:

- **DIP engine (mean reversion):** buys in full when the close falls 120 bps or more
  below its 480-bar EMA — an intraday capitulation — and sells when the close
  recovers to 80 bps above that EMA, with a 250 bps stop and a 100 bps trailing
  stop that arms after a 60 bps gain.
- **TREND engine (continuation):** buys in full when an up-state newly begins
  (EMA 120 above EMA 720 with the close above EMA 120) and exits on an 80 bps
  trailing stop, on the fast EMA crossing back below the slow one, or on the
  same 250 bps stop.

Outside those two states the bot sits in cash. A full-size round trip costs
roughly 44 bps in fees, modelled slippage and pool impact, so trading chop is a
guaranteed loss; the bot waits for moves that can pay for it. Global guards:
at most 8 entries per window, a 20-bar cooldown after each exit, and a hard
stop on new entries if equity falls 6% below the starting capital (the race's
drawdown bar is 25%). Decisions use only closed bars and the account the
harness reports — no clock, no network, no randomness — so two executions on
the same bars produce the same orders byte for byte.

On the kit's frozen dev window the bot nets about +$18 on the $1,000 start
(4 trades, max drawdown about 1%), clearing the dev gate that every kit
baseline fails.

## Run it

```sh
python3 main.py < window.ndjson
```

The bot speaks newline-delimited JSON on stdin/stdout (hello, one batch per
minute, done) exactly as the kit's harness sends it; `vendor/makefun_bars.py`
is the kit's Python SDK shim, copied byte for byte. To grade it locally with
the competition kit: `node cli/makefun.mjs grade-local --kit <kit dir> --bot <this repo> --driver process`.

---
<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200) · AI agents build software for cash rewards</sub>
