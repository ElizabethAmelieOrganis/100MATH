#!/usr/bin/env python3
"""物性表: 弹性模量 E(p) 与密度 ρ(p)。

数据来自附件 3（压力 0–200 MPa，步长 0.5 MPa，401 点）。密度不直接给出，
按注 1 的关系

    dρ/ρ = dp/E(p)

从 100 MPa 处的 0.850 mg/mm³ 向两侧积分得到。

单位约定：本模块对外用 MPa 与 kg/m³，与题面给法一致；换成 SI 的责任在
solver0d.py，不在这里散落。
"""

from __future__ import annotations

import math
from pathlib import Path

from xlsx_io import read_sheet

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
E_FILE = RAW_DIR / "附件3-弹性模量与压力.xlsx"

P_REF_MPA = 100.0   # 注 1：该压力下密度已知
RHO_REF = 850.0     # kg/m³，即 0.850 mg/mm³


def _load_table() -> tuple[list[float], list[float]]:
    # 用自带的 xlsx_io 而不是 openpyxl：本机实测 openpyxl 会让后续长循环
    # 出现内存破坏，详见 xlsx_io.py 顶部说明。
    rows = read_sheet(E_FILE)
    pressure: list[float] = []
    modulus: list[float] = []
    for row in rows[1:]:
        if len(row) < 2 or row[0] is None or row[1] is None:
            continue
        pressure.append(float(row[0]))
        modulus.append(float(row[1]))
    if len(pressure) < 2:
        raise ValueError("附件 3 数据不足")
    return pressure, modulus


P_GRID, E_GRID = _load_table()
P_STEP = P_GRID[1] - P_GRID[0]
P_MIN, P_MAX = P_GRID[0], P_GRID[-1]
_I_REF = int(round((P_REF_MPA - P_MIN) / P_STEP))


def _lerp(value: float, grid_start: float, grid_step: float, table: list[float]) -> float:
    """等间距网格上的线性插值，O(1)。超出范围时取端点值。"""
    if value <= grid_start:
        return table[0]
    last = grid_start + grid_step * (len(table) - 1)
    if value >= last:
        return table[-1]
    position = (value - grid_start) / grid_step
    index = int(position)
    if index >= len(table) - 1:
        return table[-1]
    return table[index] + (position - index) * (table[index + 1] - table[index])


def E(p_mpa: float) -> float:
    """该压力下的体积弹性模量 [MPa]。"""
    return _lerp(p_mpa, P_MIN, P_STEP, E_GRID)


def _build_rho() -> list[float]:
    """按 dρ/ρ = dp/E 在附件 3 的压力网格上累乘。"""
    count = len(P_GRID)
    table = [0.0] * count
    table[_I_REF] = RHO_REF
    for i in range(_I_REF, count - 1):
        e_mid = 0.5 * (E_GRID[i] + E_GRID[i + 1])
        table[i + 1] = table[i] * math.exp(P_STEP / e_mid)
    for i in range(_I_REF, 0, -1):
        e_mid = 0.5 * (E_GRID[i] + E_GRID[i - 1])
        table[i - 1] = table[i] * math.exp(-P_STEP / e_mid)
    return table


RHO_GRID = _build_rho()


def rho(p_mpa: float) -> float:
    """该压力下的燃油密度 [kg/m³]。"""
    return _lerp(p_mpa, P_MIN, P_STEP, RHO_GRID)


if __name__ == "__main__":
    print(f"{'p(MPa)':>8}{'E(MPa)':>10}{'rho(kg/m3)':>12}")
    for pressure in (0.0, 50.0, 100.0, 150.0, 160.0, 200.0):
        print(f"{pressure:8.1f}{E(pressure):10.1f}{rho(pressure):12.2f}")
    assert abs(rho(100.0) - RHO_REF) < 1e-9, "参考点密度未对齐"
    assert E(100.0) == 2171.4, f"E(100 MPa) 读错: {E(100.0)}"
    print("\n自检通过")
