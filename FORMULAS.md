# Whoop-style scores from a Xiaomi band — formulas

Version 1.1 · Implementation: `whoop_scores.py`
Usage: `python3 whoop_scores.py --db data/health.db --date 2026-11-15`, output is JSON.

**Unofficial reimplementation.** Not affiliated with, endorsed by, or
connected to Whoop, Inc. or Xiaomi. Whoop publishes no exact formulas or
weights: a 2025 peer-reviewed evaluation of 14 wearable composite scores
confirmed that no manufacturer discloses weights. What follows is a
transparent proxy built from Whoop's public structure and published
benchmarks, plus the public Firstbeat/Garmin model for recovery time.
The weights are ours; the goal is to land near Whoop's published
benchmarks. Scores track trends — they cannot be compared directly with a
real Whoop user's scores, and they are not medical advice.

Honest credibility: the equivalent scores are roughly 60/100 as a
stand-in for Whoop (Sleep ~70, Strain ~65, Recovery ~50 — the Recovery
score's dominant input, HRV, is not available from the Mi Fitness cloud).
The recovery-time estimate is roughly 50/100 as a prediction of the
number the band itself shows. See "Limitations" at the end for what
would make the numbers better.

## The three scores and their bands (Whoop's public part)

| Score | Scale | Bands |
|---|---|---|
| Recovery | 0–100% | Green ≥67 (ready to train) / Yellow 34–66 (moderate) / Red ≤33 (prioritise rest) |
| Strain | 0–21, logarithmic | Light 0–9 / Moderate 10–13 / High 14–17 / All-out 18–21 |
| Sleep Performance | 0–100% | Optimal ≥85 / Sufficient 70–85 / Poor <70 |

Whoop's published Strain benchmarks: 1 h walking ≈ 6.5, an average
member day ≈ 11, 1 h running ≈ 12, a marathon ≈ 20.4.

## Data sources

All from a local `health.db` synced from the Mi Fitness cloud (as produced
by `xiaomi-health-sync` — see README):

| Input | Source |
|---|---|
| Resting HR, 30-day mean | `daily_metrics.hr_resting` |
| Sleep segments (bedtime/wake/deep/REM/awakenings) | `sleep_segments`, grouped by wake date; overlapping segments keep the longest, non-overlapping ones are summed |
| SpO2 mean | `daily_metrics.spo2_avg` |
| Active minutes | `daily_metrics.intensity_min` |
| Heart-rate zone minutes | `daily_metrics.hr_zone_*_min` (only aerobic and above count as a bonus) |
| Sport sessions (type/duration/avg HR) | `sport_records` |
| Steps | `daily_metrics.steps` (not used by the Strain formula in v1, reference only) |

**Inputs the cloud does not have:** HRV, respiratory rate, skin
temperature — there are no such fields in `health.db`, so the Recovery
score is a rough estimate (error roughly ±15) and the formula has no HRV
term. It can be upgraded once an HRV source exists.

**The band's Training Status trio is not in the cloud:** the Mi Fitness
cloud API only exposes goal, heart rate, sleep, blood pressure, steps,
calories, intensity, weight and SpO2 — no training load, VO2max or
recovery time. Those three are computed on the band / in the app, so
they can only be read on the band or in the app; this project uses the
raw ingredients behind them (HR zones, sleep, resting HR) instead.
VO2max shows `--` on the band until you do a GPS outdoor run, and it is
not part of the formulas for now.

## Formulas, v1

### Sleep need (recalculated every night, not a fixed 8 hours)

```
need = clamp(450 + sleep-debt adder + yesterday's-strain adder − nap credit, 360, 600) minutes
sleep debt = Σ over the previous 7 nights of max(0, 450 − slept) × 0.75^age, capped at 480 minutes
         (age = 0 is the most recent night; debt adder = sleep debt × 0.5)
yesterday's-strain adder = max(0, min(yesterday's strain, 21) − 8) × 0.62 × 60 / 7 minutes
         (Whoop's published blog figure: strain 15 → about 37 minutes)
nap credit = yesterday's daytime nap minutes × 0.9
```

The 450-minute baseline (7.5 h) is the default; pass
`--base-need-min` to change it (e.g. 480 for an 8-hour target).

### Sleep Performance

```
sufficiency = min(100, 100 × slept / need)
consistency = average of the bedtime and wake-time regularity scores over the last 5 nights
         each = max(0, 100 − 60 × mean absolute deviation in hours)
efficiency = 100 × slept / time in bed (wake − bedtime)
sleep performance = 0.5 × sufficiency + 0.25 × consistency + 0.25 × efficiency
```

Sleep stress (Whoop's fourth component) has no data source, so it is
excluded.

### Strain

```
load = active minutes + Σ sessions(duration × avg HR / 100) + 1×aerobic min + 2×anaerobic min + 3×extreme min
strain = 4 + 14 × load / (load + 70), clamped to 0–21
```

Calibration anchor: an ordinary day ≈ 11. A session without an average
heart rate counts as 1.0. Note: this Strain is a single-day value, not
the same as Xiaomi's training load (a 7-day rolling figure).

### Recovery (morning value)

```
recovery = 65 − 4 × (today's resting HR − 30-day mean) + 0.25 × (sleep performance − 70) + SpO2 adjustment
SpO2 adjustment = −5 × max(0, 95 − SpO2 mean), clamped to 1–100, rounded
```

Each beat the resting HR sits above baseline costs 4 points; sleep
performance 70 is the neutral line. This is not the same construct as
Xiaomi's "recovery time": that one tracks training load and muscular
recovery, while this one tracks autonomic state (resting HR + sleep) —
the two can point in different directions.

### Recovery-time estimate (added in v1.1)

```
initial recovery hours for one day = min(day's load / 10, 96)
remaining = max over the last 3 days of (initial − hours since that day's last session ended)
         (on a day with no session, the window starts at 20:00; a day whose window starts in the future is skipped)
```

Where it comes from: Xiaomi only publishes the principle — recovery
time follows the intensity of a single session (19–35 h "almost
recovered", 36–53 h "ease off a little", 54–96 h "rest and recover"),
and training load is the last 7 days' EPOC; the exact formula is not
published. Firstbeat/Garmin's public material says recovery time is
set by a session's EPOC and counts down over time: an easy 60 minutes
0–12 h, a moderate 90 minutes 12–24 h, a threshold session of 45–60
minutes 24–36 h, VO2max intervals 36–48 h, a long hard effort of 3+
hours 48–72 h, a race effort 72–96 h, capped at 96 h. Good sleep
shortens the countdown (the amount is unpublished and not included in
v1.1). Here the day's `load` stands in for EPOC (it already combines
active minutes, session heart-rate terms and high-zone bonuses).
Tune the coefficient with `--recovery-hours-per-load` (default 10).

Calibration, honestly: after one moderate ride day (load ≈ 116) the
formula gave about 0.9 h remaining the next morning while the band
showed 2 h — off by about 1 h. It is an estimate, not the band's own
number; compare against the band over one or two weeks before trusting
the coefficient.

## Worked example (module output, synthetic data)

The numbers below come from a fabricated 35-day database (seeded
random values in plausible ranges — no real person's data). Reproduce it
with `python3 examples/make_synth_db.py`, then run
`python3 whoop_scores.py --db examples/synth_health.db --date 2026-11-15 --now "2026-11-15 08:45"`.
The example day is a rest day after a 46-minute ride the evening before
(21:18, average HR 117).

### 2026-11-15 morning: Recovery 50 (yellow), Sleep 79.0 (sufficient)

- Recovery: resting HR 70 against a 30-day baseline of 65.6 (+4.4,
  about −18 points); sleep performance 79.0 (about +2 points); SpO2
  mean 96, no deduction → 50.
- Sleep: slept 430 minutes (23:45–07:20), need 485 minutes = 450 +
  sleep-debt adder 10 (debt 21 minutes) + yesterday's-strain adder 25
  (yesterday's strain 12.7) − nap 0; sufficiency 88.6, consistency 44.5
  (the synthetic bedtimes jump around, so this is low), efficiency 94.5
  → 0.5×88.6 + 0.25×44.5 + 0.25×94.5 = 79.0.
- Strain for the day itself is 8.8 (load 37.0 = 35 active minutes +
  zone bonus 2.0, no session) — a light rest day.

### The ride day before (2026-11-14): Strain 12.7 (moderate)

- Load 115.8 = 62 active minutes + ride 46 minutes × average HR
  117/100 + zone bonus 0 → 4 + 14×115.8/185.8 = 12.7.

### Recovery-time estimate on that morning: 0.9 h remaining

- The ride day's load 115.8 → initial 11.6 h; the ride ended 22:04,
  and by 08:45 the next morning 10.7 h had passed → 11.6 − 10.7 = 0.9 h
  remaining, ready at about 09:39.

## Output fields

```json
{
  "date": "2026-11-15",
  "recovery": 50,
  "recovery_detail": {"rhr": 70, "rhr_baseline_30d": 65.6, "rhr_delta": 4.4,
                      "spo2_avg": 96, "sleep_performance": 79.0, "...": "..."},
  "strain": 8.8,
  "strain_detail": {"load": 37.0, "intensity_min": 35, "sessions": [], "zone_bonus": 2.0},
  "sleep_performance": 79.0,
  "sleep_detail": {"slept_min": 430, "need_min": 485, "sufficiency": 88.6,
                   "consistency": 44.5, "efficiency": 94.5, "debt_min": 21,
                   "bedtime": "23:45", "wake": "07:20", "...": "..."},
  "recovery_hours_est": {"hours_remaining": 0.9, "ready_at": "2026-11-15 09:39",
                         "basis": ["...per-day breakdown..."]}
}
```

Suggested rhythm: run once in the morning (writes Recovery + Sleep,
plus the recovery-time estimate) and once in the evening (writes the
day's Strain as a provisional value, refreshed to the final value the
next day). The recovery-time estimate is "remaining hours as of the run
time", so it changes every time you run it.

## Limitations and to-do

- No HRV is the biggest gap in the Recovery score; once an HRV source
  exists, make HRV the main term and re-weight.
- VO2max: record it from the band after a GPS outdoor run; not part of
  the formulas yet. It could sit next to the three scores as a
  reference value.
- The sleep-shortening effect on the recovery-time countdown is not
  modelled (the amount is unpublished).
- Formulas are versioned v1 (recovery-time estimate v1.1). When a
  weight or principle changes, update this file and the module docstring
  together.
