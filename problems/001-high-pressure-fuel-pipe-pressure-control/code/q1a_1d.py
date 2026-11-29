#!/usr/bin/env python3
"""问题 1a 的 1D 校核：用 0D 求出的 τ，考察 1D 的压力波形。

回答的问题是：0D 报出的"锯齿 2.42 MPa"与真实波动差多少，波形长什么样。
"""

from __future__ import annotations

import csv
from pathlib import Path

import solver0d as s0
import solver1d as s1

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
TAU = 0.089367e-3       # 0D 求得的单向阀开启时长


def main() -> None:
    nodes = 120
    result = s1.simulate(nodes=nodes, tau_valve=TAU, cycles=1)

    times = result["times"]
    p_in = result["p_inlet"]
    p_out = result["p_outlet"]
    p_mean = result["p_mean"]

    def stats(values: list[float]) -> tuple[float, float, float]:
        lo = min(values) / 1e6
        hi = max(values) / 1e6
        mean = sum(values) / len(values) / 1e6
        return lo, hi, mean

    lo_i, hi_i, mean_i = stats(p_in)
    lo_o, hi_o, mean_o = stats(p_out)
    lo_m, hi_m, mean_m = stats(p_mean)

    print("=" * 72)
    print(f"问题 1a 的 1D 校核（N={nodes}，Δt={result['dt'] * 1e6:.2f} µs，"
          f"τ={TAU * 1e3:.6f} ms）")
    print("=" * 72)
    print(f"  {'位置':<10}{'最低(MPa)':>12}{'最高(MPa)':>12}{'幅值(MPa)':>12}{'时均(MPa)':>12}")
    for label, (lo, hi, mean) in (
        ("入口 x=0", (lo_i, hi_i, mean_i)),
        ("出口 x=L", (lo_o, hi_o, mean_o)),
        ("空间平均", (lo_m, hi_m, mean_m)),
    ):
        print(f"  {label:<10}{lo:12.3f}{hi:12.3f}{hi - lo:12.3f}{mean:12.3f}")

    print()
    print("  0D 对照：最低 100.000  最高 102.422  幅值 2.422  时均 100.028")
    print(f"  幅值放大倍数（空间平均 vs 0D）= {(hi_m - lo_m) / 2.422:.2f} 倍")

    print()
    print("  波形采样（每 0.5 ms 一点，空间平均压力 MPa）：")
    stride = max(1, int(round(0.5e-3 / result["dt"])))
    for k in range(0, len(times), stride):
        print(f"    t={times[k] * 1e3:6.2f} ms   p̄={p_mean[k] / 1e6:8.3f}   "
              f"入口={p_in[k] / 1e6:8.3f}   出口={p_out[k] / 1e6:8.3f}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / "q1a_1d_trace.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["t_ms", "p_inlet_MPa", "p_outlet_MPa", "p_mean_MPa"])
        for t, a, b, c in zip(times, p_in, p_out, p_mean):
            writer.writerow([f"{t * 1e3:.6f}", f"{a / 1e6:.6f}",
                             f"{b / 1e6:.6f}", f"{c / 1e6:.6f}"])
    print()
    print(f"  轨迹已写入 {out.relative_to(RESULTS_DIR.parent)}（{len(times)} 行）")


if __name__ == "__main__":
    main()
