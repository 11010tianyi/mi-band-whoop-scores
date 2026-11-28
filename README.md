# Mi Band Whoop-Style Scores

[English summary below](#english-summary)

用小米手环的数据，算一套 Whoop 风格的分数：恢复 Recovery、负荷 Strain、
睡眠表现 Sleep Performance，外加一个小米训练状态风格的恢复时长估算。
**非官方复现**，与 Whoop、 小米均无关联；不是医疗建议。

> 诚实的可信度：等效分整体约 60/100（睡眠约 70、负荷约 65、恢复约 50——
> 恢复分最主要的输入 HRV 在小米云端里没有）；恢复时长估算约 50/100（结构
> 和公开口径一致，但系数只靠一个校准点）。看趋势靠谱，别当精确值用。
> 详细推导、校准和提分办法见 [FORMULAS.md](FORMULAS.md)。

## 它能做什么

- **恢复 Recovery（0–100）**：早上出分，绿 ≥67 / 黄 34–66 / 红 ≤33。
  用静息心率相对 30 天均值的变化、睡眠表现和血氧算。
- **负荷 Strain（0–21）**：轻 0–9 / 中 10–13 / 高 14–17 / 极限 18–21。
  用活动时长、运动场次（时长 × 平均心率）和高心率区间加成算。
- **睡眠表现 Sleep Performance（0–100）**：优秀 ≥85 / 够用 70–85 / 差 <70。
  睡眠需求每晚重算（基准 + 睡眠债 + 昨日负荷 − 午睡抵扣），表现 =
  充足度、规律性、效率的加权。
- **恢复时长估算（小时）**：按小米官方口径——恢复时间由单次运动的强度
  决定，是个倒计时。单日初始恢复小时 = 当日负荷 / 10（上限 96），再减去
  从运动结束到现在的小时数。

## 需要什么

- Python 3.10+
- 一份 `health.db`：小米运动健康云端同步出来的本地库，表结构是
  `daily_metrics`、`sleep_segments`、`sport_records`。同步工具见
  [ridd1ot/xiaomi-health-sync](https://github.com/ridd1ot/xiaomi-health-sync)
  （本项目只读这个库，不负责同步）。

## 快速上手

```bash
git clone https://github.com/11010tianyi/mi-band-whoop-scores.git
cd mi-band-whoop-scores
# 把你的 health.db 放到 data/health.db（或用 --db 指定路径）
python3 whoop_scores.py --db data/health.db --date 2026-11-15
```

输出是 JSON，例如（虚构数据）：

```json
{
  "date": "2026-11-15",
  "recovery": 50,
  "strain": 8.8,
  "sleep_performance": 79.0,
  "recovery_hours_est": {"hours_remaining": 0.9, "ready_at": "2026-11-15 09:39"}
}
```

`--date` 的含义：恢复 = 当天早上（夜里 D-1→D），睡眠 = 结束于当天早上
的那一夜，负荷 = 当天白天（当天未过完时为暂定值）。恢复时长估算 = 以
运行时刻为准的剩余小时数。

## 可调参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--db` | `data/health.db` | health.db 的路径 |
| `--date` | 必填 | `YYYY-MM-DD` |
| `--base-need-min` | 450 | 睡眠需求基准（分钟），7.5 小时；目标 8 小时就设 480 |
| `--recovery-hours-per-load` | 10 | 多少负荷点换算成 1 小时初始恢复时间 |
| `--now` | 当前时间 | `YYYY-MM-DD HH:MM`，冻结恢复时长估算的时钟，主要用于测试和复现算例 |

## 校准恢复时长估算

默认系数 10 只靠一个校准点：作者一次中等强度骑行日之后，公式算出次日
早上剩余约 0.9 小时，手环显示 2 小时，差约 1 小时。建议你连续一两周每天
早上把公式的数和手环显示的数记下来对照，再调 `--recovery-hours-per-load`：
公式系统性偏小就调小这个数（比如 9），偏大就调大。

## 建议的运行节奏

- 早上跑一次：写当天的恢复 + 睡眠 + 恢复时长估算。
- 晚上跑一次：写当天的负荷（暂定值），次日中午再跑一次写昨日负荷终值。

## 公式

全部推导、校准、算例和局限见 [FORMULAS.md](FORMULAS.md)。权重或口径一改，
公式文档和模块注释同步改。

## 免责

非官方复现，与 Whoop, Inc. 和小米均无关联，不保证与官方分数一致，不构成
医疗建议。Whoop 不公开精确公式和权重（2025 年同行评议研究确认 14 家可穿戴
厂商没有一家公开权重），这里的公式是按公开结构和公开基准重建的透明代理。

## License

MIT — 见 [LICENSE](LICENSE)。

---

## English summary

An unofficial reimplementation that computes Whoop-style Recovery, Strain
and Sleep Performance scores — plus a Xiaomi Training Status-style
recovery-time estimate — from data synced from the Mi Fitness cloud
(`health.db` as produced by
[xiaomi-health-sync](https://github.com/ridd1ot/xiaomi-health-sync)).
Whoop publishes no formulas or weights, so these are transparent proxy
formulas built from Whoop's public structure, published benchmarks, and
the public Firstbeat/Garmin model for recovery time. Honest credibility:
roughly 60/100 for the scores and 50/100 for the recovery-time estimate —
good for trends, not for exact values. See
[FORMULAS.md](FORMULAS.md) for the full reasoning. Not affiliated with
Whoop, Inc. or Xiaomi; not medical advice. MIT licensed.
