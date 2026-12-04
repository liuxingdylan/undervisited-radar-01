# Undervisited Radar — Roblox Breakout Forecaster

`main.py` reads one snapshot of Roblox games and writes a ranked list of at
most 10 eligible games (under 25,000 total visits) expected to reach 100,000
total visits within 30 days after the snapshot, likeliest first.

## How it works

1. **Level** — the median of a game's last 3 nonzero daily visits (robust
   to one-day spikes). Coverage `c = level / ((100000 - visits) / 30)` is
   the fraction of the required daily rate already achieved.
2. **Growth** — the Theil–Sen slope of log daily visits (a median of
   pairwise slopes, so one-day spikes can't move it). A game breaks out
   when its 30-day growth multiplier `R` reaches `1/c`, so games are ranked
   by the tail probability `P(R >= 1/c)` under a lognormal growth model.
3. **Staying power** — the probability that growth persists rises with the
   favorites share and session length, and falls with age (games 60+ days
   old essentially never break out: 0 of 872 eligible games in the practice
   data; 30–60 days is penalised).
4. **Fading** — the growth slope is allowed to go negative, so a game whose
   daily visits trend down over the 14-day window scores below a flat game
   at the same level: a fading launch does not hold its level.
5. **Spike rejection** — a huge jump in the last 3 days whose pre-window
   was flat is a one-day spike that fades, not a breakout.
6. **Launches** — games with fewer than 6 nonzero days have no trend to
   fit; they are scored from level, favorites share and session length
   only, with a low prior (new launches usually fade). One exception: a
   genuine young launch (3–5 nonzero days that are its whole life) whose
   first days ramp steeply (Theil–Sen slope ≥ 0.30/day) and whose sessions
   are very long (≥ 20 min) shows both halves of a viral launch, so it is
   scored with the same growth model as an established grower, with its
   probability halved because a launch's persistence is still unproven.
7. **Week kind** — the platform drift (established games' last-3 vs
   first-3 daily totals) decides how many to pick: viral weeks (drift
   above 1.18) get up to 10 picks, quiet/normal weeks up to 4, and weeks
   drifting below 0.93 get an empty list — the only passing answer when
   nothing breaks out.

Pure Python 3 stdlib, no network, no randomness: two runs on the same
snapshot write byte-identical output.

## Running it

Grader mode (reads the single `*.in` file under `/input`, writes
`/output/<same id>.out`):

```sh
python3 main.py
```

Local mode:

```sh
python3 main.py <input>.in <output>.out
```

## Measured practice results (v2)

Scored with the kit checker
(`node examples/reference/checker/pack/main.ts`) on all 13 public examples.
Practice pass bar is 0.4 (ex1 needs 1.0). Total score 9.97 / 13.

| Case | Score | Bar | Result |
|------|------:|----:|--------|
| ex1  | 1.000 | 1.0 | pass |
| p01  | 0.613 | 0.4 | pass |
| p02  | 0.765 | 0.4 | pass |
| p03  | 0.765 | 0.4 | pass |
| p04  | 0.485 | 0.4 | pass |
| p05  | 0.586 | 0.4 | pass |
| p06  | 0.448 | 0.4 | pass |
| p07  | 0.616 | 0.4 | pass |
| p08  | 0.863 | 0.4 | pass |
| p09  | 0.827 | 0.4 | pass |
| p10  | 1.000 | 0.4 | pass (empty list, no breakouts) |
| p11  | 1.000 | 0.4 | pass (empty list, no breakouts) |
| p12  | 1.000 | 0.4 | pass (empty list, no breakouts) |

v2 vs v1 (12/13, total 9.45): p02 0.390 → 0.765 and p01 0.469 → 0.613,
everything else unchanged. The p02 fix came from two changes, each
measured separately before combining: (a) letting a negative growth slope
lower the growth median — this drops two fading non-breakouts in p02
(g79848, slope −0.057, and g61447, slope −0.098) and one in p01, with no
case regressing (13/13, total 9.82 on its own); (b) the gated-launch rule
above, which picks up p02's second breakout g245 (4 days old,
316→492→702→597, 21.1-min sessions) and lifts p02 to 0.765 with no other
case moving. Two candidate launch changes were tried and rejected on the
evidence: a blanket launch-prior increase (p03 0.765 → 0.637, p09 0.827 →
0.763) and an ungated launch ramp (p01 0.613 → 0.469 on top of (a), and
p01 0.390 on its own). The gate is stable for slope thresholds 0.20–0.35
and session thresholds 18–20 min; only a session threshold of 22 min
loses g245 (21.1 min), so 20 min sits inside a wide stable band, not on
a knife edge.

Runtime is 0.04–0.06 s per practice case (0.11 s on a synthetic 340-game
snapshot), far under the 2 s cap. Two runs on the same input produce
byte-identical output.

## Honesty note

The hidden weeks are different simulated weeks, not these practice ones.
The model was fitted and tuned on 12 practice snapshots (68 breakouts), so
its constants carry fitting uncertainty, and some breakouts are
unpredictable by construction (games flat at the snapshot that only start
rising later). The no-breakout rule relies on platform drift separating
quiet weeks (practice drift 0.98–1.10) from no-breakout weeks (0.85–0.88);
a hidden quiet week drifting unusually low could be wrongly emptied. The
gated-launch rule rests on a single breakout in practice (g245) plus one
masked firing in a no-breakout week, so its hidden-week value is
uncertain — but it is gated on two independent signals (steep ramp and
very long sessions) rather than one, and the discount keeps a launch from
being scored as confidently as an established grower.
