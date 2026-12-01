#!/usr/bin/env python3
"""Build a small SYNTHETIC health.db for the worked examples in FORMULAS.md.

All values are invented (seeded random, plausible ranges) — no real person's
data. Schema matches what xiaomi-health-sync writes: daily_metrics,
sleep_segments, sport_records.
"""
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# Wall-clock timezone for the synthetic timestamps; must match LOCAL_TZ in
# whoop_scores.py, or the worked example in FORMULAS.md will not reproduce.
LOCAL_TZ = ZoneInfo("Asia/Shanghai")

random.seed(42)
OUT = str(Path(__file__).resolve().parent / "synth_health.db")
END = date(2026, 11, 15)          # example day in FORMULAS.md
START = END - timedelta(days=34)  # 35 days of history (30-day RHR baseline)

conn = sqlite3.connect(OUT)
conn.executescript("""
DROP TABLE IF EXISTS daily_metrics;
DROP TABLE IF EXISTS sleep_segments;
DROP TABLE IF EXISTS sport_records;
CREATE TABLE daily_metrics (
  date TEXT PRIMARY KEY, steps INTEGER, activity_calories INTEGER,
  intensity_min INTEGER, hr_resting INTEGER, hr_avg INTEGER, hr_max INTEGER,
  spo2_avg INTEGER, spo2_min INTEGER, sleep_score INTEGER,
  sleep_avg_hr INTEGER, sleep_avg_spo2 INTEGER,
  hr_zone_warmup_min INTEGER, hr_zone_fat_burn_min INTEGER,
  hr_zone_aerobic_min INTEGER, hr_zone_anaerobic_min INTEGER,
  hr_zone_extreme_min INTEGER);
CREATE TABLE sleep_segments (
  date TEXT, bedtime_ts INTEGER, wake_ts INTEGER, duration_min INTEGER,
  kind TEXT, deep_min INTEGER, light_min INTEGER, rem_min INTEGER,
  awake_min INTEGER, awake_count INTEGER, avg_hr INTEGER, avg_spo2 INTEGER);
CREATE TABLE sport_records (
  start_time INTEGER PRIMARY KEY, end_time INTEGER, sport_type INTEGER,
  type_name TEXT, duration_s INTEGER, calories INTEGER,
  avg_hrm INTEGER, max_hrm INTEGER);
""")

def ts(d, hh, mm):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=LOCAL_TZ).timestamp())

# One ride on 2026-11-14, 21:18, 46 min — the recovery-hours example.
RIDE_DAY = date(2026, 11, 14)

d = START
while d <= END:
    if d == RIDE_DAY:
        steps, cal, intensity = 9304, 669, 62
        zones = (8, 20, 0, 0, 0)
    elif d == END:
        steps, cal, intensity = 7012, 430, 35
        zones = (6, 14, 2, 0, 0)
    else:
        steps = random.randint(5800, 9200)
        cal = random.randint(380, 640)
        intensity = random.randint(26, 68)
        zones = (random.randint(4, 14), random.randint(8, 24),
                 random.randint(0, 8), random.randint(0, 1), 0)
    # Resting HR: baseline ~66, example day a little elevated (70).
    rhr = 70 if d == END else random.randint(63, 69)
    conn.execute(
        "INSERT INTO daily_metrics VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (d.isoformat(), steps, cal, intensity, rhr,
         random.randint(68, 78), random.randint(120, 150),
         random.randint(95, 96), random.randint(92, 93),
         random.randint(74, 88), random.randint(66, 72),
         random.randint(95, 96), *zones))
    # One main sleep segment ending on this morning (except the first day).
    if d > START:
        bed_h, bed_m = random.choice([(23, 25), (23, 30), (23, 45), (0, 5), (0, 20)])
        wake_h, wake_m = random.choice([(7, 5), (7, 11), (7, 26), (7, 40)])
        prev = d - timedelta(days=1)
        bed = int(datetime(prev.year, prev.month, prev.day, bed_h, bed_m, tzinfo=LOCAL_TZ).timestamp())
        wake = int(datetime(d.year, d.month, d.day, wake_h, wake_m, tzinfo=LOCAL_TZ).timestamp())
        if d == END:
            bed = int(datetime(prev.year, prev.month, prev.day, 23, 45, tzinfo=LOCAL_TZ).timestamp())
            wake = int(datetime(d.year, d.month, d.day, 7, 20, tzinfo=LOCAL_TZ).timestamp())
        dur = (wake - bed) // 60 - random.randint(10, 30)
        deep = random.randint(95, 135)
        rem = random.randint(85, 120)
        conn.execute(
            "INSERT INTO sleep_segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (d.isoformat(), bed, wake, dur, "main", deep,
             max(0, dur - deep - rem), rem, random.randint(10, 30),
             random.randint(0, 3), random.randint(66, 71),
             random.randint(95, 96)))
    d += timedelta(days=1)

# The ride: 2026-11-14 21:18, 46 min, avg HR 117, max 146, 243 kcal.
start = ts(RIDE_DAY, 21, 18)
conn.execute(
    "INSERT INTO sport_records VALUES (?,?,?,?,?,?,?,?)",
    (start, start + 46 * 60, 6, "户外骑行", 46 * 60, 243, 117, 146))
conn.commit()
print("wrote", OUT)
print("rows:", conn.execute("SELECT COUNT(*) FROM daily_metrics").fetchone()[0],
      "daily /",
      conn.execute("SELECT COUNT(*) FROM sleep_segments").fetchone()[0],
      "segments /",
      conn.execute("SELECT COUNT(*) FROM sport_records").fetchone()[0],
      "sessions")
conn.close()
