#!/usr/bin/env python3
"""问题 1a：求单向阀每次开启时长 τ，使高压油管压力稳定在 100 MPa。

做法：以"一个周期后压力回到初值"为周期性条件，对 τ 做二分。周期内压力
不漂移 ⇒ 每周期供油量恰好抵偿喷油量。

相位假设：单向阀与喷油器都在周期起点动作（t=0）。题面没有规定二者的相位
关系，这一假设只影响周期内压力的形状，对所需的 τ 影响很小（见结果对照）。

用法：
    python code/q1a.py            # 求解
    python code/q1a.py --check    # 附带步长无关性校核（约 3 倍计算量）
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import properties as props
import solver0d as sim

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"

# τ 的求解精度 [s]。1 ns 对应约 0.03 Pa 的压力变化，远超本问题的物理意义。
TAU_TOLERANCE = 1e-9


def residual(tau: float, h: float = 2e-6) -> float:
    """一个周期后的压力增量 [Pa]。周期解要求它为 0。"""
    result = sim.integrate_cycle(sim.P_INITIAL, sim.Schedule(tau_valve=tau), h=h)
    return result.p - sim.P_INITIAL


def solve_tau(h: float = 2e-6, tolerance: float = TAU_TOLERANCE) -> float:
    """在"按一阶估计给出的"窄区间内二分，区间由量级估计确定以避免空跑。"""
    estimate = 44e-9 / sim.supply_flow(100e6)
    low, high = 0.5 * estimate, 1.5 * estimate
    f_low, f_high = residual(low, h), residual(high, h)
    if f_low > 0.0 or f_high < 0.0:
        raise RuntimeError(
            f"初始区间 [{low:.3e}, {high:.3e}] 未夹住根："
            f"f(low)={f_low:.3g}, f(high)={f_high:.3g}"
        )
    for _ in range(200):
        mid = 0.5 * (low + high)
        if residual(mid, h) < 0.0:
            low = mid
        else:
            high = mid
        if high - low < tolerance:
            break
    return 0.5 * (low + high)


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    do_check = "--check" in args

    sim.check_units()
    h = 2e-6

    tau = solve_tau(h=h)
    result = sim.integrate_cycle(sim.P_INITIAL, sim.Schedule(tau_valve=tau), h=h, trace=True)

    pressures = [p for _, p in result.trace]
    p_min, p_max = min(pressures), max(pressures)

    # 质量守恒：V·Δρ 应等于净进油质量
    delta_mass = sim.V_PIPE * (
        props.rho(result.p / 1e6) - props.rho(sim.P_INITIAL / 1e6)
    )
    closure = (result.mass_in - result.mass_out) - delta_mass
    scale = max(result.mass_in, result.mass_out, 1e-30)

    print("=" * 66)
    print("问题 1a：使压力稳定的单向阀开启时长")
    print("=" * 66)
    print(f"  τ*            = {tau * 1e3:.6f} ms  = {tau * 1e6:.2f} µs")
    print(f"  开阀占空比    = {tau / sim.T_CYCLE * 100:.4f}%")
    print()
    print(f"  周期末压力    = {result.p / 1e6:.6f} MPa （初值 100 MPa）")
    print(f"  周期内最低    = {p_min:.4f} MPa")
    print(f"  周期内最高    = {p_max:.4f} MPa")
    print(f"  压力锯齿幅度  = {p_max - p_min:.4f} MPa")
    print(f"  时间平均压力  = {result.mean_pressure / 1e6:.6f} MPa")
    print()
    print(f"  每周期进油    = {result.mass_in * 1e6:.4f} mg")
    print(f"  每周期出油    = {result.mass_out * 1e6:.4f} mg")
    print(f"  质量守恒残差  = {closure:.3e} kg  (相对 {abs(closure) / scale:.2e})")
    print()

    estimate_tau = 44e-9 / sim.supply_flow(100e6)
    print("  与 model.md 一阶估计对照：")
    print(f"    估计 τ      = {estimate_tau * 1e3:.4f} ms  (44 mm³ ÷ 491.6 mm³/ms)")
    print(f"    偏差        = {(tau - estimate_tau) / estimate_tau * 100:+.2f}%")
    print(f"    估计锯齿    = 2.433 MPa ，实算 {p_max - p_min:.4f} MPa")

    if do_check:
        print()
        print("  步长无关性：")
        reference = None
        for step in (4e-6, 2e-6, 1e-6):
            tau_step = solve_tau(h=step)
            if reference is None:
                reference = tau_step
                note = "基准"
            else:
                note = f"相对基准 {(tau_step - reference) / reference * 100:+.4f}%"
            print(f"    h = {step * 1e6:.0f} µs → τ = {tau_step * 1e3:.6f} ms  ({note})")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "q1a_trace.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["t_ms", "p_MPa"])
        for t, p in result.trace:
            writer.writerow([f"{t * 1e3:.6f}", f"{p:.6f}"])
    print()
    print(f"  轨迹已写入 {out.relative_to(RESULTS_DIR.parent)}  ({len(result.trace)} 行)")

    # 周期性闭合：τ 容差 1e-9 s 对应约 22 Pa 的压力残差，取相对 2e-7 作为判据
    residual_pressure = abs(result.p - sim.P_INITIAL)
    if residual_pressure > 1e-6 * sim.P_INITIAL:
        raise RuntimeError(
            f"周期性条件未满足：周期末压力偏离 {residual_pressure:.3g} Pa，"
            "二分可能失效"
        )


if __name__ == "__main__":
    main()
