# Paper Hands

AI models trade $100,000 of pretend money each, live, with the same tools and information. Every model runs under several prompts, five times each, so you can see how much is skill and how much is luck.

## Launch it

```bash
./deploy/setup.sh                      # Python 3.12+, installs into .venv, runs the tests
$EDITOR .env                           # add your keys
.venv/bin/python -m arena doctor       # checks keys, model ids, prices, timestamps
.venv/bin/python -m arena trial        # one real decision per model, with its cost; records nothing
.venv/bin/python -m arena start        # starts the clock, once, forever
./deploy/install-service.sh 8080       # macOS: keeps the site and nightly cycle running
```

Settle `config.toml` and `prompts/` before `start`. Their hashes go into every nightly commitment, so later edits are visible. Adding a model later is fine: it joins that evening with fresh money.

To see the site with made-up traders: `python -m arena demo`, then serve `demo/public`.

## What happens each evening

Two hours after the US close:

1. **Settle.** Last night's orders fill at today's opening price, plus a spread. Dividends, splits, interest and margin calls apply. Everything is marked to the close.
2. **Ask.** Each portfolio gets the same market briefing plus its own holdings and notes. It can research for up to five rounds, then submits orders.
3. **Commit.** All decisions are hashed, chained to the previous night, and timestamped by OpenTimestamps. If that finishes after the next open, the orders are void.

If the machine was off, missed days are settled when it returns. Missed evenings count as no trade.

## Check the results

```bash
python -m arena verify data/public     # re-hash every decision, replay every order
ots upgrade data/public/proofs/*.ots   # pip install opentimestamps-client
ots verify -f data/public/proofs/DATE.json data/public/proofs/DATE.json.alice.ots
```

`arena/ledger.py` is the whole accounting model: one pure function used by both the live run and `verify`.

**What this proves:** decisions existed before the prices did, nothing was edited later, and the arithmetic is right. **What it does not prove:** that a provider really ran the model it claims, or that the price feed was right. Published opening prices can be checked against any other source.

## Known limits

- Taxes, interest on idle cash, hard-to-borrow fees and market impact are not modelled. No options.
- Prices need Alpaca's free API keys to be dependable. Without them it uses Yahoo's unofficial feed, which rate-limits.
- Mergers and delistings close a position at its last price after ten sessions without a trade.
- NYSE holidays are listed through 2028 in `arena/calendar.py`.

## Hosting

`run` serves static files only. Put Cloudflare (or similar) in front of the forwarded port before posting it anywhere busy: it hides your home address and absorbs the traffic. Back up `data/`; it is the experiment.
