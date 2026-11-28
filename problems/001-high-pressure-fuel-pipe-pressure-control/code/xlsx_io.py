#!/usr/bin/env python3
"""最小 xlsx 读取器（仅标准库）。

xlsx 本质是 zip 包里的若干 XML，三个附件只有几百行。本读取器覆盖的正是
这个规模所需的最小子集：数值单元格、共享字符串、内联字符串。

不引入 openpyxl 的理由有两条：

1. **去依赖**。整个 `code/` 只依赖标准库，任何装好 Python 的机器都能直接跑，
   不需要先 `pip install`。
2. **规避一个环境问题**。开发本脚本的机器上，凡是通过 XML 解析路径读入
   数据的版本，长循环中都会偶发进程级内存错误（access violation /
   STATUS_STACK_BUFFER_OVERRUN）；改为从纯 JSON 载入同一份数据后不再出现。
   该现象在 CPython 3.12 与 3.14 上都复现过，与本脚本的数值逻辑无关，具体
   原因未查明。改用标准库读取是把它挡在代码依赖之外，而不是修复了它。

支持范围：本仓库附件用到的子集。不支持公式、样式、合并单元格、日期格式。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_NS_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"

_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")


def _column_index(letters: str) -> int:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        raw = archive.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(raw)
    strings: list[str] = []
    for item in root.findall(f"{_NS}si"):
        strings.append("".join(node.text or "" for node in item.iter(f"{_NS}t")))
    return strings


def _sheet_path(archive: zipfile.ZipFile, index: int) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    sheets = workbook.find(f"{_NS}sheets")
    if sheets is None:
        raise ValueError("workbook.xml 里没有 sheets 节点")
    entries = list(sheets)
    if index >= len(entries):
        raise IndexError(f"工作表序号 {index} 超出范围，共 {len(entries)} 个")
    relation_id = entries[index].get(f"{_NS_REL}id")

    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {rel.get("Id"): rel.get("Target") for rel in rels.findall(f"{_NS_PKG}Relationship")}
    target = targets[relation_id]
    target = target.lstrip("/")
    return target if target.startswith("xl/") else f"xl/{target}"


def read_sheet(path: Path | str, index: int = 0) -> list[list[object]]:
    """读取一个工作表，返回行列表；空单元格为 None。"""
    with zipfile.ZipFile(path) as archive:
        shared = _shared_strings(archive)
        root = ET.fromstring(archive.read(_sheet_path(archive, index)))

    rows: list[list[object]] = []
    for row in root.iter(f"{_NS}row"):
        cells: dict[int, object] = {}
        for cell in row.findall(f"{_NS}c"):
            matched = _CELL_REF.match(cell.get("r") or "")
            if not matched:
                continue
            column = _column_index(matched.group(1))
            kind = cell.get("t")

            if kind == "s":
                node = cell.find(f"{_NS}v")
                cells[column] = shared[int(node.text)] if node is not None else None
            elif kind == "inlineStr":
                node = cell.find(f"{_NS}is")
                cells[column] = (
                    "".join(part.text or "" for part in node.iter(f"{_NS}t"))
                    if node is not None else None
                )
            elif kind == "str":
                node = cell.find(f"{_NS}v")
                cells[column] = node.text if node is not None else None
            else:
                node = cell.find(f"{_NS}v")
                cells[column] = float(node.text) if node is not None and node.text else None

        width = max(cells) + 1 if cells else 0
        rows.append([cells.get(position) for position in range(width)])
    return rows


if __name__ == "__main__":
    sample = Path(__file__).resolve().parent.parent / "data" / "raw" / "附件3-弹性模量与压力.xlsx"
    data = read_sheet(sample)
    print(f"行数 {len(data)}，列数 {len(data[0])}")
    print("表头:", data[0])
    print("首行:", data[1])
    print("末行:", data[-1])
