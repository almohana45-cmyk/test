---
name: falcon
description: >-
  Operate and develop FALCON SCALPER, this repository's paper-only US small-price scalping platform: start the
  dashboard, check its health, download historical bars, run backtests and walk-forward tests, explain a signal or a
  blocked one. Use when the user mentions Falcon, a Falcon signal, the scanner, a backtest, or the kill switch.
---

# Falcon Scalper

Answer in Arabic unless asked otherwise. Read `PROJECT_STATUS.md` before changing code.

| Task | Command |
|---|---|
| Set up | `scripts/setup.sh` |
| Start | `.venv/bin/falcon serve` (http://127.0.0.1:8787) |
| Check keys and feed | `.venv/bin/falcon doctor` |
| Break-even costs | `.venv/bin/falcon costs` |
| Historical data | `.venv/bin/falcon download --start 2026-01-02 --end 2026-11-30` |
| Backtest / validate | `.venv/bin/falcon backtest`, `.venv/bin/falcon walkforward` |
| Tests | `.venv/bin/pytest backend`, `npm --prefix frontend test` |

## Rules

- Paper only. Never add a live endpoint, never ask for a broker password, never print or read `.env`.
- The setup score is not a probability. Quote a win rate only from a walk-forward report whose `calibration.calibrated`
  is true, and give the trade count with it.
- Never quote a backtest without its costs, sample size, verdict and whether it was in-sample. Never invent a result:
  if there is no data, say so. Demo mode is synthetic and proves nothing.
- Never re-tune after looking at the holdout period.

## Using the installed Day Trader skills beside Falcon

They read unofficial, delayed Yahoo data: research only. `trader-scanner` ignores stocks under $5 by default, so pass
`--min-price 1` and drop results above $5 yourself. `trader-budget` and `trader-risk` do not know Falcon's fees, open
positions or kill switch: Falcon's own risk gate is the one that counts. `trader-broker` is deliberately not
installed; if a skill hands off to it, stop there.
