# Liquidity Stress Test: Cash-Flow Ladder and Survival Horizon

A Python liquidity stress model for a **STYLIZED bank (USD mn, not real data)**. It builds a contractual cash-flow ladder (daily days 1-90, weekly to day 364) by product, overlays behavioural non-maturity-deposit run-off by segment, and nets it against a liquidity buffer with haircuts and monetization lags. It reports cumulative net funding gap, buffer-adjusted position, survival horizon, minimum headroom, a reverse stress test (root-finding), contingency funding plan (CFP) effects, an early-warning-indicator table, and a 30-day LCR cross-check from the same ladder.

Stylized balance sheet: loans 60,000; non-buffer securities 5,000; undrawn commitments 10,000; NMD 54,000 (retail stable 25,000, less stable 15,000, operational corporate 8,000, non-operational wholesale 6,000); term deposits 12,000; wholesale funding 15,000. Buffer market value 13,500: cash 2,500 (T+0, 0%), L1 securities 4,000 (T+0, 2%), L2A 1,500 (T+2, 15%), L2B 500 (T+2, 25%), loans pledged at central-bank window 5,000 (T+5, 20%).

## How to run

```
pip install -r requirements.txt
python3 liquidity_stress.py
python3 -m pytest -q
```

## Results

Numbers below are copied from the notes and match the script output.

| Scenario | Survival horizon | Min headroom (USD mn) | Cum. gap day 30 | 30d LCR (simplified) |
|---|---|---|---|---|
| Baseline | not breached in 364d | 6,474 | +1,532 | n/a (no net outflow) |
| Idiosyncratic | not breached in 364d | 354 (thin) | -11,028 | 0.73 |
| Market-wide | not breached in 364d | 6,001 | -3,635 | 2.12 |
| Combined | **15 days** | -5,371 | -14,959 | 0.52 |

- Severity multiplier (idiosyncratic): SH 364d at 0.5x and 1.0x, 13d at 1.5x, 8d at 2.0x. Combined: 364d at 0.5x, 15d at 1.0x, 7d at 1.5x, 3d at 2.0x.
- Reverse stress: smallest extra NMD run-off multiplier m* giving SH < 30d is 1.12 (idiosyncratic), 3.32 (market-wide), 0.69 (combined; combined is already below 30d at m=1, so m* < 1).
- CFP (combined, cumulative): no action 15d; + repo Level-1 25d; + sell Level-2 31d; + central-bank borrowing against extra loan collateral 364d (min headroom 1,314). CFP capacity assumed: 3,000 / 1,500 / 4,000 (haircuts 3% / 20% / 25%, lags 1 / 2 / 3 days).
- 14 unit tests pass (ladder conservation, bucket conservation, monotonicity of survival in run-off and severity, scenario ordering, calibration of week-1 run-off, run-off caps, buffer lags/haircuts, root check, CFP never hurts, LCR ordering, determinism).
- Charts: `chart_gap_buffer.png`, `chart_survival_vs_runoff.png`. Tables: `ladder_<scenario>.csv`, `severity_table.csv`, `cfp_effect.csv`, `early_warning_indicators.csv`.

## Limitations

- Balance sheet, run-off rates, rollover rates, haircuts, lags and CFP capacities are my own illustrative assumptions, not calibrated or benchmarked; EWI thresholds are illustrative.
- Run-off curve is a single exponential (tau 15d) calibrated to a week-1 rate; no second-round or behavioural feedback (for example, run-off does not respond to a falling buffer).
- The buffer is counted at full stressed value once the lag has passed; it is not drawn down dynamically and haircut/lag do not vary with the size of the sale. No intraday liquidity, FX, or currency-level view.
- Survival beyond day 90 is tested at weekly bucket ends, so intra-week dips can be missed; 364 means "not breached" (censored).
- Baseline assumes no new business; loan inflows are haircut in stress, but no new lending or funding cost is modelled. No interest on deposits or opex.
- The LCR cross-check is simplified: it uses the model's own run-off (not Basel prescribed rates), excludes the pledged-loan line from HQLA, and applies 75% inflow cap and L2 caps approximately. It differs from the ladder result by design: market-wide LCR is 2.12 because the model's 30-day outflows are small there, while the ladder shows real haircut erosion; do not read the two as equivalent.
- Idiosyncratic min headroom of 354 is a knife-edge result; small parameter changes flip it, so severity table and m* matter more than the single point.

See `NOTES.md` for scope, tech and file list.
