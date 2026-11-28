#!/usr/bin/env python3
"""0D 集中参数求解器：高压油管压力演化。

方程（推导见 model.md §3.1）：

    dp/dt = E(p) / ( ρ(p) · V ) · ( ρ_in · Q_in − ρ(p) · Q_out )

内部一律 SI：Pa、m³/s、kg/m³、s。单位换算只发生在读入数据与输出时。

关于"跳过静止段"：一个周期里只有开阀与喷油两段时间有流量，其余时间
Q_in = Q_out = 0，因而 dp/dt = 0 且累计质量不变，那些区间可以整段跳过。
这不是近似而是方程的推论——但将来若加入泄漏、管壁顺应性等项，必须去掉
这个跳段逻辑，否则会静默丢项。

实现说明：RK4 的四个级全部用标量运算，不在每步构造临时状态列表。这个
循环每次求解要跑数十万步，减少堆分配既是为了速度，也降低了长跑时的
内存压力。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import properties as props

# --------------------------------------------------------------------------
# 几何与工况（题面给定）
# --------------------------------------------------------------------------
L_PIPE = 0.500          # m
D_PIPE = 0.010          # m
A_PIPE = math.pi / 4.0 * D_PIPE ** 2
V_PIPE = A_PIPE * L_PIPE

D_ORIFICE = 1.4e-3      # m，入口 A 小孔
A_ORIFICE = math.pi / 4.0 * D_ORIFICE ** 2
C_D = 0.85              # 流量系数

P_SUPPLY = 160e6        # Pa，入口 A 恒定供油压力
P_INITIAL = 100e6       # Pa，油管初始压力

T_CYCLE = 0.100         # s，喷油 10 次/s

# 图 2 数字化后的喷油规律：峰值 20 mm³/ms 的梯形
Q_PEAK_MM3MS = 20.0
T_RISE = 0.2e-3         # s
T_HOLD_END = 2.2e-3     # s
T_INJ_END = 2.4e-3      # s

RHO_SUPPLY = props.rho(P_SUPPLY / 1e6)

_MM3MS_TO_SI = 1e-6     # mm³/ms → m³/s


# --------------------------------------------------------------------------
# 流量
# --------------------------------------------------------------------------
def supply_flow(p_pa: float) -> float:
    """单向阀开启时经入口 A 小孔的流量 [m³/s]。"""
    if p_pa >= P_SUPPLY:
        return 0.0
    return C_D * A_ORIFICE * math.sqrt(2.0 * (P_SUPPLY - p_pa) / RHO_SUPPLY)


def injection_flow(t_rel: float) -> float:
    """周期内 t_rel 时刻的喷油流量 [m³/s]，梯形规律。"""
    if t_rel <= 0.0 or t_rel >= T_INJ_END:
        return 0.0
    if t_rel < T_RISE:
        rate = Q_PEAK_MM3MS * t_rel / T_RISE
    elif t_rel < T_HOLD_END:
        rate = Q_PEAK_MM3MS
    else:
        rate = Q_PEAK_MM3MS * (T_INJ_END - t_rel) / (T_INJ_END - T_HOLD_END)
    return rate * _MM3MS_TO_SI


def injection_volume() -> float:
    """单次喷油总量 [m³]。"""
    area = 0.5 * (T_INJ_END + (T_HOLD_END - T_RISE)) * Q_PEAK_MM3MS
    return area * _MM3MS_TO_SI


# --------------------------------------------------------------------------
# 时间安排
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Schedule:
    """一个周期内的事件时刻。

    `tau_valve` 为单向阀开启时长，`t_valve` 与 `t_inj` 为各自在周期内的起始
    时刻。三者默认都在 t=0 动作；题面没有规定相位关系，这一假设只影响周期
    内压力的形状，见 model.md §7。
    """

    tau_valve: float
    t_valve: float = 0.0
    t_inj: float = 0.0


def _active_intervals(schedule: Schedule) -> list[tuple[float, float]]:
    """有流量的时间段，合并重叠。"""
    intervals: list[tuple[float, float]] = []
    if schedule.tau_valve > 0.0:
        intervals.append((schedule.t_valve, schedule.t_valve + schedule.tau_valve))
    intervals.append((schedule.t_inj, schedule.t_inj + T_INJ_END))
    intervals.sort()
    merged: list[tuple[float, float]] = []
    for start, end in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _is_active(t: float, intervals: list[tuple[float, float]]) -> bool:
    for start, end in intervals:
        if start < t < end:
            return True
    return False


def _breakpoints(schedule: Schedule, intervals: list[tuple[float, float]]) -> list[float]:
    """把周期切成若干段，段内流量的解析形式不变。

    注意：单向阀的关闭时刻必须单独成为断点，即使它与喷油段重叠、被合并进
    同一个区间。否则 RK4 的中间级会跨过"开阀 → 关阀"这个不连续点，等效于
    把开阀时长量化到步长网格上。
    """
    points = {0.0, T_CYCLE}
    events = {schedule.t_valve, schedule.t_inj, schedule.t_inj + T_INJ_END}
    if schedule.tau_valve > 0.0:
        events.add(schedule.t_valve + schedule.tau_valve)
    events.add(schedule.t_inj + T_RISE)
    events.add(schedule.t_inj + T_HOLD_END)
    for event in events:
        if 0.0 <= event <= T_CYCLE:
            points.add(event)
    for start, end in intervals:
        points.add(start)
        points.add(end)
    return sorted(points)


def _valve_open(t: float, schedule: Schedule) -> bool:
    if schedule.tau_valve <= 0.0:
        return False
    return schedule.t_valve <= t < schedule.t_valve + schedule.tau_valve


# --------------------------------------------------------------------------
# 积分
# --------------------------------------------------------------------------
def _derivs(t: float, p: float, schedule: Schedule, valve_open: bool):
    """返回 (dp/dt, 进油质量率, 出油质量率)。

    `valve_open` 由所在区间决定并显式传入，不能在函数里按 t 重新判断：
    RK4 的第 4 级取值在步末，若恰好落在"阀已关闭"的一侧，该步会系统性
    少算 1/6 的流量（实测相对误差 1.49e-3，与 (1/6)(0.8h/τ) 吻合）。
    """
    p_mpa = p * 1e-6
    e_pa = props.E(p_mpa) * 1e6
    rho_pipe = props.rho(p_mpa)

    q_in = supply_flow(p) if valve_open else 0.0
    q_out = injection_flow(t - schedule.t_inj)

    mass_in_rate = RHO_SUPPLY * q_in
    mass_out_rate = rho_pipe * q_out
    dp_dt = e_pa / (rho_pipe * V_PIPE) * (mass_in_rate - mass_out_rate)
    return dp_dt, mass_in_rate, mass_out_rate


def _rk4_step(t, p, mass_in, mass_out, p_int, h, schedule, valve_open):
    """一步定步长 RK4，全部标量运算。"""
    d1, mi1, mo1 = _derivs(t, p, schedule, valve_open)
    p2 = p + 0.5 * h * d1
    d2, mi2, mo2 = _derivs(t + 0.5 * h, p2, schedule, valve_open)
    p3 = p + 0.5 * h * d2
    d3, mi3, mo3 = _derivs(t + 0.5 * h, p3, schedule, valve_open)
    p4 = p + h * d3
    d4, mi4, mo4 = _derivs(t + h, p4, schedule, valve_open)

    p_new = p + h / 6.0 * (d1 + 2.0 * d2 + 2.0 * d3 + d4)
    mass_in_new = mass_in + h / 6.0 * (mi1 + 2.0 * mi2 + 2.0 * mi3 + mi4)
    mass_out_new = mass_out + h / 6.0 * (mo1 + 2.0 * mo2 + 2.0 * mo3 + mo4)
    # ∫p dt 的被积函数就是 p，用同一组级权重
    p_int_new = p_int + h / 6.0 * (p + 2.0 * p2 + 2.0 * p3 + p4)
    return p_new, mass_in_new, mass_out_new, p_int_new


@dataclass
class CycleResult:
    p: float
    mass_in: float
    mass_out: float
    p_integral: float
    trace: list[tuple[float, float]] = field(default_factory=list)

    @property
    def mean_pressure(self) -> float:
        return self.p_integral / T_CYCLE


def integrate_cycle(
    p_start: float, schedule: Schedule, h: float = 2e-6, trace: bool = False
) -> CycleResult:
    """推进一个周期。"""
    intervals = _active_intervals(schedule)
    p = p_start
    mass_in = 0.0
    mass_out = 0.0
    p_int = 0.0
    active_time = 0.0
    points: list[tuple[float, float]] = []
    if trace:
        points.append((0.0, p_start / 1e6))

    breakpoints = _breakpoints(schedule, intervals)
    for t0, t1 in zip(breakpoints, breakpoints[1:]):
        if t1 <= t0:
            continue
        if not _is_active(0.5 * (t0 + t1), intervals):
            continue  # 静止段：dp/dt = 0，整段跳过
        # 段内阀的开关状态不变（开关时刻都是断点），由段中点确定后固定使用
        valve_open = _valve_open(0.5 * (t0 + t1), schedule)
        active_time += t1 - t0
        if trace:
            points.append((t0, p / 1e6))
        t = t0
        while t < t1 - 1e-18:
            step = min(h, t1 - t)
            if step <= 0.0:
                break
            p, mass_in, mass_out, p_int = _rk4_step(
                t, p, mass_in, mass_out, p_int, step, schedule, valve_open
            )
            t += step
            if trace:
                points.append((t, p / 1e6))

    p_int += p * (T_CYCLE - active_time)   # 静止段的 ∫p dt
    if trace:
        points.append((T_CYCLE, p / 1e6))
    return CycleResult(p=p, mass_in=mass_in, mass_out=mass_out,
                       p_integral=p_int, trace=points)


def simulate(cycles: int, p_start: float = P_INITIAL,
             schedule: Schedule | None = None, h: float = 2e-6) -> float:
    """连续推进若干个周期，返回末态压力。"""
    schedule = schedule or Schedule(tau_valve=0.0)
    p = p_start
    for _ in range(cycles):
        p = integrate_cycle(p, schedule, h=h).p
    return p


def check_units() -> None:
    """把 model.md §3.2 的单位结论固化成断言。"""
    q_mm3ms = supply_flow(100e6) / _MM3MS_TO_SI
    expected = C_D * A_ORIFICE * math.sqrt(2.0 * 60e6 / RHO_SUPPLY) / _MM3MS_TO_SI
    assert abs(q_mm3ms - expected) < 1e-9, "孔口流量与解析式不一致"
    # 若按题目单位直接代入会得到约 15.5 mm³/ms，是错误值
    assert 480.0 < q_mm3ms < 495.0, f"孔口流量越界: {q_mm3ms:.2f} mm³/ms"
    assert abs(injection_volume() - 44e-9) < 1e-15, "单次喷油量应为 44 mm³"


if __name__ == "__main__":
    check_units()
    print(f"油管容积 V = {V_PIPE * 1e9:.1f} mm³")
    print(f"入口小孔面积 A = {A_ORIFICE * 1e6:.4f} mm²")
    print(f"供油密度 ρ(160 MPa) = {RHO_SUPPLY:.2f} kg/m³")
    print(f"开阀时流量 = {supply_flow(100e6) / _MM3MS_TO_SI:.2f} mm³/ms")
    print(f"单次喷油量 = {injection_volume() / 1e-9:.1f} mm³")
    print("自检通过")
