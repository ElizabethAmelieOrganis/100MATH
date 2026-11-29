#!/usr/bin/env python3
"""问题 1b：把压力从 100 MPa 升到 150 MPa，分别在约 2 s / 5 s / 10 s 内完成，
再稳定在 150 MPa。求单向阀开启时长的调整策略 τ(t)。

做法：按周期推进。第 k 个周期开始时压力 p_k，在目标曲线上取该周期末的目标压力
p_goal，解出使"一周期后压力恰好等于 p_goal"的 τ_k。

求根用牛顿迭代而不是二分：解析估计给初值，解析斜率给方向，通常 2~3 次积分
就收敛到 1 kPa 以内。这样每个周期的计算量比二分少 5 倍——本机有偶发的进程级
内存错误，计算量越小越不容易触发。

目标曲线取线性爬升：
    p*(t) = 100 + 50·t/T   (t < T)，  之后恒为 150 MPa
题目只要求"经过约 2/5/10 s 的调整过程"，未规定形状；线性最易解释。

本题的物理核心：150 MPa 时供油压差只剩 10 MPa，孔口供油能力降到 100 MPa 工况
的 √(10/60) ≈ 41%，所以维持 150 MPa 需要的开阀时长约为维持 100 MPa 的 2.4 倍。
"""

from __future__ import annotations

import csv
from pathlib import Path

import properties as props
import solver0d as sim

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"

P_LOW = 100e6
P_HIGH = 150e6
RAMPS = (2.0, 5.0, 10.0)
SETTLE = 1.5            # s，到达目标后继续推进，用于观察是否稳住
H = 2e-6                # 积分步长 [s]
P_TOL = 1e3             # 求根收敛判据 [Pa]


def target_pressure(t: float, ramp: float) -> float:
    if t >= ramp:
        return P_HIGH
    return P_LOW + (P_HIGH - P_LOW) * (t / ramp)


def _cycle_end(p_start: float, tau: float) -> float:
    return sim.integrate_cycle(p_start, sim.Schedule(tau_valve=tau), h=H).p


def _analytic_tau(p_start: float, p_goal: float) -> float:
    """由质量平衡给出的 τ 初值。"""
    p_mid = 0.5 * (p_start + p_goal)
    q_unit = sim.supply_flow(p_mid)
    if q_unit <= 0.0:
        return 1e-3
    dm_need = sim.V_PIPE * (props.rho(p_goal / 1e6) - props.rho(p_start / 1e6))
    dm_out = props.rho(p_mid / 1e6) * sim.injection_volume()
    return (dm_need + dm_out) / (sim.RHO_SUPPLY * q_unit)


def _analytic_slope(p_start: float) -> float:
    """d(p_end)/dτ [Pa/s]，由 dp = E·dm/(ρV) 与 dm = ρ_in·Q·dτ 得到。"""
    p_mid = 0.5 * (p_start + P_HIGH)
    q_unit = sim.supply_flow(p_mid)
    e_pa = props.E(p_mid / 1e6) * 1e6
    rho_mid = props.rho(p_mid / 1e6)
    return e_pa * sim.RHO_SUPPLY * q_unit / (sim.V_PIPE * rho_mid)


def solve_tau(p_start: float, p_goal: float, guess: float | None = None) -> float:
    """牛顿迭代求 τ，返回使周期末压力等于 p_goal 的开阀时长。"""
    tau = guess if guess is not None else _analytic_tau(p_start, p_goal)
    slope = _analytic_slope(p_start)
    tau_prev: float | None = None
    p_prev: float | None = None
    for _ in range(6):
        pressure = _cycle_end(p_start, tau)
        error = pressure - p_goal
        if abs(error) < P_TOL:
            break
        if p_prev is not None and abs(tau - tau_prev) > 1e-15:
            measured = (pressure - p_prev) / (tau - tau_prev)
            if measured > 0.0:
                slope = measured          # 用实测割线替换解析斜率
        tau_prev, p_prev = tau, pressure
        tau = max(0.0, tau - error / slope)
    return tau


def plan(ramp: float) -> list[dict]:
    """按周期规划 τ(t)，返回控制表。"""
    schedule: list[dict] = []
    pressure = P_LOW
    guess: float | None = None
    cycles = int(round((ramp + SETTLE) / sim.T_CYCLE))
    for k in range(cycles):
        t_end = (k + 1) * sim.T_CYCLE
        goal = target_pressure(t_end, ramp)
        p_before = pressure
        tau = solve_tau(p_before, goal, guess)
        guess = tau                      # 下个周期直接用它当初值
        pressure = _cycle_end(p_before, tau)
        schedule.append({
            "cycle": k + 1, "t": t_end, "p_start": p_before,
            "p_end": pressure, "p_target": goal, "tau": tau,
        })
    return schedule


def main() -> None:
    sim.check_units()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "q1b_schedule.csv"

    print("=" * 74)
    print("问题 1b：100 → 150 MPa 的供油调整策略")
    print("=" * 74)
    print(f"  喷油周期 {sim.T_CYCLE * 1e3:.0f} ms，积分步长 {H * 1e6:.0f} µs")

    header = ["ramp_s", "cycle", "t_s", "p_MPa", "p_target_MPa", "tau_ms"]
    rows: list[list[str]] = []
    summaries: list[dict] = []

    for ramp in RAMPS:
        schedule = plan(ramp)
        n_ramp = int(round(ramp / sim.T_CYCLE))
        summaries.append({
            "ramp": ramp,
            "tau_initial": schedule[0]["tau"],
            "tau_arrive": schedule[n_ramp - 1]["tau"],
            "tau_hold": schedule[-1]["tau"],
            "p_final": schedule[-1]["p_end"],
        })
        for item in schedule:
            rows.append([
                f"{ramp:.1f}", item["cycle"], f"{item['t']:.3f}",
                f"{item['p_end'] / 1e6:.4f}", f"{item['p_target'] / 1e6:.4f}",
                f"{item['tau'] * 1e3:.6f}",
            ])
        # 每个方案跑完立刻落盘，中断也不会丢掉已完成的部分
        with out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
        print(f"  {ramp:4.0f} s 方案完成（{len(schedule)} 个周期）")

    print()
    print(f"  {'调整时间':>8}{'初始 τ(ms)':>14}{'到达时 τ(ms)':>16}"
          f"{'稳定后 τ(ms)':>16}{'末态(MPa)':>14}")
    for s in summaries:
        print(f"  {s['ramp']:8.1f}{s['tau_initial'] * 1e3:14.4f}"
              f"{s['tau_arrive'] * 1e3:16.4f}{s['tau_hold'] * 1e3:16.4f}"
              f"{s['p_final'] / 1e6:14.4f}")

    q100 = sim.supply_flow(100e6)
    q150 = sim.supply_flow(150e6)
    tau100 = sim.injection_volume() / q100
    tau150 = sim.injection_volume() / q150
    print()
    print("  物理背景（解析量级）：")
    print(f"    供油压差 60 → 10 MPa，孔口能力 {q100 / 1e-6:.1f} → "
          f"{q150 / 1e-6:.1f} mm³/ms（{q150 / q100 * 100:.0f}%）")
    print(f"    维持 100 MPa 需 τ ≈ {tau100 * 1e3:.4f} ms，"
          f"维持 150 MPa 需 τ ≈ {tau150 * 1e3:.4f} ms（{tau150 / tau100:.2f} 倍）")

    print()
    print("  10 s 方案轨迹（每 1 s 一点）：")
    print(f"    {'t(s)':>6}{'目标(MPa)':>12}{'实际(MPa)':>12}{'τ(ms)':>10}")
    for row in rows:
        if row[0] != "10.0":
            continue
        t = float(row[2])
        if abs(t - round(t)) < 1e-9 and t <= 11.5:
            print(f"    {t:6.2f}{float(row[4]):12.3f}{float(row[3]):12.3f}"
                  f"{float(row[5]):10.4f}")

    print()
    print(f"  控制表已写入 {out.relative_to(RESULTS_DIR.parent)}（{len(rows)} 行）")


if __name__ == "__main__":
    main()
