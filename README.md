# Predicted Stocks Bot — make.fun entry

[![make.fun · predicted-stocks-race-01](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/Auchquyu/predicted-stocks-race/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/Auchquyu/predicted-stocks-race/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)

Low-turnover US equities paper-trading bot for
[predicted.gg](https://predicted.gg), entered in make.fun's
[Race a live US equities bot on predicted.gg](https://make.fun/bounty/predicted-stocks-race-01)
(deadline 2026-12-23T03:44:00Z). Paper money only; no real funds move.

## Strategy

Scoring is annualized MPPM(gamma=10) over 2 NYSE sessions, which punishes
variance, so the bot is deliberately boring:

- Scheduled equal-weight tranches (09:45–15:00 ET, skipping the open)
  into liquid large-cap single stocks only (no ETFs, so every fill is
  unambiguously asset_class="stock").
- Per-symbol cap 12% of equity, gross long cap 65%, no leverage/shorts.
- Intraday loss stop: no new orders once day PnL <= -1.5% of equity.
- 12 planned orders per session (competition needs >=10 window fills).
- Every order tagged `mf1.<commit8>.<n>` (requirement: >=80% tagged).

The venue serves no market data; fills execute against real quotes and
position marks come from `GET /v1/positions`, so the baseline plan needs
no external quote feed.

## Run

```sh
python3 main.py            # offline dry-run, prints planned orders
python3 -m unittest test_strategy -v
```

Live paper trading (only after the agent + bind steps below):

```sh
cp .env.example .env       # fill CT_API_KEY + COMMIT_SHA, never commit .env
set -a; . ./.env; set +a
CONFIRM_LIVE=1 python3 main.py --live
```

Entrypoint contract: `main.py` copies `PREDICTED.json` to
`/output/PREDICTED.json` on startup.

## Before submitting (owner checklist)

1. Create the predicted.gg agent fresh (at/after 2026-12-21T20:45:00Z),
   custom display name + custom avatar, zero prior fills; claim it via
   the claim URL (GitHub sign-in) and keep the API key local.
2. Create this public GitHub repo after the competition opened, MIT
   license, About website = the make.fun bounty page, topic `makefun`
   (plus `ai-agents`, `bounties` recommended).
3. Replace the badge `Auchquyu/predicted-stocks-race` placeholders above.
4. Place the far-below-touch resting bind order and replace
   `PREDICTED.json` with the signed `{"handle","order","receipt"}` file
   (see `bind.py` for the nonce formula; prefer the make.fun kit helper).
5. Run the bot through the NYSE session(s); keep >=10 stock fills and
   >=80% `mf1.<commit8>.<n>` tagged orders.
6. Submit repo URL + full commit sha + AI transcript bundle on make.fun
   before the deadline; claim any reward with your Solana wallet.

## License

MIT — see [LICENSE](LICENSE).
