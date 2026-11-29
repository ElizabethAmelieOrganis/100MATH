#!/usr/bin/env python3
"""把 results/ 下的轨迹画成图，输出到 results/fig_*.png。

只用标准库读 CSV + matplotlib 作图，不依赖 pandas。
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "results"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DengXian"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 110
plt.rcParams["savefig.dpi"] = 150
plt.rcParams["axes.grid"] = True
plt.rcParams["grid.alpha"] = 0.3


def read_csv(name: str) -> dict[str, list[float]]:
    path = RESULTS / name
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        columns: dict[str, list[float]] = {key: [] for key in header}
        for row in reader:
            for key, value in zip(header, row):
                columns[key].append(float(value))
    return columns


def save(fig, name: str) -> None:
    path = RESULTS / name
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print(f"  {name}  ({path.stat().st_size / 1024:.0f} KB)")


# --------------------------------------------------------------------------
# 图 1：问题 1a 的 0D 压力轨迹
# --------------------------------------------------------------------------
def fig_q1a() -> None:
    data = read_csv("q1a_trace.csv")
    t = data["t_ms"]
    p = data["p_MPa"]
    keep = [(ti, pi) for ti, pi in zip(t, p) if ti <= 3.0]

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot([a for a, _ in keep], [b for _, b in keep], lw=1.8, color="C0")
    ax.axhline(100.0, ls="--", lw=1, color="gray", label="目标 100 MPa")
    ax.annotate("开阀 0.089 ms\n（升压 2.42 MPa）", xy=(0.09, 102.4),
                xytext=(0.55, 102.1), fontsize=9,
                arrowprops=dict(arrowstyle="->", lw=0.8))
    ax.annotate("喷油 2.4 ms\n（压力回落）", xy=(1.3, 101.0),
                xytext=(1.7, 100.7), fontsize=9,
                arrowprops=dict(arrowstyle="->", lw=0.8))
    ax.set_xlabel("周期内时间 t (ms)")
    ax.set_ylabel("油管压力 p (MPa)")
    ax.set_title("问题 1a：0D 模型下单个喷油周期的压力轨迹")
    ax.set_xlim(0, 3.0)
    ax.legend(loc="lower right", fontsize=9)
    save(fig, "fig_q1a_0d.png")


# --------------------------------------------------------------------------
# 图 2：0D 与 1D 的对照
# --------------------------------------------------------------------------
def fig_q1a_vs_1d() -> None:
    zero = read_csv("q1a_trace.csv")
    one = read_csv("q1a_1d_trace.csv")

    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.plot(one["t_ms"], one["p_inlet_MPa"], lw=0.9, color="C3",
            label="1D 入口 x=0")
    ax.plot(one["t_ms"], one["p_outlet_MPa"], lw=0.9, color="C2",
            label="1D 出口 x=L")
    ax.plot(one["t_ms"], one["p_mean_MPa"], lw=2.2, color="C0",
            label="1D 空间平均")
    ax.plot(zero["t_ms"], zero["p_MPa"], lw=2.0, ls="--", color="k",
            label="0D（全管均匀）")
    ax.set_xlim(0, 5.0)
    ax.set_xlabel("周期内时间 t (ms)")
    ax.set_ylabel("压力 p (MPa)")
    ax.set_title("0D 与 1D 对照：空间平均一致，局部摆动差 7.5 倍")
    ax.legend(loc="upper right", fontsize=9, ncol=2)
    save(fig, "fig_q1a_0d_vs_1d.png")


# --------------------------------------------------------------------------
# 图 3：问题 1b 的调整策略
# --------------------------------------------------------------------------
def fig_q1b() -> None:
    data = read_csv("q1b_schedule.csv")
    ramps = sorted(set(data["ramp_s"]))
    colors = {2.0: "C3", 5.0: "C1", 10.0: "C0"}

    fig, axes = plt.subplots(2, 1, figsize=(7.5, 6), sharex=True)
    for ramp in ramps:
        idx = [i for i, r in enumerate(data["ramp_s"]) if r == ramp]
        t = [data["t_s"][i] for i in idx]
        tau = [data["tau_ms"][i] for i in idx]
        p = [data["p_MPa"][i] for i in idx]
        target = [data["p_target_MPa"][i] for i in idx]
        axes[0].plot(t, tau, lw=1.8, color=colors[ramp], label=f"T = {ramp:.0f} s")
        axes[1].plot(t, p, lw=1.4, color=colors[ramp])
        if ramp == 2.0:
            axes[1].plot(t, target, lw=1, ls=":", color="gray", label="目标曲线")

    axes[0].set_ylabel("单向阀开启时长 τ (ms)")
    axes[0].set_title("问题 1b：升压过程的开启时长调整策略")
    axes[0].legend(fontsize=9)
    axes[0].set_xlim(0, 11.5)

    axes[1].axhline(100, ls="--", lw=0.8, color="gray")
    axes[1].axhline(150, ls="--", lw=0.8, color="gray")
    axes[1].set_xlabel("时间 t (s)")
    axes[1].set_ylabel("油管压力 p (MPa)")
    axes[1].legend(fontsize=9, loc="lower right")
    save(fig, "fig_q1b_schedule.png")


# --------------------------------------------------------------------------
# 图 4：问题 2 的压力轨迹
# --------------------------------------------------------------------------
def fig_q2() -> None:
    data = read_csv("q2_pressure_trace.csv")
    t = data["t_s"]
    keep = [i for i, ti in enumerate(t) if ti <= 1.0]

    fig, axes = plt.subplots(2, 1, figsize=(7.5, 6), sharex=True)
    axes[0].plot([t[i] for i in keep], [data["p_pipe_MPa"][i] for i in keep],
                 lw=1.2, color="C0")
    axes[0].axhline(100, ls="--", lw=0.8, color="gray")
    axes[0].set_ylabel("油管压力 (MPa)")
    axes[0].set_title("问题 2：凸轮柱塞泵供油下的压力轨迹（ω = 31.1 rad/s）")

    axes[1].plot([t[i] for i in keep], [data["p_chamber_MPa"][i] for i in keep],
                 lw=1.2, color="C3")
    axes[1].set_xlabel("时间 t (s)")
    axes[1].set_ylabel("柱塞腔压力 (MPa)")
    axes[1].set_xlim(0, 1.0)
    save(fig, "fig_q2_trace.png")


# --------------------------------------------------------------------------
# 图 5：问题 3 的三方案对比
# --------------------------------------------------------------------------
def fig_q3() -> None:
    data = read_csv("q3_comparison.csv")
    t = data["t_s"]

    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.plot(t, data["pA_sync_MPa"], lw=1.0, color="C3",
            label="A 同步喷油（脉动 7.7 MPa）")
    ax.plot(t, data["pB_stagger_MPa"], lw=1.3, color="C0",
            label="B 错开 50 ms（脉动 5.3 MPa）")
    ax.plot(t, data["pD_valve_MPa"], lw=0.9, ls="--", color="C2",
            label="D +10% 余量 + 减压阀")
    ax.axhline(100, ls=":", lw=0.8, color="gray")
    ax.set_xlabel("时间 t (s)")
    ax.set_ylabel("油管压力 (MPa)")
    ax.set_title("问题 3：喷油相位与减压阀对压力脉动的影响")
    ax.set_xlim(0, 0.5)
    ax.legend(fontsize=8.5, loc="lower right")
    save(fig, "fig_q3_compare.png")


def main() -> None:
    print("生成图片：")
    fig_q1a()
    fig_q1a_vs_1d()
    fig_q1b()
    fig_q2()
    fig_q3()


if __name__ == "__main__":
    main()
