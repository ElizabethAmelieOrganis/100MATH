#!/usr/bin/env python3
"""问题 3：双喷油嘴 + D 处单向减压阀的控制方案。

## 三个要回答的问题

1. **喷油策略怎么调整**：两个喷嘴"喷油规律相同"，但相位自由。同步喷油会让压力
   凹陷叠加；错开半个周期（50 ms）能把需求峰值削平。两种都算，比较脉动。
2. **供油策略怎么调整**：需求翻倍（880 mm³/s），泵速要相应翻倍。
3. **减压阀怎么控**：先算它的能力——1.4 mm 孔、100 MPa 压差下约
   634 mm³/ms，是平均需求（0.88 mm³/ms）的约 700 倍。这个悬殊决定了它只能
   工作在极小开度，也决定了控制律必须是"细调"而不是"开关"。

## 方案

泵速按需求匹配并留 ~10% 余量；减压阀以比例开度吸收余量。这样即使泵速有
偏差，压力也能靠阀维持，而不必像问题 2 那样依赖"转速精确等于需求"。
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import properties as props
import solver0d as s0
import solver_pump as sp

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"

P_TARGET = 100e6
T_MEASURE = 4.0
DT = 4e-6
V_INJ = s0.injection_volume()
DEMAND_RATE = 2.0 * V_INJ / s0.T_CYCLE          # 两个喷嘴，m³/s


def stroke_volume(omega: float, injectors: int = 2,
                  phase: float = 0.0, t_end: float = T_MEASURE) -> tuple[float, int, float]:
    """测单次压油有效排量与平均压力。"""
    r = sp.simulate(omega, t_end, dt=DT, trace=False, stats_from=0.5,
                    injectors=injectors, injector_phase=phase)
    rho = props.rho(r.mean_pressure / 1e6)
    return r.total_delivered / rho / max(r.strokes, 1), r.strokes, r.mean_pressure


def matched_omega() -> float:
    """由体积平衡反算所需角速度。"""
    trial = 62.0
    v_s, _, _ = stroke_volume(trial)
    rate = DEMAND_RATE / v_s
    return 2.0 * math.pi * rate


def valve_capacity(p_pipe: float) -> float:
    """减压阀全开时的泄流能力 [m³/s]。"""
    return (s0.C_D * sp.A_VALVE
            * math.sqrt(2.0 * max(p_pipe - sp.P_INTAKE, 0.0) / props.rho(p_pipe / 1e6)))


def run_case(name: str, omega: float, phase: float, valve: float,
             t_end: float = 6.0) -> dict:
    r = sp.simulate(omega, t_end, dt=DT, trace=False, stats_from=1.0,
                    injectors=2, injector_phase=phase, valve_fraction=valve)
    return {
        "name": name,
        "omega": omega,
        "phase": phase,
        "valve": valve,
        "mean": r.mean_pressure,
        "min": r.min_pressure,
        "max": r.max_pressure,
        "supply": r.total_delivered,
        "demand": r.total_injected,
    }


def main() -> None:
    print("=" * 76)
    print("问题 3：双喷油嘴 + 减压阀的控制方案")
    print("=" * 76)
    print(f"  单喷嘴 {V_INJ * 1e9:.1f} mm³/100 ms，双喷嘴需求 "
          f"{DEMAND_RATE * 1e9:.0f} mm³/s")
    print(f"  减压阀出口 d=1.4 mm，100 MPa 时全开能力 "
          f"{valve_capacity(100e6) * 1e6:.1f} mm³/ms "
          f"= 平均需求的 {valve_capacity(100e6) / DEMAND_RATE:.0f} 倍")

    omega0 = matched_omega()
    print()
    print(f"  供油匹配所需转速 ω = {omega0:.3f} rad/s "
          f"= {omega0 / (2 * math.pi) * 60:.0f} rpm（问题 2 的约 2 倍）")

    cases = [
        run_case("A 同步喷油、无减压阀", omega0, 0.0, 0.0),
        run_case("B 错开 50 ms、无减压阀", omega0, 0.05, 0.0),
    ]

    # 方案 C：泵留 10% 余量，减压阀按比例开度吸收
    omega_c = omega0 * 1.10
    excess = DEMAND_RATE * 0.10
    u = excess / valve_capacity(P_TARGET)
    cases.append(run_case("C 错开 +10% 余量、无阀", omega_c, 0.05, 0.0))
    cases.append(run_case("D 错开 +10% 余量 + 减压阀", omega_c, 0.05, u))

    print()
    print(f"  {'方案':<26}{'ω(rad/s)':>10}{'开度':>10}{'均值(MPa)':>11}"
          f"{'峰谷(MPa)':>16}")
    for c in cases:
        span = f"{c['min'] / 1e6:.2f}~{c['max'] / 1e6:.2f}"
        print(f"  {c['name']:<26}{c['omega']:10.2f}{c['valve']:10.2e}"
              f"{c['mean'] / 1e6:11.3f}{span:>16}")

    print()
    print(f"  方案 D 的减压阀开度 u = {u:.3e}，等效占空比 {u * 100:.4f}%")
    print(f"    即每个 100 ms 周期只需开启约 "
          f"{u * s0.T_CYCLE * 1e6:.1f} µs，或保持 {u * 100:.3f}% 的微小开度")
    print(f"    泵多供的 {excess * 1e9:.0f} mm³/s 全部经此阀回流")

    # 三方案轨迹（同一时间轴，供对比作图）
    def trace_case(omega: float, phase: float, valve: float):
        return sp.simulate(omega, 0.5, dt=DT, trace=True, stats_from=0.0,
                           record_stride=50, injectors=2,
                           injector_phase=phase, valve_fraction=valve)

    ta = trace_case(omega0, 0.0, 0.0)
    tb = trace_case(omega0, 0.05, 0.0)
    td = trace_case(omega_c, 0.05, u)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "q3_comparison.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["t_s", "pA_sync_MPa", "pB_stagger_MPa", "pD_valve_MPa"])
        for i in range(min(len(ta.p_pipe), len(tb.p_pipe), len(td.p_pipe))):
            writer.writerow([f"{ta.times[i]:.6f}",
                             f"{ta.p_pipe[i] / 1e6:.4f}",
                             f"{tb.p_pipe[i] / 1e6:.4f}",
                             f"{td.p_pipe[i] / 1e6:.4f}"])
    print()
    print(f"  三方案轨迹已写入 {out.relative_to(RESULTS_DIR.parent)}"
          f"（{min(len(ta.p_pipe), len(tb.p_pipe), len(td.p_pipe))} 行，前 0.5 s）")


if __name__ == "__main__":
    main()
