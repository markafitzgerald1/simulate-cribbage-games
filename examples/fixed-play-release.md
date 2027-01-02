Expected pegging points for every four-card keep and both seats, measured by self-play of the solved CFR pegging policy.

**Promotion gate (enforce):** passed. E(deltaP) was measured with the trained pegging policies.

Trained minus legacy heuristic, points per hand (mean +/- standard error) over 200000 duplicate deals: both seats +0.2234 +/- 0.0032; Pone +0.2320 +/- 0.0057; Dealer +0.2148 +/- 0.0049.

- Measured by [run 51894048878](https://github.com/markafitzgerald1/simulate-cribbage-games/actions/runs/51894048878) at commit 09b796d0a5d8c89b4364786c1144fbea268fb471, with 13,000 samples per cell.
- The keeps that each seat faces come from a fixed discard population. It has not converged and was not refined with this pegging policy; the table records both limits.
- The policy and the table use card ranks only.

## Scorecard

Bots played duplicate deals, 500,000 pairs of games per row with the seats swapped. Every bot in the grid picks its discards by hand, plus or minus crib, plus one play table, with the same crib table (v4). "CFR pegging" means this release's policy (`9c946b62`) in every row. 50% is parity. Each figure is the first bot's win rate, plus or minus one standard error in percentage points; the rows are not adjusted for multiple comparisons.

| First bot | Second bot | First bot wins |
|---|---|---|
| This table, CFR pegging | Previous table, CFR pegging | 49.996% +/- 0.022 |
| This table, heuristic pegging | Previous table, heuristic pegging | 50.002% +/- 0.004 |
| This table, CFR pegging | June table, CFR pegging | 50.290% +/- 0.027 |
| This table, heuristic pegging | June table, heuristic pegging | 49.724% +/- 0.023 |
| This table, CFR pegging | Weekly table, CFR pegging | 50.895% +/- 0.029 |
| This table, heuristic pegging | Weekly table, heuristic pegging | 48.913% +/- 0.026 |
| June table, CFR pegging | June table, heuristic pegging | 55.691% +/- 0.029 |

The "previous table" is the release this one replaces (client means `4ef452e2`). The two tables cannot be told apart in these matches. Their means differ by 0.0026 points or less on average in each seat's E(deltaP), and by at most 0.048.

A second comparison fixes the opponent: this simulator's own earlier bot, which keeps the measurement's fixed discard population's cards (suits ignored) and pegs with the legacy heuristic. Against it, this table's discards change the win rate by +0.025 +/- 0.025 points when paired with CFR pegging, and by -0.168 +/- 0.025 points when paired with heuristic pegging, compared with the June table's discards on the same deals.

So a table does better in the pegging style it was measured in. This table's lead over the June and weekly tables is established only head to head with both bots pegging like the CFR policy, not against the fixed opponent, not for the heuristic and not for people: these are matches between bots. The last row of the grid is the effect of switching pegging from the heuristic to the CFR policy with the June table's discards on both sides, which a discard table does not teach. The matches were run on one laptop with an unpublished match program, which first reproduced the previous release's figures exactly. They read means extracted from the released tables and the solved policy file that the measurement's pinned inputs were built from.

## Table history

| Table | Client means SHA-256 | Measured with | Status |
|---|---|---|---|
| June 2026 | `7420b180` | The trained pegging policy of the time, both seats | Replaced in the app by `4ef452e2` |
| Weekly release, 2026-11-22 | `6ed3a051` | The legacy heuristic, both seats | Replaced by `4ef452e2` |
| October 2026 research | `41ddcbd6` | An earlier CFR pegging policy, both seats | Never released |
| November 2026 | `4ef452e2` | The solved CFR pegging policy (`647b3830`), both seats | The previous release, replaced by this one |
| This release | `efc39407` | The CFR pegging policy re-solved with a probability floor (`9c946b62`), both seats | Current |

## Files

- `expected_play_points.json`: paired sampling statistics and point-type details.
- `expected_play_points.client.json`: the lean table the browser reads.
- `expected_play_points.uncertainty.json`: marginal uncertainty for the client means (see `docs/uncertainty-sidecars.md`).
- `expected_play_points.lines.json`: observed first-exchange lines, schema v1 (see `docs/pegging-lines.md`).
- `expected_play_points.lines-v2.json`: the same lines with every observed Dealer reply, schema v2.
