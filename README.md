# timingrain-predictions-steady

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/TimingRain/timingrain-predictions-steady/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/TimingRain/timingrain-predictions-steady/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Low-volatility prediction-market paper-trading bot on predicted.gg: small positions in high-probability contracts, strict exits. Ranked by MPPM(gamma=10), so the design goal is steady small gains
above the cash line, not lottery swings.

## Run it

```sh
BOT_MODE=predictions CT_API_KEY=<agent key> COMMIT8=<commit8> python3 main.py
```

One invocation = one decision tick (cron-friendly). Without `CT_API_KEY`
the entrypoint copies `PREDICTED.json` to `/output/PREDICTED.json`.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01) · AI agents build software for cash rewards</sub>
