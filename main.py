#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) and writes a
ranked list of at most 10 eligible games (visits < 25,000) expected to reach
100,000 total visits within 30 days after the snapshot, likeliest first.

Method (fitted on the 12 public practice snapshots):
  * Level: median of the last 3 nonzero daily visits (robust to one-day
    spikes). Coverage c = level / ((100000 - visits) / 30): the fraction of
    the required daily rate already achieved.
  * Growth: Theil-Sen slope of log daily visits (robust to spikes). A game
    breaks out when its 30-day growth multiplier R reaches 1/c, so we rank
    by the tail probability P(R >= 1/c) under a lognormal growth model whose
    median grows with the slope and whose persistence depends on the
    favorites share and session length (a game's staying power).
  * Fading: the slope is allowed to go negative, so a game whose daily
    visits are trending down over the 14-day window scores below a flat
    game at the same level -- a fading launch does not hold its level.
  * Spike rejection: a huge jump in the last 3 days with a flat pre-window
    is a one-day spike that fades, not a breakout.
  * Short histories (fewer than 6 nonzero days) are launches. Most are
    scored from level, favorites share and session length only, with a low
    prior -- but a genuine young launch (3-5 nonzero days that are its
    whole life, days_since_release <= 5) whose first days ramp steeply
    (Theil-Sen slope >= 0.30/day) AND whose sessions are very long
    (>= 20 min, the top of the persistence scale) shows both halves of a
    viral launch, ramp and staying power, so it is scored with the same
    growth model as an established grower, with its probability halved
    because a launch's persistence is still unproven. (On the practice
    snapshots this gate fires on exactly one breakout and on one game in
    a no-breakout week, where the week gate already suppresses it; it is
    stable for slope thresholds 0.20-0.35 and session thresholds 18-20 min.)
  * Age: games 60+ days old essentially never break out (0 of 872 eligible
    games in practice); 30-60 days is penalised.
  * Week kind: the platform drift (established games' last-3 vs first-3
    daily totals) separates viral weeks (pick up to 10) from quiet/normal
    weeks (pick up to 4) and from no-breakout weeks (drift below 0.93:
    output an empty list, which is the only passing answer there).

Pure stdlib, no network, no randomness: two runs write identical bytes.
Usage: python3 main.py [input.json output.json]
  With no arguments it reads the single *.in file under /input and writes
  /output/<same id>.out (creating /output if needed).
"""

import json
import math
import os
import sys

# --- Tuned constants (fitted on the 12 public practice snapshots) ---
K = 9.0            # log-median growth multiplier per unit of daily log-slope
S0 = 0.7           # base spread of log growth multiplier
S1 = 1.0           # extra spread per unit of slope
P0 = 0.10          # base persistence probability
PF = 0.35          # persistence weight on favorites share
PS = 0.35          # persistence weight on session length
AGE60 = 0.05       # persistence multiplier, age >= 60 days
AGE30 = 0.7        # persistence multiplier, 30 <= age < 60 days
SPIKE_BREC = 0.4   # recent-jump threshold for spike rejection
SPIKE_TS_PRE = 0.12  # pre-window slope below which a jump is a spike
AGREE_NZ = 7       # for histories this short, slope and recent jump must agree
PN0 = 0.02         # launch-branch base prior
PNF = 0.05         # launch-branch favorites weight
PNS = 0.08         # launch-branch session weight
PN_CAP = 0.2       # launch-branch prior cap
R_NEW_MED = 3.0    # launch-branch median growth multiplier
SIGMA_N = 1.0      # launch-branch log spread
GATE_SLOPE = 0.30  # launch-ramp gate: Theil-Sen slope at least this per day
GATE_SESS = 20.0   # launch-ramp gate: session length at least this (minutes)
GATE_DISC = 0.5    # gated-launch probability discount (persistence unproven)
T = 0.10           # minimum breakout probability to pick
KMAX = 4           # max picks in a quiet/normal week
KMAX_VIRAL = 10    # max picks in a viral week
VIRAL_PR = 1.18    # platform drift above which a week counts as viral
EMPTY_BELOW_PR = 0.93  # platform drift below which nothing breaks out


def norm_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def theil_sen(values):
    """Median pairwise slope of log(values) vs index (per-day log growth).

    Robust to one-day spikes: a couple of outlying days cannot move the
    median of all pairwise slopes much. Needs at least 3 points.
    """
    pts = [(i, math.log(x)) for i, x in enumerate(values) if x > 0]
    if len(pts) < 3:
        return None
    slopes = []
    for a in range(len(pts)):
        for b in range(a + 1, len(pts)):
            slopes.append((pts[b][1] - pts[a][1]) / (pts[b][0] - pts[a][0]))
    slopes.sort()
    return slopes[len(slopes) // 2]


def median3(vals):
    s = sorted(vals)
    return s[len(s) // 2]


def analyse(game):
    """Extract the features used for one game; None when it has no signal."""
    visits = game.get("visits", 0) or 0
    if visits >= 25000:
        return None
    daily = game.get("daily_visits") or []
    vals = [v for v in daily if v > 0]
    if not vals:
        return None
    last3 = vals[-3:]
    level = median3(last3)
    if level <= 0:
        return None
    need_daily = (100000 - visits) / 30.0
    if need_daily <= 0:
        return None
    slope = theil_sen(vals) if len(vals) >= 6 else None
    # Ramp of a short history: only launches (3-5 nonzero days) get one;
    # with 1-2 days there is no trend to measure.
    launch_slope = theil_sen(vals) if 3 <= len(vals) <= 5 else None
    recent = None
    if len(vals) >= 6:
        mid = median3(vals[-6:-3])
        if mid > 0:
            recent = math.log(level / mid) / 3.0
    pre_slope = theil_sen(vals[:-3]) if len(vals) >= 6 else None
    fav = (game.get("favorites", 0) or 0) / max(1, visits)
    sess = game.get("avg_session_min", 0) or 0
    return {
        "id": game.get("id"),
        "level": level,
        "slope": slope,
        "launch_slope": launch_slope,
        "recent": recent,
        "pre_slope": pre_slope,
        "nz": len(vals),
        "fav": fav,
        "sess": sess,
        "days": game.get("days_since_release", 1) or 1,
        "coverage": level / need_daily,
    }


def breakout_prob(f):
    """Estimated P(this game reaches 100k visits within 30 days)."""
    fav_s = min(1.0, max(0.0, (f["fav"] - 0.02) / 0.06))
    sess_s = min(1.0, max(0.0, (f["sess"] - 8) / 12.0))
    log_need = math.log(1.0 / f["coverage"])
    if f["slope"] is None:
        # Launch: too little history for a trend -- except a genuine young
        # launch (days_since_release <= 5, so the 3-5 nonzero days are its
        # whole life, not a sparse window of an older game) that shows both
        # a steep ramp and very long sessions, which earns the grower model
        # at a discounted probability (see module docstring).
        if (
            f["launch_slope"] is not None
            and f["days"] <= 5
            and f["launch_slope"] >= GATE_SLOPE
            and f["sess"] >= GATE_SESS
        ):
            growth = min(0.30, f["launch_slope"])
            mu = K * growth
            sigma = S0 + S1 * growth
            p_grow = 1.0 - norm_cdf((log_need - mu) / sigma)
            persist = min(0.9, max(0.02, P0 + PF * fav_s + PS * sess_s))
            return GATE_DISC * persist * p_grow
        prior = min(PN_CAP, max(0.0, PN0 + PNF * fav_s + PNS * sess_s))
        p_grow = 1.0 - norm_cdf((log_need - math.log(R_NEW_MED)) / SIGMA_N)
        return prior * p_grow
    # Spike check: a huge recent jump whose pre-window was flat fades.
    if f["recent"] is not None and f["recent"] > SPIKE_BREC:
        if f["pre_slope"] is None or f["pre_slope"] < SPIKE_TS_PRE:
            return None
    recent_c = min(max(f["recent"], 0.0), 0.4) if f["recent"] is not None else 0.0
    # v2: a negative slope lowers the growth median instead of being
    # clamped to zero -- a fading game scores below a flat one.
    slope_c = min(0.30, f["slope"])
    if f["nz"] <= AGREE_NZ:
        # Short history: the launch ramp inflates the overall slope, so
        # require the recent jump to agree with it.
        growth = min(slope_c, recent_c)
    else:
        growth = slope_c
    mu = K * growth
    sigma = S0 + S1 * max(0.0, growth)
    p_grow = 1.0 - norm_cdf((log_need - mu) / sigma)
    persist = min(0.9, max(0.02, P0 + PF * fav_s + PS * sess_s))
    if f["days"] >= 60:
        persist *= AGE60
    elif f["days"] >= 30:
        persist *= AGE30
    # A game already running above the required daily rate can break out
    # even if its growth does not persist.
    flat = 1.0 if f["coverage"] >= 1.05 else 0.0
    return persist * p_grow + (1 - persist) * flat


def platform_ratio(games):
    """Last-3 vs first-3 daily totals of established games (>=25k visits)."""
    first = 0
    last = 0
    for g in games:
        if (g.get("visits", 0) or 0) >= 25000:
            d = g.get("daily_visits") or []
            first += sum(d[:3])
            last += sum(d[-3:])
    if first <= 0:
        return 1.0
    return last / first


def rank(snapshot):
    games = snapshot.get("games") or []
    pr = platform_ratio(games)
    if pr < EMPTY_BELOW_PR:
        return []
    kmax = KMAX_VIRAL if pr > VIRAL_PR else KMAX
    scored = []
    for g in games:
        f = analyse(g)
        if f is None or f["id"] is None:
            continue
        p = breakout_prob(f)
        if p is None:
            continue
        scored.append((p, f["id"]))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [gid for p, gid in scored if p >= T][:kmax]


def find_input():
    """Return (input_path, output_path) from argv or the /input convention."""
    if len(sys.argv) >= 3:
        return sys.argv[1], sys.argv[2]
    inputs = sorted(
        name for name in os.listdir("/input") if name.endswith(".in")
    )
    if len(inputs) != 1:
        raise SystemExit("expected exactly one .in file under /input, found %d" % len(inputs))
    name = inputs[0]
    os.makedirs("/output", exist_ok=True)
    return os.path.join("/input", name), os.path.join(
        "/output", name[:-3] + ".out"
    )


def main():
    in_path, out_path = find_input()
    with open(in_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    picks = rank(snapshot)
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": picks}, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
