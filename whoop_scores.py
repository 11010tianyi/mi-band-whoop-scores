#!/usr/bin/env python3
"""Whoop-style scores from a Xiaomi band (unofficial reimplementation).

Computes Whoop-style Recovery / Strain / Sleep Performance scores, plus a
recovery-time estimate in the style of Xiaomi's Training Status, from data
synced from the Mi Fitness cloud (SQLite `health.db` as produced by
`xiaomi-health-sync`: tables `daily_metrics`, `sleep_segments`,
`sport_records`).

UNOFFICIAL. Not affiliated with, endorsed by, or connected to Whoop, Inc.
or Xiaomi. Whoop publishes no exact formulas or weights (a 2025 peer-
reviewed evaluation of 14 wearable composite scores confirmed that no
manufacturer discloses weights), so these are transparent proxy formulas
built from Whoop's public structure and published benchmarks, plus the
public Firstbeat/Garmin model for recovery time. They track trends; they
are not Whoop scores and not medical advice.

Credibility, honestly: the equivalent scores are roughly 60/100 as a
stand-in for Whoop (Sleep ~70, Strain ~65, Recovery ~50 — the Recovery
score's dominant input, HRV, is not available from the Mi Fitness cloud).
The recovery-time estimate is roughly 50/100 as a prediction of the
number the band itself shows (its structure matches the published model,
but the load-to-hours coefficient rests on a single calibration point:
after one moderate ride day the formula gave ~0.9 h remaining the next
morning while the band showed 2 h). See FORMULAS.md for the full
reasoning, the calibration, and what would make the numbers better.

Scores:
- Recovery 0-100%: green >=67 / yellow 34-66 / red <=33. Morning value.
- Strain 0-21: light 0-9 / moderate 10-13 / high 14-17 / all-out 18-21.
- Sleep Performance 0-100%: optimal >=85 / sufficient 70-85 / poor <70.
- Recovery time estimate: hours remaining until ready to train hard
  (countdown, capped at 96 h).

Missing inputs (the Mi Fitness cloud has none of these): HRV, respiratory
rate, skin temperature. Recovery is therefore a rough estimate; the
formula has no HRV term.

Usage:
    python3 whoop_scores.py --db data/health.db --date 2026-11-15
    python3 whoop_scores.py --db data/health.db --date 2026-11-15 \\
        --base-need-min 450 --recovery-hours-per-load 10

Output is JSON on stdout. The meaning of --date: recovery = the morning
of that date (night D-1 -> D), sleep = the night ending on that date,
strain = that day (provisional while the day is still in progress).
The recovery-time estimate is "remaining hours as of the run time"
(--now freezes that time, mainly for testing and reproducible examples).
"""
import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# The timezone the synced data is recorded in (dates in health.db are local
# dates). Day boundaries, the noon cut-off for night sleep, and all displayed
# times use this. Change it if your data is recorded in another timezone.
LOCAL_TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "health.db"

BASE_NEED_MIN = 450          # Default sleep-need baseline, 450 min (7.5 h); --base-need-min overrides
STRAIN_BASE = 4.0            # Strain calibration constant (anchor: an ordinary day ~= 11)
STRAIN_GAIN = 14.0
STRAIN_HALF_LOAD = 70.0
RECOVERY_HOURS_PER_LOAD = 10.0  # Recovery-time estimate: load / 10 ~= initial hours (--recovery-hours-per-load overrides)
RECOVERY_HOURS_CAP = 96.0       # Xiaomi/Garmin recovery-time ceiling, 96 h
NO_SESSION_REF_HOUR = 20        # On a day with no session, recovery starts at 20:00


def _ts(d: date, hh: int = 0, mm: int = 0) -> int:
    """Epoch seconds for hh:mm on day d, in LOCAL_TZ.

    Must be explicit: on a machine whose local timezone differs from the
    data's timezone, naive datetimes shift every day boundary and the
    noon cut-off by the offset — a real bug found 2026-12-01, when an
    afternoon nap (16:49-17:27) was merged into that night's sleep and
    sleep performance came out 62.6 instead of 82.1.
    """
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=LOCAL_TZ).timestamp())


def _local(dt: datetime) -> datetime:
    """Convert a naive machine-local (UTC on most servers) datetime to
    LOCAL_TZ, for display only. Internal arithmetic stays naive. """
    return dt.astimezone(LOCAL_TZ)


def merged_night(conn, wake_date: date):
    """合并 wake_date 当天 12:00 前结束的夜间睡眠段（与睡眠核对同一口径）。

    重叠/包含的段只取最长的一段，不重叠的段相加；无论标 main 还是 nap 都算。
    返回 dict 或 None。"""
    noon = _ts(wake_date, 12, 0)
    rows = conn.execute(
        "SELECT bedtime_ts, wake_ts, duration_min, deep_min, light_min, rem_min,"
        " awake_min, awake_count FROM sleep_segments"
        " WHERE date = ? AND wake_ts < ? ORDER BY bedtime_ts",
        (wake_date.isoformat(), noon),
    ).fetchall()
    if not rows:
        return None
    # 分组：下一段入睡早于当前组最晚起床即重叠
    groups = []
    cur = [rows[0]]
    cur_wake = rows[0][1]
    for r in rows[1:]:
        if r[0] < cur_wake:
            cur.append(r)
            cur_wake = max(cur_wake, r[1])
        else:
            groups.append(cur)
            cur = [r]
            cur_wake = r[1]
    groups.append(cur)
    kept = [max(g, key=lambda r: r[2]) for g in groups]
    return {
        "slept_min": sum(r[2] for r in kept),
        "bedtime_ts": min(r[0] for r in kept),
        "wake_ts": max(r[1] for r in kept),
        "deep_min": sum(r[3] or 0 for r in kept),
        "rem_min": sum(r[5] or 0 for r in kept),
        "awake_min": sum(r[6] or 0 for r in kept),
        "awake_count": sum(r[7] or 0 for r in kept),
    }


def day_metrics(conn, d: date):
    row = conn.execute(
        "SELECT steps, activity_calories, intensity_min, hr_resting, hr_avg,"
        " hr_max, spo2_avg, spo2_min, sleep_score, sleep_avg_hr, sleep_avg_spo2,"
        " hr_zone_warmup_min, hr_zone_fat_burn_min, hr_zone_aerobic_min,"
        " hr_zone_anaerobic_min, hr_zone_extreme_min"
        " FROM daily_metrics WHERE date = ?",
        (d.isoformat(),),
    ).fetchone()
    if not row:
        return None
    keys = ["steps", "activity_calories", "intensity_min", "hr_resting", "hr_avg",
            "hr_max", "spo2_avg", "spo2_min", "sleep_score", "sleep_avg_hr",
            "sleep_avg_spo2", "zone_warmup", "zone_fatburn", "zone_aerobic",
            "zone_anaerobic", "zone_extreme"]
    return dict(zip(keys, row))


def day_sessions(conn, d: date):
    rows = conn.execute(
        "SELECT type_name, duration_s, calories, avg_hrm, max_hrm FROM sport_records"
        " WHERE start_time >= ? AND start_time < ? ORDER BY start_time",
        (_ts(d), _ts(d + timedelta(days=1))),
    ).fetchall()
    return [{"type": r[0], "minutes": round(r[1] / 60, 1), "calories": r[2],
             "avg_hr": r[3], "max_hr": r[4]} for r in rows]


def compute_strain(conn, d: date):
    """负荷：load = 活动时长 + 场次项 + 高心率区间加成，再饱和映射到 0-21。

    场次项 = 时长(分) × 平均心率/100（无平均心率按 1.0）。
    校准锚点：普通一天 ≈ 11；走 1 小时 ≈ 8；跑 1 小时 ≈ 13-14。"""
    m = day_metrics(conn, d) or {}
    intensity = m.get("intensity_min") or 0
    sessions = day_sessions(conn, d)
    session_term = sum(
        s["minutes"] * ((s["avg_hr"] or 100) / 100.0) for s in sessions
    )
    zone_bonus = (1.0 * (m.get("zone_aerobic") or 0)
                  + 2.0 * (m.get("zone_anaerobic") or 0)
                  + 3.0 * (m.get("zone_extreme") or 0))
    load = intensity + session_term + zone_bonus
    strain = STRAIN_BASE + STRAIN_GAIN * load / (load + STRAIN_HALF_LOAD)
    return {
        "strain": round(min(21.0, max(0.0, strain)), 1),
        "load": round(load, 1),
        "intensity_min": intensity,
        "sessions": sessions,
        "zone_bonus": round(zone_bonus, 1),
    }


def compute_sleep(conn, wake_date: date, base_need: float = BASE_NEED_MIN):
    """睡眠表现：需求 = 基准 base_need + 睡眠债×0.5 + 昨日负荷加成 − 午睡抵扣（ clamp 360-600）。
    表现 = 0.5×充足度 + 0.25×规律性 + 0.25×效率。"""
    night = merged_night(conn, wake_date)
    if not night:
        return {"sleep_performance": None, "reason": "无睡眠段数据"}
    slept = night["slept_min"]
    # 睡眠债：之前 7 夜相对 450 分钟的缺口，按 0.75^age 衰减，上限 480 分钟
    debt = 0.0
    for age in range(7):
        prior = merged_night(conn, wake_date - timedelta(days=age + 1))
        if prior:
            debt += max(0, base_need - prior["slept_min"]) * (0.75 ** age)
    debt = min(debt, 480.0)
    debt_adder = debt * 0.5
    # 昨日负荷加成：每超过 8 一个点加 0.62/7 小时（Whoop 公开博客数：负荷 15 → 约 37 分钟）
    prev_strain = compute_strain(conn, wake_date - timedelta(days=1))["strain"]
    strain_adder = max(0.0, min(prev_strain, 21.0) - 8.0) * 0.62 * 60 / 7.0
    # 午睡抵扣：昨天白天的午睡段 × 0.9
    nap_rows = conn.execute(
        "SELECT duration_min FROM sleep_segments WHERE date = ? AND kind = 'nap'"
        " AND wake_ts >= ?",
        ((wake_date - timedelta(days=1)).isoformat(), _ts(wake_date - timedelta(days=1), 12, 0)),
    ).fetchall()
    nap_credit = sum(r[0] for r in nap_rows) * 0.9
    need = min(600.0, max(360.0, base_need + debt_adder + strain_adder - nap_credit))
    sufficiency = min(100.0, 100.0 * slept / need)
    # 规律性：最近 5 夜入睡/起床时刻相对各自均值的平均绝对偏差
    def mad_score(offsets):
        if len(offsets) < 2:
            return None
        mean = sum(offsets) / len(offsets)
        mad_h = sum(abs(o - mean) for o in offsets) / len(offsets) / 60.0
        return max(0.0, 100.0 - 60.0 * mad_h)
    bed_offsets, wake_offsets = [], []
    for back in range(5):
        n = merged_night(conn, wake_date - timedelta(days=back))
        if not n:
            continue
        midnight = _ts(wake_date - timedelta(days=back))
        bed_offsets.append((n["bedtime_ts"] - midnight) / 60.0)
        wake_offsets.append((n["wake_ts"] - midnight) / 60.0)
    bed_score = mad_score(bed_offsets)
    wake_score = mad_score(wake_offsets)
    consistency = None
    if bed_score is not None and wake_score is not None:
        consistency = (bed_score + wake_score) / 2.0
    elif bed_score is not None:
        consistency = bed_score
    elif wake_score is not None:
        consistency = wake_score
    # 效率：在床时间里实际睡着的占比
    in_bed = (night["wake_ts"] - night["bedtime_ts"]) / 60.0
    efficiency = 100.0 * slept / in_bed if in_bed > 0 else None
    parts = [p for p in (sufficiency, consistency, efficiency) if p is not None]
    perf = 0.5 * sufficiency
    if consistency is not None:
        perf += 0.25 * consistency
    if efficiency is not None:
        perf += 0.25 * efficiency
    return {
        "sleep_performance": round(perf, 1),
        "slept_min": slept,
        "need_min": round(need, 0),
        "sufficiency": round(sufficiency, 1),
        "consistency": round(consistency, 1) if consistency is not None else None,
        "efficiency": round(efficiency, 1) if efficiency is not None else None,
        "debt_min": round(debt, 0),
        "debt_adder_min": round(debt_adder, 0),
        "strain_adder_min": round(strain_adder, 0),
        "nap_credit_min": round(nap_credit, 0),
        "prev_day_strain": prev_strain,
        "bedtime": datetime.fromtimestamp(night["bedtime_ts"], tz=LOCAL_TZ).strftime("%H:%M"),
        "wake": datetime.fromtimestamp(night["wake_ts"], tz=LOCAL_TZ).strftime("%H:%M"),
    }


def compute_recovery(conn, d: date, base_need: float = BASE_NEED_MIN):
    """恢复：65 − 4×(静息心率−30天均值) + 0.25×(睡眠表现−70) + 血氧修正。

    无 HRV：这是粗估。静息心率高 1 次扣 4 分；睡眠表现 70 分为中线。
    血氧均值低于 95 每低 1 个点扣 5 分。"""
    m = day_metrics(conn, d)
    sleep = compute_sleep(conn, d, base_need)
    if not m or m.get("hr_resting") is None:
        return {"recovery": None, "reason": "无当日静息心率"}
    if sleep.get("sleep_performance") is None:
        return {"recovery": None, "reason": "无睡眠表现分"}
    baseline_row = conn.execute(
        "SELECT AVG(hr_resting) FROM daily_metrics"
        " WHERE date >= ? AND date < ? AND hr_resting IS NOT NULL",
        ((d - timedelta(days=30)).isoformat(), d.isoformat()),
    ).fetchone()
    baseline = baseline_row[0] if baseline_row else None
    if baseline is None:
        return {"recovery": None, "reason": "无 30 天静息心率基线"}
    delta = m["hr_resting"] - baseline
    spo2 = m.get("spo2_avg")
    spo2_adj = -5.0 * max(0.0, 95.0 - spo2) if spo2 is not None else 0.0
    rec = 65.0 - 4.0 * delta + 0.25 * (sleep["sleep_performance"] - 70.0) + spo2_adj
    return {
        "recovery": int(round(min(100.0, max(1.0, rec)))),
        "rhr": m["hr_resting"],
        "rhr_baseline_30d": round(baseline, 1),
        "rhr_delta": round(delta, 1),
        "spo2_avg": spo2,
        "sleep_performance": sleep["sleep_performance"],
        "note": "无 HRV 数据，恢复分为粗估（误差约 ±15）",
    }


def day_session_ends(conn, d: date):
    """当日各场次的结束时刻（本地时间）。"""
    rows = conn.execute(
        "SELECT start_time, duration_s FROM sport_records"
        " WHERE start_time >= ? AND start_time < ? ORDER BY start_time",
        (_ts(d), _ts(d + timedelta(days=1))),
    ).fetchall()
    return [datetime.fromtimestamp(r[0] + r[1]) for r in rows]


def compute_recovery_hours(conn, d: date, now: datetime = None,
                             per_load: float = RECOVERY_HOURS_PER_LOAD):
    """恢复时长估算：以运行时刻为准的剩余小时数。

    口径（小米官网 + Firstbeat/Garmin 公开资料）：恢复时间由单次运动的
    EPOC（强度×时长）决定，是个倒计时。这里用当日负荷 load 作 EPOC 代理，
    单日初始恢复小时 = load / per_load（上限 96），再减去从该日最后一次运动结束
    （无场次取当天 20:00）到现在的小时数；取最近 3 天（D-2、D-1、D）里的
    最大值，低于 0 按 0。睡眠对倒计时的缩短作用未计入（幅度未公开）。
    当天负荷是暂定值时（早上刚起床），今天这项贡献接近 0，不影响结果。
    """
    now = now or datetime.now()
    basis = []
    remaining = 0.0
    for back in (2, 1, 0):
        day = d - timedelta(days=back)
        m = day_metrics(conn, day)
        sessions = day_sessions(conn, day)
        if m is None and not sessions:
            continue
        load = compute_strain(conn, day)["load"]
        initial = min(load / per_load, RECOVERY_HOURS_CAP)
        ends = day_session_ends(conn, day)
        if ends:
            ref = max(ends)
            ref_kind = "last_session_end"
        else:
            # 20:00 in LOCAL_TZ, converted back to the naive frame used
            # for arithmetic; a naive 20:00 would land 8 h late on a UTC
            # machine and inflate the remaining hours by up to 8 h.
            ref = datetime(day.year, day.month, day.day, NO_SESSION_REF_HOUR, 0,
                           tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)
            ref_kind = "no_session_20h"
        if ref > now:
            # 恢复起点还没到（比如今天 20:00 的兜底起点），这天暂无恢复窗口
            continue
        elapsed_h = (now - ref).total_seconds() / 3600.0
        rem = initial - elapsed_h
        basis.append({
            "date": day.isoformat(),
            "load": load,
            "initial_hours": round(initial, 1),
            "ref_time": _local(ref).strftime("%Y-%m-%d %H:%M"),
            "ref_kind": ref_kind,
            "elapsed_h": round(elapsed_h, 1),
            "remaining": round(rem, 1),
        })
        remaining = max(remaining, rem)
    if not basis:
        return {"hours_remaining": None, "reason": "近 3 天无数据"}
    hours = round(max(0.0, remaining), 1)
    ready = now + timedelta(hours=hours)
    return {
        "hours_remaining": hours,
        "ready_at": _local(ready).strftime("%Y-%m-%d %H:%M"),
        "ready_label": ("今天 " if _local(ready).date() == _local(now).date() else "明天 ")
                       + _local(ready).strftime("%H:%M"),
        "basis": basis,
        "note": "估算：load/10 换算初始恢复小时再随时间衰减；非手环原值，"
                "睡眠缩短作用未计入",
    }


def main():
    ap = argparse.ArgumentParser(
        description="Whoop-style scores from a Xiaomi band (unofficial reimplementation).")
    ap.add_argument("--db", default=str(DEFAULT_DB),
                    help="path to health.db (default: data/health.db next to this script)")
    ap.add_argument("--date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--base-need-min", type=float, default=BASE_NEED_MIN,
                    help="sleep-need baseline in minutes (default: 450)")
    ap.add_argument("--recovery-hours-per-load", type=float,
                    default=RECOVERY_HOURS_PER_LOAD,
                    help="load points per initial recovery hour (default: 10)")
    ap.add_argument("--now", default=None,
                    help="'YYYY-MM-DD HH:MM' to freeze the recovery-time clock"
                         " (default: current time; mainly for testing)")
    args = ap.parse_args()
    d = date.fromisoformat(args.date)
    # --now is a wall-clock time in LOCAL_TZ; convert it to the naive
    # frame the arithmetic uses, so the example reproduces on any machine.
    now = (datetime.strptime(args.now, "%Y-%m-%d %H:%M")
           .replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)
           if args.now else None)
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        sleep = compute_sleep(conn, d, args.base_need_min)
        rec = compute_recovery(conn, d, args.base_need_min)
        strain = compute_strain(conn, d)
        rec_hours = compute_recovery_hours(conn, d, now, args.recovery_hours_per_load)
        out = {
            "date": d.isoformat(),
            "recovery": rec.get("recovery"),
            "recovery_detail": rec,
            "strain": strain["strain"],
            "strain_detail": strain,
            "sleep_performance": sleep.get("sleep_performance"),
            "sleep_detail": sleep,
            "recovery_hours_est": rec_hours,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
