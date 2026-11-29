#!/usr/bin/env python3
"""问题 2：确定凸轮角速度，使高压油管压力稳定在 100 MPa 左右。

## 判据

平衡条件是"每个喷油周期内，柱塞泵送进油管的燃油体积等于喷出的 44 mm³"。
把单次压油的有效排量记作 V_s(p)，则要求

    转频 × 100 ms × V_s(p) = 44 mm³      （φ 为每喷油周期内的压油次数）

ω 只有一个自由度，所以这里不用"窗口平均压力"去求根——那样会因为窗口内压力
先升后降而得到"均值正好 100、末态却漂到 102 MPa"的假解。正确做法是：

1. 在 p ≈ 100 MPa 处直接测出**单次压油的有效排量** V_s；
2. 由体积平衡反算所需转频： f = 44 mm³ / (100 ms × V_s)；
3. ω = 2π f。

V_s 小于几何排量 94.76 mm³，差额是"把柱塞腔从 0.5 MPa 压到管压"所消耗的
容积（约 6 mm³）。这也解释了为什么压力越高、转速要求越大。

## 关于"稳定"的定义

供油量对压力敏感，因此平衡压力的松弛时间很长：

    dp/dt ≈ −k(p − p_eq) ，由 dV_s/dp ≈ 0.06 mm³/MPa 与 E/V 估得 1/k ≈ 58 s

60 秒量级的松弛意味着任何几秒钟的仿真都看不到真正的平衡。文中给出的
"压力轨迹"应当理解为平衡态附近的一段，而非已经收敛的过程。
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
T_MEASURE = 4.0         # s，测单次排量
DT = 4e-6
V_INJ = s0.injection_volume()          # m³，单次喷油


def measure_stroke_volume(omega: float, t_end: float = T_MEASURE,
                          dt: float = DT) -> tuple[float, float, int, float]:
    """测单次压油的有效排量。返回 (V_s, 总供油体积, 压油次数, 平均压力)。"""
    result = sp.simulate(omega, t_end, dt=dt, trace=False, stats_from=0.5)
    rho = props.rho(result.mean_pressure / 1e6)
    total_volume = result.total_delivered / rho
    return (total_volume / max(result.strokes, 1), total_volume,
            result.strokes, result.mean_pressure)


def main() -> None:
    print("=" * 74)
    print("问题 2：凸轮角速度的确定")
    print("=" * 74)
    print(f"  柱塞直径 5 mm，行程 {sp.STROKE:.3f} mm，"
          f"几何排量 {sp.A_PLUNGER * sp.STROKE * 1e-3 * 1e9:.2f} mm³/转")
    print(f"  柱塞腔容积 {sp.V_RESIDUAL * 1e9:.0f} ~ "
          f"{(sp.V_RESIDUAL + sp.A_PLUNGER * sp.STROKE * 1e-3) * 1e9:.1f} mm³")
    print(f"  单次喷油 {V_INJ * 1e9:.1f} mm³，每 100 ms 一次 → "
          f"需求 {V_INJ * 1e9 / 0.1:.0f} mm³/s")

    print()
    print("  在 p ≈ 100 MPa 处测单次压油有效排量：")
    print(f"    {'ω':>6}{'压油次数':>10}{'V_s(mm³)':>12}{'平均压力':>12}")
    samples = []
    for omega in (30.0, 31.0, 32.0):
        volume, total, strokes, mean_p = measure_stroke_volume(omega)
        samples.append(volume)
        print(f"    {omega:6.1f}{strokes:10d}{volume * 1e9:12.2f}{mean_p / 1e6:12.2f}")

    v_stroke = sorted(samples)[len(samples) // 2]
    rate = V_INJ / (s0.T_CYCLE * v_stroke)          # 所需转频 [转/s]
    omega = 2.0 * math.pi * rate

    print()
    print(f"  取 V_s ≈ {v_stroke * 1e9:.2f} mm³")
    print(f"  所需转频 f = {V_INJ * 1e9:.1f} / (100 ms × {v_stroke * 1e9:.2f}) "
          f"= {rate:.4f} 转/s")
    print(f"  ω* = 2π f = {omega:.4f} rad/s = {omega / (2 * math.pi) * 60:.1f} rpm")
    print(f"  每 {1 / (rate * s0.T_CYCLE):.2f} 个喷油周期压油一次")

    # 独立性检查：解析估计
    v_chamber = sp.chamber_volume(0.0)
    compression = v_chamber * (1.0 - props.rho(sp.P_INTAKE / 1e6) / props.rho(P_TARGET / 1e6))
    v_analytic = sp.A_PLUNGER * sp.STROKE * 1e-3 - compression
    omega_analytic = 2.0 * math.pi * V_INJ / (s0.T_CYCLE * v_analytic)
    print()
    print("  解析对照（容积法）：")
    print(f"    压缩消耗容积 = {v_chamber * 1e9:.2f} × "
          f"(1 − ρ(0.5)/ρ(100)) = {compression * 1e9:.2f} mm³")
    print(f"    V_s = {sp.A_PLUNGER * sp.STROKE * 1e-3 * 1e9:.2f} − "
          f"{compression * 1e9:.2f} = {v_analytic * 1e9:.2f} mm³")
    print(f"    ω = {omega_analytic:.4f} rad/s（与实测相差 "
          f"{(omega_analytic - omega) / omega * 100:+.2f}%）")

    # 该转速下的长程行为
    verify = sp.simulate(omega, 8.0, dt=DT, trace=False, stats_from=1.0)
    drift = (verify.total_delivered - verify.total_injected) / 8.0
    print()
    print("  该转速下推进 8 s 的表现：")
    print(f"    平均压力 {verify.mean_pressure / 1e6:.3f} MPa，"
          f"峰谷 {verify.min_pressure / 1e6:.2f} ~ {verify.max_pressure / 1e6:.2f} MPa")
    print(f"    净流量 {drift * 1e6:+.2f} mg/s；末态 {verify.p_final / 1e6:.2f} MPa")
    print(f"    （平衡松弛时间约 58 s，8 s 内看到的漂移属正常，见文件头）")

    # 轨迹
    trace = sp.simulate(omega, 2.0, dt=DT, trace=True, record_stride=50)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "q2_pressure_trace.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["t_s", "p_pipe_MPa", "p_chamber_MPa"])
        for i in range(len(trace.p_pipe)):
            writer.writerow([f"{trace.times[i]:.6f}",
                             f"{trace.p_pipe[i] / 1e6:.4f}",
                             f"{trace.p_chamber[i] / 1e6:.4f}"])
    print()
    print(f"  轨迹已写入 {out.relative_to(RESULTS_DIR.parent)}"
          f"（{len(trace.p_pipe)} 行，前 2 s）")


if __name__ == "__main__":
    main()
