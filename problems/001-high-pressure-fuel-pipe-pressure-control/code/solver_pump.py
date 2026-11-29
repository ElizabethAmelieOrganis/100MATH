#!/usr/bin/env python3
"""问题 2：凸轮柱塞泵 + 高压油管的 0D 模型。

与问题 1 的差别只在供油侧：入口不再是"恒压 160 MPa 的油箱 + 可控单向阀"，
而是"凸轮驱动的柱塞腔 + 自动启闭的单向阀"。喷油侧、油管、物性完全沿用。

## 柱塞运动

附件 1 给的是凸轮极径 r(θ) 与极角的关系。取径向从动件假设：

    z(θ) = r(θ) − r_min        柱塞升程
    V_c(θ) = V_res + A_pl·(stroke − z)   柱塞腔容积

极小值在 θ=π（下止点），极大值在 θ=0（上止点），行程 4.826 mm。
θ ∈ (π, 2π) 时 r 递增、柱塞上行压油；θ ∈ (0, π) 时 r 递减、柱塞下行吸油。

## 单向阀为什么可以"代数连接"

压油时柱塞排量 Q_pl = A_pl·dz/dt。若单向阀有压降 Δp，则
Q = C·A_x·√(2Δp/ρ)。把典型排量代进去：

    Q_pl ≈ 19.635 mm² × 76 mm/s ≈ 1.5 mm³/ms  ⇒  Δp ≈ 0.5 kPa

相对于 100 MPa 的油管压力，这个压降可以忽略。所以开阀期间直接取
p_c = p_pipe、Q = Q_pl，不必解刚性耦合方程，也就不需要极小步长。

## 阶段划分

    柱塞上行 (dz/dt > 0)
        p_c < p_pipe : 压缩，阀关闭，Q = 0
        p_c ≥ p_pipe : 供油，阀开启，Q = A_pl·dz/dt，p_c 钳在 p_pipe
    柱塞下行 (dz/dt ≤ 0)
        吸油，p_c = 0.5 MPa，Q = 0

油管侧仍是 0D：
    dp/dt = (E(p)/V)·(Q − Q_inj(t))
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import properties as props
import solver0d as s0
from xlsx_io import read_sheet

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
CAM_FILE = RAW_DIR / "附件1-凸轮边缘曲线.xlsx"

A_PLUNGER = math.pi / 4.0 * 0.005 ** 2        # m²，柱塞直径 5 mm
V_RESIDUAL = 20e-9                            # m³，上止点残余容积
P_INTAKE = 0.5e6                              # Pa，低压燃油压力
P_PIPE_INITIAL = 100e6                        # Pa

# D 处单向减压阀的出口（圆形，直径 1.4 mm）
A_VALVE = math.pi / 4.0 * 0.0014 ** 2


# --------------------------------------------------------------------------
# 凸轮轮廓
# --------------------------------------------------------------------------
def _load_cam() -> tuple[list[float], list[float]]:
    rows = read_sheet(CAM_FILE)
    theta: list[float] = []
    radius: list[float] = []
    for row in rows[1:]:
        if len(row) < 2 or row[0] is None or row[1] is None:
            continue
        theta.append(float(row[0]))
        radius.append(float(row[1]))
    # 周期延拓：表到 6.27 为止，补一点到 2π，半径取首点（首尾几乎相等）
    theta.append(2.0 * math.pi)
    radius.append(radius[0])
    return theta, radius


THETA_GRID, RADIUS_GRID = _load_cam()
TWO_PI = 2.0 * math.pi
R_MIN = min(RADIUS_GRID)
R_MAX = max(RADIUS_GRID)
STROKE = R_MAX - R_MIN
_N = len(THETA_GRID)
_DTHETA = THETA_GRID[1] - THETA_GRID[0]

# 中心差商得到 dr/dθ
_DR = [0.0] * _N
for _i in range(_N):
    _prev = RADIUS_GRID[_i - 1] if _i > 0 else RADIUS_GRID[-2]
    _next = RADIUS_GRID[_i + 1] if _i < _N - 1 else RADIUS_GRID[1]
    _DR[_i] = (_next - _prev) / (2.0 * _DTHETA)


def _interp(theta: float, table: list[float]) -> float:
    theta = theta % TWO_PI
    position = theta / _DTHETA
    index = int(position)
    if index >= _N - 1:
        return table[-1]
    frac = position - index
    return table[index] + frac * (table[index + 1] - table[index])


def cam_radius(theta: float) -> float:
    return _interp(theta, RADIUS_GRID)


def cam_slope(theta: float) -> float:
    """dr/dθ [mm/rad]。"""
    return _interp(theta, _DR)


def chamber_volume(lift_mm: float) -> float:
    """柱塞腔容积 [m³]。lift_mm 为升程 [mm]。"""
    return V_RESIDUAL + A_PLUNGER * (STROKE - lift_mm) * 1e-3


# --------------------------------------------------------------------------
# 求解
# --------------------------------------------------------------------------
@dataclass
class PumpResult:
    omega: float
    times: list[float] = field(default_factory=list)
    p_pipe: list[float] = field(default_factory=list)
    p_chamber: list[float] = field(default_factory=list)
    delivered: list[float] = field(default_factory=list)   # m³/s
    total_delivered: float = 0.0
    total_injected: float = 0.0
    revolutions: float = 0.0
    # 边跑边统计（stats_from 之后），避免为了求平均而保存整条轨迹
    mean_pressure: float = 0.0
    min_pressure: float = 0.0
    max_pressure: float = 0.0
    samples: int = 0
    p_final: float = 0.0
    strokes: int = 0


def simulate(
    omega: float,
    t_end: float,
    dt: float = 2e-6,
    p_start: float = P_PIPE_INITIAL,
    trace: bool = True,
    start_angle: float = math.pi,
    stats_from: float = 0.0,
    record_stride: int = 1,
    injectors: int = 1,
    injector_phase: float = 0.0,
    valve_fraction: float = 0.0,
) -> PumpResult:
    """推进 t_end 秒。θ 从 start_angle（默认下止点）开始。

    `injectors=2` 时第二个喷嘴的喷油曲线相对第一个延迟 `injector_phase` 秒；
    `valve_fraction` 是 D 处减压阀的开度（0~1，按全开面积折算）。
    """
    result = PumpResult(omega=omega)
    p_pipe = p_start
    p_chamber = P_INTAKE
    delivering = False
    steps = int(round(t_end / dt))
    mass_out = 0.0        # 累计喷油质量 [kg]
    mass_in = 0.0         # 累计供油质量 [kg]
    total_p = 0.0
    min_p = float("inf")
    max_p = float("-inf")
    samples = 0

    # 容积差驱动：供油量直接由柱塞腔容积的变化给出，而不是对导数做积分。
    # 这样每转的供油量严格等于 A_pl·行程，不会因导数表与插值不一致而漂移。
    lift = cam_radius(start_angle) - R_MIN
    volume_prev = chamber_volume(lift)

    for step in range(steps):
        t = step * dt
        theta = start_angle + omega * t
        lift = cam_radius(theta) - R_MIN                       # mm
        volume = chamber_volume(lift)
        dv = volume_prev - volume                              # m³，>0 表示在压缩
        e_pa = props.E(p_pipe / 1e6) * 1e6
        rho_pipe = props.rho(p_pipe / 1e6)

        # ---- 供油侧 ----
        if dv > 0.0:
            if not delivering:
                p_chamber += e_pa / volume * dv      # 压缩，阀关闭
                if p_chamber >= p_pipe:
                    p_chamber = p_pipe               # 开阀，钳在管压
                    delivering = True
                    result.strokes += 1
                    supply = dv / dt
                else:
                    supply = 0.0
            else:
                p_chamber = p_pipe
                supply = dv / dt
        else:
            delivering = False
            p_chamber = P_INTAKE
            supply = 0.0

        # ---- 油管侧 ----
        cycle_t = t % s0.T_CYCLE
        injected = s0.injection_flow(cycle_t)
        if injectors >= 2:
            injected += s0.injection_flow((cycle_t - injector_phase) % s0.T_CYCLE)
        if valve_fraction > 0.0 and p_pipe > P_INTAKE:
            relief = (valve_fraction * s0.C_D * A_VALVE
                      * math.sqrt(2.0 * (p_pipe - P_INTAKE) / rho_pipe))
        else:
            relief = 0.0
        mass_in += rho_pipe * supply * dt
        mass_out += rho_pipe * (injected + relief) * dt
        p_pipe += e_pa / s0.V_PIPE * (supply - injected - relief) * dt

        if t >= stats_from:
            total_p += p_pipe
            samples += 1
            if p_pipe < min_p:
                min_p = p_pipe
            if p_pipe > max_p:
                max_p = p_pipe

        if trace and step % record_stride == 0:
            result.times.append(t)
            result.p_pipe.append(p_pipe)
            result.p_chamber.append(p_chamber)
            result.delivered.append(supply)

        volume_prev = volume

    result.total_delivered = mass_in
    result.total_injected = mass_out
    result.revolutions = omega * t_end / TWO_PI
    result.samples = samples
    result.p_final = p_pipe
    if samples:
        result.mean_pressure = total_p / samples
        result.min_pressure = min_p
        result.max_pressure = max_p
    return result


if __name__ == "__main__":
    print(f"凸轮: r ∈ [{R_MIN:.3f}, {R_MAX:.3f}] mm, 行程 {STROKE:.3f} mm")
    print(f"柱塞面积 {A_PLUNGER * 1e6:.3f} mm², 单转排量 "
          f"{A_PLUNGER * STROKE * 1e-3 * 1e9:.2f} mm³")
    print(f"柱塞腔容积 {V_RESIDUAL * 1e9:.0f} ~ "
          f"{(V_RESIDUAL + A_PLUNGER * STROKE * 1e-3) * 1e9:.1f} mm³")
    print()
    for omega in (25.0, 31.4, 40.0):
        r = simulate(omega, 0.4, dt=5e-6, trace=False)
        print(f"ω={omega:5.1f} rad/s ({omega / TWO_PI * 60:.0f} rpm): "
              f"{r.revolutions:.2f} 转, 供油 {r.total_delivered * 1e6:.2f} mg, "
              f"喷油 {r.total_injected * 1e6:.2f} mg")
