#!/usr/bin/env python3
"""1D 特征线法（MOC）求解器：与 0D 结果对照。

方程（略去对流项的标准水锤方程）：

    ∂p/∂t + (ρ a²/A) ∂Q/∂x = 0
    ∂Q/∂t + (A/ρ) ∂p/∂x + (ρ f /(2 D A)) Q|Q| = 0

沿特征线 dx/dt = ±a 化为相容关系：

    C+ : p + B Q = p_A + B Q_A − R Q_A|Q_A|
    C− : p − B Q = p_B − B Q_B + R Q_B|Q_B|

    B = ρa/A（特征阻抗）      R = ρ f Δx /(2 D A²)

两端边界与 0D 完全一致，差异只来自波在管内的传播：
  入口 x=0 : 单向阀 + 孔口方程 Q = C_d A_x√(2(p_res−p)/ρ)
  出口 x=L : 喷油流量按图 2 的梯形给定

简化与假设（写论文时要列明）：
  * 波速 a 取 100 MPa 处的常数 √(E/ρ)，不做随压力变化——变波速会破坏
    固定网格上的 Courant=1 条件。E 在 100~150 MPa 间变化使 a 变动约 10%，
    这是本模型的已知误差来源。
  * 密度同样取 100 MPa 处的常数 850 kg/m³。
  * 摩阻用准定常 Darcy 公式，层流 f=64/Re、湍流用 Blasius f=0.3164·Re^-0.25。
    燃油黏度题目未给，取 μ=3 mPa·s；它只影响振荡衰减的快慢，不影响波速。
"""

from __future__ import annotations

import math

import properties as props
import solver0d as s0

# --------------------------------------------------------------------------
# 常量：几何与工况沿用 0D 的那一套，避免两套参数各说各话
# --------------------------------------------------------------------------
P_REF = 100.0                       # MPa，线性化参考点
RHO0 = props.rho(P_REF)             # kg/m³
A_WAVE = math.sqrt(props.E(P_REF) * 1e6 / RHO0)
B_IMP = RHO0 * A_WAVE / s0.A_PIPE   # Pa/(m³/s)
VISCOSITY = 3e-3                    # Pa·s，假设值


def friction_factor(reynolds: float) -> float:
    """准定常 Darcy 摩阻系数。"""
    if reynolds <= 0.0:
        return 0.0
    if reynolds < 2300.0:
        return 64.0 / reynolds
    return 0.3164 / reynolds ** 0.25


def _friction_resistance(dx: float, f: float) -> float:
    return RHO0 * f * dx / (2.0 * s0.D_PIPE * s0.A_PIPE ** 2)


def _orifice_flow(p_inlet: float) -> float:
    drop = s0.P_SUPPLY - p_inlet
    if drop <= 0.0:
        return 0.0
    return s0.C_D * s0.A_ORIFICE * math.sqrt(2.0 * drop / RHO0)


def simulate(
    nodes: int = 100,
    tau_valve: float = 0.089367e-3,
    cycles: int = 1,
    t_valve_start: float = 0.0,
    t_inj_start: float = 0.0,
    use_friction: bool = True,
    t_end: float | None = None,
) -> dict:
    """推进若干个周期，返回轨迹与统计量。

    `t_end` 可以提前截断（用于网格收敛性检查，不必跑满整周期）。
    """
    dx = s0.L_PIPE / nodes
    dt = dx / A_WAVE
    steps_per_cycle = int(round(s0.T_CYCLE / dt))
    horizon = t_end if t_end is not None else s0.T_CYCLE * cycles

    # 摩阻系数按脉冲期间的典型雷诺数取一次，全程不变
    if use_friction:
        q_typ = _orifice_flow(s0.P_INITIAL)
        velocity = q_typ / s0.A_PIPE
        reynolds = RHO0 * velocity * s0.D_PIPE / VISCOSITY
        resistance = _friction_resistance(dx, friction_factor(reynolds))
    else:
        resistance = 0.0

    # 初始：全管 100 MPa、静止
    p = [s0.P_INITIAL] * (nodes + 1)
    q = [0.0] * (nodes + 1)

    total_steps = int(round(horizon / dt))
    record_inlet: list[float] = []
    record_outlet: list[float] = []
    record_mean: list[float] = []
    times: list[float] = []

    b = B_IMP
    for step in range(total_steps):
        t = step * dt
        cycle_time = t % s0.T_CYCLE

        p_new = [0.0] * (nodes + 1)
        q_new = [0.0] * (nodes + 1)

        # ---- 内部节点 ----
        for i in range(1, nodes):
            ql = q[i - 1]
            cp = p[i - 1] + b * ql - resistance * ql * abs(ql)
            qr = q[i + 1]
            cm = p[i + 1] - b * qr + resistance * qr * abs(qr)
            p_new[i] = 0.5 * (cp + cm)
            q_new[i] = 0.5 * (cp - cm) / b

        # ---- 入口 x=0：单向阀 + 孔口 ----
        qr = q[1]
        cm0 = p[1] - b * qr + resistance * qr * abs(qr)
        valve_open = (
            t_valve_start <= cycle_time < t_valve_start + tau_valve
        )
        if valve_open:
            p0 = cm0
            for _ in range(60):
                flow = _orifice_flow(p0)
                p_next = cm0 + b * flow
                if abs(p_next - p0) < 1e-6:
                    p0 = p_next
                    break
                p0 = p_next
            p_new[0] = p0
            q_new[0] = _orifice_flow(p0)
        else:
            p_new[0] = cm0
            q_new[0] = 0.0

        # ---- 出口 x=L：给定喷油流量 ----
        ql = q[nodes - 1]
        cp_n = p[nodes - 1] + b * ql - resistance * ql * abs(ql)
        injected = s0.injection_flow(cycle_time - t_inj_start)
        p_new[nodes] = cp_n - b * injected
        q_new[nodes] = injected

        p, q = p_new, q_new

        record_inlet.append(p[0])
        record_outlet.append(p[nodes])
        record_mean.append(sum(p) / (nodes + 1))
        times.append(t)

    return {
        "dt": dt,
        "steps_per_cycle": steps_per_cycle,
        "times": times,
        "p_inlet": record_inlet,
        "p_outlet": record_outlet,
        "p_mean": record_mean,
        "p_final": p,
        "q_final": q,
    }


if __name__ == "__main__":
    print(f"波速 a = {A_WAVE:.1f} m/s")
    print(f"特征阻抗 B = {B_IMP:.4e} Pa/(m³/s)")
    print(f"单程穿越 L/a = {s0.L_PIPE / A_WAVE * 1e3:.4f} ms")
    for n in (25, 50, 100):
        result = simulate(nodes=n, cycles=1)
        print(
            f"N={n:3d}  dt={result['dt'] * 1e6:.2f} µs  "
            f"步/周期={result['steps_per_cycle']:6d}"
        )
