# Four-Sleeve Momentum Engine

[![bounty](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/Andikaraeng008/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/Andikaraeng008/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

Deterministic Pump.fun paper-trading bot for the make.fun
[Pump.fun 6H Paper Sprint](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e).
Paper money only; no real funds are traded.

Four early-entry sleeves (surge, burst, reclaim, runner) share one risk
book. Entries are small, positions with continuing inflow are pyramided up
to an equity-scaled ceiling, and exits are staged profit locks, a trailing
stop, a hard stop, a time limit and a pre-graduation harvest. Probe round
trips keep the 20-coin guardrail on pace.

Entrypoint: `main.py` (Python standard library plus the vendored kit SDK
in `vendor/makefun_bot.py`).
