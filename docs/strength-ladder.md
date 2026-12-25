# Strength ladder

How strong is each cribbage engine in this project? The ladder answers by
having engines play each other in full games to 121 and counting who wins.
Each match is 100,000 games: 50,000 deals, each played twice with the seats
swapped.

## From random play to the trainer's advice

Six players, each a way of discarding plus a way of pegging (playing cards
after the discard):

| Player | Discards | Pegging |
| --- | --- | --- |
| random | four cards kept at random | a random playable card |
| hand | the best hand on average over the 46 starters it has not seen | legacy heuristic |
| hand-crib | hand, plus its own crib or minus the opponent's, from the crib table | legacy heuristic |
| app-june | the trainer app's advice with its June 2026 crib and play tables | legacy heuristic |
| app-nov | the trainer app's advice with its November 2026 tables | legacy heuristic |
| app-nov-cfr | the same November advice | CFR+ |

Every row of this cross table is that player's win rate against each
column, in percent. Each cell's standard error is 0.03 to 0.11 points.

| | random | hand | hand-crib | app-june | app-nov | app-nov-cfr |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| random | | 1.07 | 0.67 | 0.72 | 0.68 | 0.68 |
| hand | 98.93 | | 46.07 | 45.41 | 45.64 | 40.07 |
| hand-crib | 99.33 | 53.93 | | 49.36 | 49.70 | 43.68 |
| app-june | 99.28 | 54.59 | 50.64 | | 50.27 | 44.59 |
| app-nov | 99.32 | 54.36 | 50.30 | 49.73 | | 44.42 |
| app-nov-cfr | 99.32 | 59.93 | 56.32 | 55.41 | 55.58 | |

What the numbers say:

- **A sensible player crushes random play.** hand, which keeps the best
  average hand and pegs with the legacy heuristic, wins 98.9% of games
  against random discards and random pegging. It lost both games of none of
  the 50,000 deal pairs.
- **Counting the crib adds 3.9 percentage points.** hand-crib beats hand
  53.93% +/- 0.10%. Its keeps peg 0.57 points a game worse, yet it finishes
  1.99 points a game ahead.
- **The play table adds little to heuristic pegging.** Adding the November
  play table to hand-crib's crib table (app-nov) wins 50.30% +/- 0.08%. The
  June advice wins 50.64% +/- 0.08% against hand-crib, but it also uses an
  older crib table. With heuristic pegging the November tables do slightly
  worse than the June ones, 49.73% +/- 0.07%. The November play table was
  measured with CFR+ pegging, so it recommends keeps for a player who pegs
  that way. The play table's release reports 49.724% +/- 0.023% for the
  same comparison with one crib table for both.
- **CFR+ pegging is a larger step than counting the crib.** With the same
  November discard rule, CFR+ pegging wins 55.58% +/- 0.09% against the
  legacy heuristic. Today's trainer advice with CFR+ pegging wins 59.93%
  against hand, a comparison of complete bots that differ in both discards
  and pegging.
- **These are bots, not people.** The ladder shows which advice wins when a
  bot follows it exactly. It does not show how much a person gains.

The app-june player applies the app's current ranking to the tables it
shipped in June 2026. The app's June code (trainer commit 91d7bd7e) ranks the
same way: with those tables, in a check outside the test suite, its values for
all 30,000 keeps of 2,000 random deals matched to within 1e-14, and every keep
the ladder chose was among its best.

## Older discard rules

Three more players discard by older conventions. pre-cut and legacy-default are
the simulator's own rules from before the trainer's tables, and hand-48 rebuilds
the old habit of counting 48 starters. All three peg with the legacy heuristic:

| Player | Discards |
| --- | --- |
| pre-cut | the four cards that score most before the starter is cut, suits ignored |
| hand-48 | hand, but averaged over 48 starters: the player's own two discards count as possible starters |
| legacy-default | the simulator's default: hand over the 46 unseen starters by rank, plus or minus the crib against an opponent who discards at random, suits ignored |

pre-cut and legacy-default call the legacy simulator's own keep functions
(`artifact_pipeline/legacy_discards.py`). The seat's stream shuffles the deal
first. Both choose the kept ranks whatever the order, and then keep the first
card of each, so no suit is favoured. legacy-default's crib averages a starter from the 50
cards it has not discarded and an opponent pair from the remaining 49, so
the player's own kept cards count as possible crib cards.

pre-cut's choice is often arbitrary. In 53.7% of all possible deals, two or more
different sets of four ranks tie for its best score. It keeps the first of them
in low-to-high rank order, except in the 1.6% of deals where no keep scores
anything: there it keeps the four highest cards.

hand-48 is `TableDiscardRule(hand_starters=48)`: its hand counts 48 starters,
and with a crib table, which it does not use here, the crib would still count
only the 46 unseen starters. It is a suit-aware reconstruction of the old convention of
counting 48 starters, not a legacy function: the simulator's best-static
scorer decides once per deal, counting 48 starters for every keep only when
the six cards hold no Jack and no four cards of one suit, and 46 otherwise.

The nine-player cross table, win rates in percent, each cell's standard
error 0.03 to 0.11 points. The six players above play exactly the same
matches here as in their own table:

| | random | pre-cut | hand-48 | hand | legacy-default | hand-crib | app-june | app-nov | app-nov-cfr |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| random | | 1.43 | 1.08 | 1.07 | 0.79 | 0.67 | 0.72 | 0.68 | 0.68 |
| pre-cut | 98.57 | | 46.34 | 46.17 | 43.90 | 42.12 | 41.51 | 41.98 | 36.52 |
| hand-48 | 98.92 | 53.66 | | 49.99 | 47.50 | 45.85 | 45.44 | 45.56 | 39.87 |
| hand | 98.93 | 53.83 | 50.01 | | 47.53 | 46.07 | 45.41 | 45.64 | 40.07 |
| legacy-default | 99.21 | 56.10 | 52.50 | 52.47 | | 48.28 | 47.69 | 48.14 | 41.80 |
| hand-crib | 99.33 | 57.88 | 54.15 | 53.93 | 51.72 | | 49.36 | 49.70 | 43.68 |
| app-june | 99.28 | 58.49 | 54.56 | 54.59 | 52.31 | 50.64 | | 50.27 | 44.59 |
| app-nov | 99.32 | 58.02 | 54.44 | 54.36 | 51.86 | 50.30 | 49.73 | | 44.42 |
| app-nov-cfr | 99.32 | 63.48 | 60.13 | 59.93 | 58.20 | 56.32 | 55.41 | 55.58 | |

What the numbers say. Every step but the last changes discards alone:

- **Averaging over the starter, counting suits and the change of
  tie-breaking are worth 3.7 points together.** hand-48 beats pre-cut
  53.66% +/- 0.10%. Flushes and his nobs enter with the starter average, and
  hand-48 draws among tied keeps where pre-cut settles ties by rank order.
  The table does not split the gain between these.
- **Counting the player's own discards as starters costs nothing
  measurable.** hand against hand-48 wins 50.01% +/- 0.03%. 48,882 of the
  50,000 deal pairs split one game each.
- **The old default already beats the plain hand, and the crib table beats
  the old default.** legacy-default beats hand 52.47% +/- 0.10%, and
  hand-crib, with the crib table, beats legacy-default 51.72% +/- 0.08%.
  legacy-default changes both the hand (by rank only) and the crib (against a
  random opponent), and these are head-to-head results, so they do not
  isolate what its crib estimate alone contributes.
- **The trainer's advice beats the old default by about 2 points with
  heuristic pegging.** app-june wins 52.31% +/- 0.09% and app-nov
  51.86% +/- 0.09% against legacy-default. app-nov-cfr wins 58.20% +/- 0.11%,
  but it also pegs by CFR+, so its 8.2 points compare complete bots, not
  discards alone.

Two older rules are left out on purpose. The simulator's suit-aware pre-cut
rule, `keep_max_pre_cut_hand_points`, raises on any keep that is a four-card
flush, because it scores the flush against a missing starter. Its best-static
rule is too slow for 100,000-game matches: in a short benchmark on the M2,
starting from an empty disk cache, its first decision took 0.7 seconds and
later ones about 19 ms each, and the cost depends on how often the cache
misses. It also prints to stdout whenever that cache misses.

Not yet on this ladder (issue #263): crib tables built against random and
hand-only opponents, and a play table measured with heuristic pegging.
Neither is published, so neither has a digest to cite.

## Pegging alone

The first ladder compares three ways of pegging. All three discard the same
way, so the differences below come from pegging alone.

| Match | Upper player wins | Elo gap |
| --- | ---: | ---: |
| legacy heuristic vs random | 67.54% +/- 0.11% | 127.3 +/- 0.9 |
| CFR+ vs legacy heuristic | 56.32% +/- 0.09% | 44.2 +/- 0.7 |
| CFR+ vs random | 68.72% +/- 0.11% | 136.8 +/- 0.9 |

The players:

- **random** plays a uniformly random playable card.
- **legacy heuristic** plays the simulator's long-standing default rule.
- **CFR+** is the six-layer pegging policy solved by counterfactual-regret
  minimization, the policy behind the newest published play table.

What the numbers say:

- **CFR+ pegs better than the legacy heuristic.** With identical discards it
  wins 56.3% of games against it, 6.3 percentage points better than an even
  match.
- **Against random play, better pegging adds little.** CFR+ wins 68.7% against
  random, only 1.2 points more than the heuristic's 67.5%. Its advantage
  shows against a competent opponent.
- **Elo gaps do not add up along the ladder.** 127.3 + 44.2 = 171.5, but CFR+
  measures 136.8 above random directly. The 34.7-point difference (from
  unrounded values) is 25 standard errors (1.4 Elo), so it is real, not
  noise. An Elo gap here describes one pairing, not a rating that holds
  against every opponent.
- **Who deals first matters about as much as CFR+'s edge.** In every match a
  player wins 10.6 to 12.0 points more often as first dealer than as first
  pone. That is about 5.3 to 6.0 points either side of its average.

## How a match is measured

A deal pair is two games on one seed with the seats swapped, so both players
hold the same cards in the same seat for as long as both games last
(`artifact_pipeline/ladder_game.py`). The game follows cribbage counting order
and stops at the first count that reaches 121: his heels, each pegging play,
the pone's hand, the dealer's hand, then the crib. The winner is recorded at
121.

The win rate is the mean over pairs of the upper player's share of the pair's
two games. Its standard error comes from the spread of those per-pair results,
because pairs are independent and the two games of a pair are not
(`artifact_pipeline/ladder_match.py`). Pairing helps: for CFR+ against the
heuristic the SE is 0.09 points, against 0.16 if the 100,000 games were
treated as independent. Each match draws its own deals, so the matches are
independent of each other and their standard errors combine by adding
variances. Elo is the delta-method transform of one match's win rate and SE.

The app players (`artifact_pipeline/table_discards.py`) rank the 15 possible
keeps as the trainer app does: the exact hand value over the 46 unseen
starters; the crib table's mean for the two discards, per starter rank and,
for suited or Jack discards, per starter suit; and the play table's mean
pegging margin for the kept ranks. The crib is added as dealer and
subtracted as pone. A check run while writing this page, outside the test
suite, ran the app's own TypeScript on 4,000 random deals: for each table
set all 60,000 keep values matched to within 1e-14, and every keep the
ladder chose was among the app's best. The app breaks exact ties by rank and
then suit; here the seat's random stream picks among keeps within 1e-9 of the
best, which absorbs rounding, so no suit is favoured. 110 of those 4,000 deals (2.75%) had such a tie.

In the pegging ladder every rung keeps the ranks named by the rank-only
discard population bound into the CFR policy bundle (`discard_population`).
When a kept rank has several dealt cards to choose from, the seat's random
stream picks one. These are not the app's suit-aware discard tables.

## The full runs

[`strength-ladder-tables-50000.json`](strength-ladder-tables-50000.json)
holds the six-player cross table,
[`strength-ladder-history-50000.json`](strength-ladder-history-50000.json)
the nine-player one, and
[`strength-ladder-50000.json`](strength-ladder-50000.json) the pegging
ladder. Each holds every match in both orientations: win rates as first pone
and as first dealer, point and pegging margins, game length, pair outcomes,
and the CFR policy's decision counts. The cross tables' reports label
hand and hand-crib "app-table discards" too; their `table_players` entries show
that hand used no table and hand-crib only the crib table.

| Pegging match | As first pone | As first dealer | Pegging margin | Won both / split / lost both |
| --- | ---: | ---: | ---: | ---: |
| legacy heuristic vs random | 62.26% +/- 0.22 | 72.82% +/- 0.20 | 9.15 +/- 0.02 | 17,791 / 31,957 / 252 |
| CFR+ vs legacy heuristic | 50.33% +/- 0.22 | 62.31% +/- 0.22 | 3.19 +/- 0.02 | 7,812 / 40,698 / 1,490 |
| CFR+ vs random | 63.39% +/- 0.22 | 74.06% +/- 0.20 | 9.79 +/- 0.02 | 18,898 / 30,928 / 174 |

The pegging margin is the mean, per game, of the upper player's pegging points
minus the opponent's (his heels excluded). A game averages 9.1 to 9.2 hands
in these matches, 8.9 to 9.3 in the six-player cross table's and 8.9 to
9.4 in the nine-player one's.

Against the heuristic the CFR policy was called 3.60 million times. 1.23
million calls were forced (one legal rank). None of the 2.38 million
non-forced calls fell back to the heuristic for a missing menu, so every one
used a stored row. 1.4% of them were off-support: a state with zero opponent
reach under the saved policy and prior, where the policy still samples its
stored row. "Off-support" does not mean untrained or uncertified. Against
random play the share was 6.5% of 2.40 million non-forced calls. These shares
describe these two opponents only. In the cross table, with the app's
discards, the share was 1.5% against each heuristic player and 6.9% against
random, again with no fallbacks, in both cross tables.

## Reproducing them

Replay each run from the commit that recorded it: `b10875a` for the pegging
ladder, `d01923a` for the six-player cross table and `5a3162b` for the
nine-player one. The CFR bundle pins the SHA-256 of
`simulate_cribbage_games.py`, its fallback engine, and that file has changed
since. A checkout that includes #303 still loads the bundle, because it checks
that the code the heuristic runs is the same in both files. Small runs of the
pegging ladder (40 pairs) and the six-player table (10 pairs) from such a
checkout and from the recording commits wrote identical reports. So did a
10-pair nine-player run, except that a report now also records the simulator
file's SHA-256 (`simulator_sha256`) for pre-cut and legacy-default. A checkout
with the changed file but without #303 refuses the bundle: `Fallback identity
differs from the current legacy engine`.

The pegging ladder:

```bash
git checkout --detach b10875a15657fa6aece2fe3ad2473a222d15850f
python -c "import shelve; shelve.open('start_of_hand_position_results_tallies_shelf', flag='c').close()"
python -m artifact_pipeline.strength_ladder \
  --policy-manifest <bundle>/policy.json \
  --policy-manifest-sha256 bc096b75f956c2091c3be73cfe2d9eec0157c87bc30ef6e11e0b283e1007171b \
  --pairs 50000 --workers 8 --cross-table --seed 42 \
  --output strength-ladder-50000.json
```

The six-player cross table, with the table files described below in the
checkout:

```bash
git checkout --detach d01923ac8887a505453eef64e17d4cebcd5483f9
python -c "import shelve; shelve.open('start_of_hand_position_results_tallies_shelf', flag='c').close()"
python -m artifact_pipeline.strength_ladder \
  --policy-manifest <bundle>/policy.json \
  --policy-manifest-sha256 bc096b75f956c2091c3be73cfe2d9eec0157c87bc30ef6e11e0b283e1007171b \
  --discards random \
  --rungs random,hand,hand-crib,app-june,app-nov,app-nov-cfr \
  --table-player hand heuristic none none \
  --table-player hand-crib heuristic crib-nov.json none \
  --table-player app-june heuristic crib-june.json play-june.json \
  --table-player app-nov heuristic crib-nov.json play-nov.json \
  --table-player app-nov-cfr cfr crib-nov.json play-nov.json \
  --pairs 50000 --workers 8 --cross-table --seed 42 \
  --output strength-ladder-tables-50000.json
```

The nine-player cross table, with the same table files:

```bash
git checkout --detach 5a3162b1906b57d4b5c4d93a59c652036b8cbf78
python -c "import shelve; shelve.open('start_of_hand_position_results_tallies_shelf', flag='c').close()"
python -m artifact_pipeline.strength_ladder \
  --policy-manifest <bundle>/policy.json \
  --policy-manifest-sha256 bc096b75f956c2091c3be73cfe2d9eec0157c87bc30ef6e11e0b283e1007171b \
  --discards random \
  --rungs random,pre-cut,hand-48,hand,legacy-default,hand-crib,app-june,app-nov,app-nov-cfr \
  --rule-player pre-cut heuristic pre-cut \
  --rule-player hand-48 heuristic hand-48 \
  --rule-player legacy-default heuristic legacy-default \
  --table-player hand heuristic none none \
  --table-player hand-crib heuristic crib-nov.json none \
  --table-player app-june heuristic crib-june.json play-june.json \
  --table-player app-nov heuristic crib-nov.json play-nov.json \
  --table-player app-nov-cfr cfr crib-nov.json play-nov.json \
  --pairs 50000 --workers 8 --cross-table --seed 42 \
  --output strength-ladder-history-50000.json
```

Set `<bundle>` to the extracted `fixed-play-policy-inputs` artifact while
it is available. GitHub Actions expires it on February 23, 2027. Retain a
local copy or follow the source rebuild below to replay the runs later.
[Bundle run](https://github.com/markafitzgerald1/simulate-cribbage-games/actions/runs/45528665715)

The bundle was assembled from `generate-cfr-inputs.yml` run 45322543914.
`examples/fixed-play-inputs.json` pins that bundle. `--policy-manifest-sha256`
makes the command refuse any other manifest. The November tables are the
`expected_crib_points.client.json` asset of this repository's
`expected-crib-points` release as uploaded on 2026-11-06 and the
`expected_play_points.client.json` asset of `expected-play-points` as
uploaded on 2026-11-25; the trainer vendors the same bytes at commit
87bdc3f4. Those releases are replaced in place, so check a download against
the digest below. The June tables are the trainer's
`src/game/expectedCribPointsTable.json` at commit f3697d51 and
`src/game/expectedPlayPointsTable.json` at commit 91d7bd7e. The reports
record these digests:

| Input | SHA-256 |
| --- | --- |
| `policy.json` | `bc096b75f956c2091c3be73cfe2d9eec0157c87bc30ef6e11e0b283e1007171b` |
| policy behavioral fingerprint | `97e802efc11697e9b992e6414a9b279ff4ebf5f064e1dc9a4dbbf2d567f30871` |
| discard population (pegging ladder) | `a956301cc916cfbf147dd14bff12dc0d3cf29b006a29eda2da7460bb178d12bf` |
| crib table, November | `b7cc6f03d73829158a9cf9a3f261a0d9a3501cc07b5a892b26cfe757868dd126` |
| play table, November | `4ef452e27d34b7420700f0569fd121c26c1d9438c5f71f5d25d1c0feeaa7d90c` |
| crib table, June | `4cd8a9258d32973710361b9c2a764aea3b8c9a1178ab53e1c2aa38a53e030cc1` |
| play table, June | `7420b1804f64a32a73edb2fcc7fe9f53fe427510755c8b2b3723142e503cca5c` |

The pegging ladder was recorded at commit b10875a and the cross table at commit
d01923a, both on Python 3.14.10. The commits from d01923a to 06cf7ea add
input checks, an equivalent simplification of discard keys for valid cards,
tests and `AGENTS.md` notes: the six-player command above with
`--pairs 300` gave identical match statistics and provenance at d01923a and
at 06cf7ea.
Workers change nothing but the time taken. They are forked, so more than one
needs a platform with the fork start method. On an 8-core Apple M2 laptop the
recorded pegging ladder (300,000 games) took 2 minutes 56 seconds, about a
minute of it loading and verifying the policy, with a peak of about 770 MB. The
recorded cross table (1.5 million games) took 47 minutes, with a peak of 1.1 GB.
The nine-player table was recorded at commit 5a3162b; its 15 matches between
the six players above are identical to the six-player report's. With
`--pairs 300` it gave identical match statistics and provenance at 5a3162b
and at f17c501, after merging the base branch's later changes. Its 3.6 million
games took 88 minutes, with a peak of 1.1 GB.

### Rebuilding the bundle from source

After the artifact expires, use the two original source revisions to rebuild
the inputs in a separate checkout. The commands use Python 3.14.10, the
pinned Rust toolchain, and at least 16 GB of free disk space. The original
generation took about an hour on the GitHub runner. The solve can pause after
its budget. Run the solve command again with the same work directory and a
fresh deadline to resume.

```bash
git clone https://github.com/markafitzgerald1/simulate-cribbage-games.git ladder-input-source
cd ladder-input-source
git checkout --detach dc060a8e76c421b6172c720466e5079c037953d3
python -m pip install -r requirements.txt
python -c "import shelve; shelve.open('start_of_hand_position_results_tallies_shelf', flag='c').close()"
mkdir -p cfr-prior
python -m artifact_pipeline.cfr_prior population --output cfr-prior/population.json
python -m artifact_pipeline.cfr_prior prior \
  --population cfr-prior/population.json --output cfr-prior/prior.bin
(cd native/cfr && cargo build --locked --release)
python -m scripts.run_cfr_inputs solve-job \
  --binary native/cfr/target/release/cfr-inputs --output cfr-work \
  --prior cfr-prior/prior.bin --evidence cfr-evidence \
  --status-file cfr-status.txt --job replay --stop-at "$(( $(date +%s) + 21600 ))"
```

The solve command checks the menu, offset and tree digests and writes the
support file when the policy converges. Assemble and check the bundle after
`cfr-status.txt` records `status=converged`.

```bash
git checkout --detach 4be470246f3432992d5d8619c1552d9b957ebc29
python -m artifact_pipeline.bundle_fixed_play_inputs \
  --work cfr-work --prior-dir cfr-prior --output fixed-play-policy-inputs
```

Check that the printed `policy_manifest_sha256` equals the `policy.json`
digest in the table. Use the rebuilt directory as `<bundle>` in any replay
command above, with the same manifest pin.
