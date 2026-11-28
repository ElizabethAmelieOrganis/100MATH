#!/usr/bin/env python3
"""100MATH - 题目元数据 (meta.yml) 校验器。

每道题放在 problems/<三位编号>-<slug>/ 下, 其中的 meta.yml 是这道题的唯一
事实来源: README 总表、GitHub Pages 站点、进度统计都从它生成。因此
meta.yml 一旦写错(编号对不上、状态撒谎、枚举拼错), 整个项目的门面就会跟
实际内容脱节。这个脚本负责在提交前把这些错误拦下来。

用法:
    python tools/validate_meta.py                             # 校验 problems/
    python tools/validate_meta.py --path problems/007-xxx     # 只校验一道题
    python tools/validate_meta.py -v                          # 连通过的也列出来
    python tools/validate_meta.py --strict                    # 警告也算失败 (给 CI 用)
    python tools/validate_meta.py --json > report.json        # 机器可读
    python tools/validate_meta.py --emit-schema tools/meta.schema.json
                                                              # 生成 JSON Schema,
                                                              # 让编辑器在你写 YAML 时
                                                              # 实时提示 + 自动补全

退出码:
    0  通过 (可能有警告)
    1  有错误
    2  用法问题 / 找不到目录 / 缺少 PyYAML

校验分三层:
    1. 单文件   -- 字段是否齐全、类型对不对、枚举值是否合法、有没有拼错的键
    2. 跨文件   -- 编号唯一且与目录名一致、slug 与目录名一致、前置题存在且无环
    3. 一致性   -- status 声称的进度, 磁盘上是否真有对应的产物 (论文/代码/结果)

加一道新题的时候, 改这里的 FIELDS / 各个枚举常量就行, 不用改校验逻辑。
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
from dataclasses import dataclass, field as dc_field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover - 环境问题, 不是逻辑问题
    sys.stderr.write(
        "缺少依赖 PyYAML。安装方式:\n"
        "    python -m pip install -r requirements-dev.txt\n"
        "或\n"
        "    python -m pip install PyYAML\n"
    )
    raise SystemExit(2)


# ============================================================================
# 1. 规范 (schema) -- 要加题、要加标签, 基本只动这一段
# ============================================================================

# 学科归属。第一层分类, 决定站点上的分区。
DOMAINS: tuple[tuple[str, str], ...] = (
    ("heat-transfer", "传热学"),
    ("fluid-mechanics", "流体力学"),
    ("thermodynamics", "工程热力学"),
    ("energy-systems", "能源系统"),
    ("power-engineering", "动力工程 / 叶轮机械"),
    ("combustion", "燃烧"),
    ("numerical-methods", "数值方法与计算科学"),
)

# 数学 / 数值方法。这是"数学建模"这个计划的真正索引维度。
METHODS: tuple[tuple[str, str], ...] = (
    ("analytical", "解析解 / 积分变换"),
    ("lumped-parameter", "集总参数模型"),
    ("ode", "常微分方程"),
    ("pde", "偏微分方程"),
    ("similarity", "相似理论与量纲分析"),
    ("perturbation", "摄动法"),
    ("finite-difference", "有限差分"),
    ("finite-volume", "有限体积"),
    ("finite-element", "有限元"),
    ("spectral", "谱方法"),
    ("boundary-element", "边界元"),
    ("stability-analysis", "稳定性分析"),
    ("optimization", "数学规划 / 优化"),
    ("optimal-control", "最优控制"),
    ("inverse-problem", "反问题 / 参数辨识"),
    ("uncertainty-quantification", "不确定性量化"),
    ("sensitivity-analysis", "灵敏度分析"),
    ("monte-carlo", "蒙特卡洛"),
    ("machine-learning", "机器学习代理模型"),
    ("pinn", "物理信息神经网络"),
    ("reduced-order-model", "降阶模型 / POD"),
    ("network-analysis", "网络与图论模型"),
)

# 实现工具。用来回答"这道题要跑什么"。
SOFTWARE: tuple[tuple[str, str], ...] = (
    ("python", "Python"),
    ("julia", "Julia"),
    ("matlab", "MATLAB"),
    ("mathematica", "Mathematica"),
    ("c-cpp", "C / C++"),
    ("fortran", "Fortran"),
    ("openfoam", "OpenFOAM"),
    ("su2", "SU2"),
    ("fenics", "FEniCS"),
    ("ansys-fluent", "Ansys Fluent"),
    ("comsol", "COMSOL"),
    ("cantera", "Cantera"),
    ("coolprop", "CoolProp"),
    ("openmodelica", "OpenModelica"),
)

# 验证方式 -- "你怎么知道自己算对了"。
# 这是整个计划里最该被强制回答的问题, 也是开源论文最有价值的部分。
VALIDATION: tuple[tuple[str, str], ...] = (
    ("analytical", "与解析解对比"),
    ("numerical-benchmark", "与已发表基准算例对比"),
    ("experimental", "与实验数据对比"),
    ("grid-convergence", "网格无关性 / Richardson 外推"),
    ("code-verification", "制造解与量纲检查"),
    ("conservation", "守恒量检验"),
    ("limiting-case", "极限情形检验"),
    ("cross-method", "两种独立方法互验"),
    ("statistical", "统计检验"),
)

# 进度状态。语义见下面 STATUS_RULES。
STATUSES: tuple[tuple[str, str], ...] = (
    ("planned", "已列入清单, 尚未动手"),
    ("in-progress", "建模 / 求解中"),
    ("review", "已完成, 待复查"),
    ("published", "代码与论文已公开"),
    ("archived", "决定不做 (保留记录)"),
)


@dataclass(frozen=True)
class Field:
    """一个 meta.yml 字段的规格。"""

    key: str
    kind: str  # int | slug | text | date | enum | list-enum | list-int | list-text
    doc: str
    required: bool = False
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None


def _keys(pairs: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    return tuple(k for k, _ in pairs)


# 公开的枚举值, 供 tools/new_problem.py 等其它脚本 import, 避免复制一份定义。
DOMAIN_KEYS: tuple[str, ...] = tuple(k for k, _ in DOMAINS)
METHOD_KEYS: tuple[str, ...] = tuple(k for k, _ in METHODS)
SOFTWARE_KEYS: tuple[str, ...] = tuple(k for k, _ in SOFTWARE)
VALIDATION_KEYS: tuple[str, ...] = tuple(k for k, _ in VALIDATION)
STATUS_KEYS: tuple[str, ...] = tuple(k for k, _ in STATUSES)


FIELDS: tuple[Field, ...] = (
    Field("id", "int", "题目编号 1-100, 必须与目录名前缀一致",
          required=True, minimum=1, maximum=100),
    Field("slug", "slug", "小写短横线标识, 必须与目录名后缀一致", required=True),
    Field("title", "text", "题目标题", required=True),
    Field("domain", "enum", "学科归属", required=True, choices=DOMAIN_KEYS),
    Field("methods", "list-enum", "所用数学 / 数值方法, 至少 1 项",
          required=True, choices=METHOD_KEYS),
    Field("difficulty", "int", "难度 1-5", required=True, minimum=1, maximum=5),
    Field("status", "enum", "进度状态", required=True, choices=STATUS_KEYS),
    Field("created", "date", "建档日期 YYYY-MM-DD", required=True),
    Field("updated", "date", "最近更新日期 YYYY-MM-DD", required=True),
    Field("tags", "list-text", "自由关键词"),
    Field("prerequisites", "list-int", "前置题目编号"),
    Field("software", "list-enum", "所用软件 / 工具", choices=SOFTWARE_KEYS),
    Field("validation", "list-enum", "如何证明结果正确", choices=VALIDATION_KEYS),
    Field("summary", "text", "一段话摘要 (status=published 时必填)"),
    Field("references", "list-text", "文献 / 数据来源"),
    Field("note", "text", "备注, 例如存档原因"),
)

FIELD_BY_KEY: dict[str, Field] = {f.key: f for f in FIELDS}

# 允许出现但不参与校验的键 (编辑器 schema 声明用)。
IGNORED_KEYS: frozenset[str] = frozenset({"$schema"})

# 目录名规范: 三位编号 + 短横线 + 小写 slug。
DIR_RE = re.compile(r"^(?P<prefix>\d{3})-(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*)$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# 扫描产物时忽略的文件。
JUNK_FILES: frozenset[str] = frozenset({".gitkeep", ".gitignore", ".DS_Store", "Thumbs.db"})


@dataclass
class Issue:
    file: Path
    code: str
    field: str | None
    message: str
    severity: str  # "error" | "warning"

    def as_dict(self) -> dict[str, Any]:
        return {
            "file": str(self.file),
            "code": self.code,
            "field": self.field,
            "message": self.message,
            "severity": self.severity,
        }


@dataclass
class Problem:
    dirname: str
    path: Path
    dir_prefix: str | None = None
    dir_slug: str | None = None
    raw: dict[str, Any] = dc_field(default_factory=dict)
    values: dict[str, Any] = dc_field(default_factory=dict)


@dataclass
class Context:
    root: Path
    cwd: Path
    issues: list[Issue] = dc_field(default_factory=list)
    problems: list[Problem] = dc_field(default_factory=list)

    def error(self, file: Path, code: str, field: str | None, message: str) -> None:
        self.issues.append(Issue(file, code, field, message, "error"))

    def warn(self, file: Path, code: str, field: str | None, message: str) -> None:
        self.issues.append(Issue(file, code, field, message, "warning"))


# ============================================================================
# 2. 读 YAML
# ============================================================================

class _StrictLoader(yaml.SafeLoader):
    """SafeLoader + 重复键检测。

    PyYAML 默认遇到重复键会静默取最后一个, 而 meta.yml 里写两遍 status:
    是完全可能的打字事故, 静默覆盖会让"状态撒谎"这件事变得查不出来。
    """


def _construct_mapping(self: _StrictLoader, node: yaml.Node, deep: bool = False):
    seen: set[Any] = set()
    for key_node, _value_node in node.value:
        key = self.construct_object(key_node, deep=deep)
        try:
            duplicate = key in seen
        except TypeError:  # 不可哈希的键, 交给 PyYAML 自己报错
            continue
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "解析键值对时", node.start_mark, f"重复的键 {key!r}", key_node.start_mark
            )
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(self, node, deep=deep)


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)


# ============================================================================
# 3. 值规范化
# ============================================================================

_INT_RE = re.compile(r"^\d+$")


def _short(value: Any, limit: int = 60) -> str:
    text = repr(value).replace("\n", "\\n")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        # YAML 1.1 把 yes/no/on/off 解析成布尔值, 这是新手最常踩的坑。
        return "布尔值 (YAML 把 yes/no/on/off 当成了 true/false, 请加引号)"
    if isinstance(value, int):
        return "整数"
    if isinstance(value, float):
        return "小数"
    if isinstance(value, str):
        return "字符串"
    if isinstance(value, (date, datetime)):
        return "日期"
    if isinstance(value, list):
        return "列表"
    if isinstance(value, dict):
        return "字典"
    return type(value).__name__


def _as_int(value: Any) -> tuple[int | None, str | None]:
    """返回 (整数值, 提示信息)。提示信息非空表示做了一次容忍性转换。"""
    if isinstance(value, bool):
        return None, None
    if isinstance(value, int):
        return value, None
    if isinstance(value, str):
        text = value.strip()
        if _INT_RE.match(text):
            return int(text), f"写成了带引号的字符串 {_short(value)}, 已按整数 {int(text)} 处理"
    return None, None


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):  # datetime 是 date 的子类, 必须先判
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _as_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _near(word: str, choices: Sequence[str]) -> str | None:
    matches = difflib.get_close_matches(word, list(choices), n=1, cutoff=0.6)
    return matches[0] if matches else None


# ============================================================================
# 4. 第一层: 单文件校验
# ============================================================================

def validate_one(problem: Problem, ctx: Context) -> None:
    path = problem.path

    # --- 4.1 目录名 ---
    matched = DIR_RE.match(problem.dirname)
    if matched:
        problem.dir_prefix = matched.group("prefix")
        problem.dir_slug = matched.group("slug")
    else:
        ctx.error(
            path, "DIR_NAME", None,
            f'目录名 {problem.dirname!r} 不符合规范, 应为 "三位编号-小写短横线", '
            f"例如 007-pin-fin-natural-convection",
        )

    # --- 4.2 读文件 + 解析 YAML ---
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        ctx.error(path, "READ_ERROR", None, f"无法读取文件: {exc}")
        return
    except UnicodeDecodeError:
        ctx.error(path, "ENCODING", None, "文件不是合法的 UTF-8 编码")
        return

    try:
        data = yaml.load(text, Loader=_StrictLoader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"第 {mark.line + 1} 行第 {mark.column + 1} 列: " if mark else ""
        detail = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        ctx.error(path, "YAML_ERROR", None, f"YAML 语法错误 · {where}{detail}")
        return

    if data is None:
        ctx.error(path, "EMPTY", None, "meta.yml 是空的")
        return
    if not isinstance(data, dict):
        ctx.error(path, "NOT_MAPPING", None,
                  f"顶层必须是键值映射, 实际是{_type_name(data)}")
        return
    problem.raw = data

    # --- 4.3 未知字段 (拼写错误的第一道防线) ---
    for key in data:
        if not isinstance(key, str):
            ctx.error(path, "BAD_KEY", None,
                      f"字段名必须是字符串, 实际是{_type_name(key)}: {_short(key)}")
            continue
        if key in IGNORED_KEYS or key in FIELD_BY_KEY:
            continue
        suggestion = _near(key, list(FIELD_BY_KEY))
        hint = f', 是否想写 "{suggestion}"?' if suggestion else ""
        ctx.error(path, "UNKNOWN_KEY", str(key),
                  f"未知字段 {key!r}{hint}")

    # --- 4.4 逐字段类型 / 枚举 / 范围 ---
    for spec in FIELDS:
        if spec.key not in data:
            if spec.required:
                ctx.error(path, "MISSING", spec.key,
                          f"缺少必填字段 ({spec.doc})")
            continue
        value = data[spec.key]
        if value is None:
            if spec.required:
                ctx.error(path, "NULL", spec.key, "必填字段不能为空")
            continue
        problem.values[spec.key] = _check_field(problem, spec, value, ctx)

    # --- 4.5 日期先后 ---
    created = problem.values.get("created")
    updated = problem.values.get("updated")
    if isinstance(created, date) and isinstance(updated, date):
        if updated < created:
            ctx.error(path, "DATE_ORDER", "updated",
                      f"updated ({updated.isoformat()}) 早于 created ({created.isoformat()})")
        today = date.today()
        if updated > today:
            ctx.warn(path, "DATE_FUTURE", "updated",
                     f"updated ({updated.isoformat()}) 是未来日期, 检查一下系统时间或手误")

    # --- 4.6 编号与目录名 ---
    ident = problem.values.get("id")
    slug = problem.values.get("slug")
    if isinstance(ident, int) and problem.dir_prefix is not None:
        if f"{ident:03d}" != problem.dir_prefix:
            ctx.error(path, "ID_MISMATCH", "id",
                      f"id={ident} 与目录名前缀 {problem.dir_prefix!r} 不一致 "
                      f"(目录应改名为 {ident:03d}-{problem.dir_slug})")
    if isinstance(slug, str) and problem.dir_slug is not None:
        if slug != problem.dir_slug:
            ctx.error(path, "SLUG_MISMATCH", "slug",
                      f"slug={slug!r} 与目录名后缀 {problem.dir_slug!r} 不一致")

    # --- 4.7 status 声称的进度 vs 磁盘上的产物 ---
    validate_artifacts(problem, ctx)


def _check_field(problem: Problem, spec: Field, value: Any, ctx: Context) -> Any:
    """校验单个字段, 返回规范化后的值 (无法规范化则返回原值)。"""
    path = problem.path
    kind = spec.kind

    if kind == "int":
        number, note = _as_int(value)
        if number is None:
            ctx.error(path, "TYPE", spec.key,
                      f"应为整数, 实际是{_type_name(value)}: {_short(value)}")
            return value
        if note:
            ctx.warn(path, "COERCED", spec.key, f"{note}, 建议直接写 {number}")
        if spec.minimum is not None and number < spec.minimum:
            ctx.error(path, "RANGE", spec.key,
                      f"{number} 小于下限 {spec.minimum}")
        if spec.maximum is not None and number > spec.maximum:
            ctx.error(path, "RANGE", spec.key,
                      f"{number} 大于上限 {spec.maximum}")
        return number

    if kind in ("text", "slug"):
        if isinstance(value, str) and not value.strip():
            # 空字符串按"没填"处理: 可选字段直接跳过, 必填字段明确报错。
            if spec.required:
                ctx.error(path, "EMPTY", spec.key, "必填字段不能是空字符串")
            return None
        text = _as_text(value)
        if text is None:
            ctx.error(path, "TYPE", spec.key,
                      f"应为非空字符串, 实际是{_type_name(value)}: {_short(value)}")
            return value
        if kind == "slug" and not SLUG_RE.match(text):
            ctx.error(path, "SLUG_FORMAT", spec.key,
                      f"{text!r} 不是小写短横线格式 (只允许 a-z 0-9 和 -)")
        return text

    if kind == "date":
        parsed = _as_date(value)
        if parsed is None:
            ctx.error(path, "TYPE", spec.key,
                      f"应为 YYYY-MM-DD 日期, 实际是{_type_name(value)}: {_short(value)}")
            return value
        return parsed

    if kind == "enum":
        text = _as_text(value)
        if text is None:
            ctx.error(path, "TYPE", spec.key,
                      f"应为字符串, 实际是{_type_name(value)}: {_short(value)}")
            return value
        if text not in spec.choices:
            suggestion = _near(text, spec.choices)
            hint = f', 是否想写 "{suggestion}"?' if suggestion else ""
            ctx.error(path, "ENUM", spec.key,
                      f"{spec.key} 取值 {text!r} 不在允许范围内{hint}")
            return value
        return text

    if kind in ("list-enum", "list-int", "list-text"):
        if not isinstance(value, list):
            ctx.error(path, "TYPE", spec.key,
                      f"应为列表, 实际是{_type_name(value)}: {_short(value)}")
            return value
        if not value:
            # 可选字段写成空列表表示"没有", 不算错; 只有 methods 必须有内容。
            if spec.key == "methods":
                ctx.error(path, "EMPTY_LIST", spec.key, "至少要写 1 项")
            return []
        items: list[Any] = []
        for index, item in enumerate(value):
            label = f"{spec.key}[{index}]"
            if kind == "list-int":
                number, note = _as_int(item)
                if number is None:
                    ctx.error(path, "TYPE", label,
                              f"应为整数, 实际是{_type_name(item)}: {_short(item)}")
                    continue
                if note:
                    ctx.warn(path, "COERCED", label, note)
                items.append(number)
            elif kind == "list-text":
                text = _as_text(item)
                if text is None:
                    ctx.error(path, "TYPE", label,
                              f"应为非空字符串, 实际是{_type_name(item)}: {_short(item)}")
                    continue
                items.append(text)
            else:  # list-enum
                text = _as_text(item)
                if text is None:
                    ctx.error(path, "TYPE", label,
                              f"应为字符串, 实际是{_type_name(item)}: {_short(item)}")
                    continue
                if text not in spec.choices:
                    suggestion = _near(text, spec.choices)
                    hint = f', 是否想写 "{suggestion}"?' if suggestion else ""
                    ctx.error(path, "ENUM", label, f"取值 {text!r} 不在允许范围内{hint}")
                    continue
                items.append(text)
        duplicates = {item for item in items if items.count(item) > 1}
        for duplicate in sorted(duplicates, key=str):
            ctx.warn(path, "DUPLICATE", spec.key, f"重复项 {duplicate!r}")
        return items

    ctx.error(path, "INTERNAL", spec.key, f"未实现的字段类型 {kind!r}")
    return value


# ============================================================================
# 5. 第三层: status 与磁盘产物是否一致
# ============================================================================

def _content_files(directory: Path) -> list[Path]:
    """列出目录下真正的内容文件, 忽略占位符和隐藏文件。"""
    if not directory.is_dir():
        return []
    found: list[Path] = []
    for item in directory.rglob("*"):
        if not item.is_file() or item.name in JUNK_FILES:
            continue
        if any(part.startswith(".") for part in item.relative_to(directory).parts):
            continue
        found.append(item)
    return found


def _has_paper_doc(directory: Path) -> bool:
    return any(p.suffix.lower() in {".tex", ".md", ".pdf"} for p in _content_files(directory))


def validate_artifacts(problem: Problem, ctx: Context) -> None:
    """核对 status 声称的进度与目录内容是否吻合。

    这是整个校验器最有用的一层: 前两层只能保证格式正确, 这一层能保证
    "已发布" 这三个字不是随手写的。
    """
    status = problem.values.get("status")
    if status not in {"in-progress", "review", "published"}:
        return

    base = problem.path.parent
    path = problem.path
    code = _content_files(base / "code")
    paper = _content_files(base / "paper")
    results = _content_files(base / "results")

    if status == "in-progress":
        if not (base / "statement.md").exists() and not (base / "model.md").exists():
            ctx.warn(path, "ARTIFACT", None,
                     "status=in-progress, 但还没有 statement.md 或 model.md")
        return

    if status in {"review", "published"}:
        if not code:
            ctx.error(path, "ARTIFACT", None,
                      f"status={status}, 但 code/ 目录是空的")
        if not paper:
            ctx.error(path, "ARTIFACT", None,
                      f"status={status}, 但 paper/ 目录是空的")
        elif not _has_paper_doc(base / "paper"):
            ctx.error(path, "ARTIFACT", None,
                      "paper/ 里没有 .tex / .md / .pdf 文件")

    if status == "published":
        if not results:
            ctx.warn(path, "ARTIFACT", None,
                     "status=published, 但 results/ 是空的 (建议把图表和数据放进去)")
        if not problem.values.get("summary"):
            ctx.error(path, "ARTIFACT", "summary",
                      "status=published, 必须写 summary")
        if not problem.values.get("validation"):
            ctx.error(path, "ARTIFACT", "validation",
                      "status=published, 必须写明用了哪些验证方式")


# ============================================================================
# 6. 第二层: 跨文件一致性
# ============================================================================

def validate_cross_file(ctx: Context) -> None:
    by_id: dict[int, Problem] = {}
    for problem in ctx.problems:
        ident = problem.values.get("id")
        if not isinstance(ident, int):
            continue
        if ident in by_id:
            ctx.error(
                problem.path, "DUPLICATE_ID", "id",
                f"id={ident} 与 {by_id[ident].dirname} 重复",
            )
        else:
            by_id[ident] = problem

    # 前置题必须存在、不能指向自己、不能成环。
    for problem in ctx.problems:
        deps = problem.values.get("prerequisites")
        ident = problem.values.get("id")
        if not isinstance(deps, list) or not isinstance(ident, int):
            continue
        for dep in deps:
            if not isinstance(dep, int):
                continue
            if dep == ident:
                ctx.error(problem.path, "PREREQ_SELF", "prerequisites",
                          f"前置题不能是自己 (id={dep})")
            elif dep not in by_id:
                ctx.error(problem.path, "PREREQ_MISSING", "prerequisites",
                          f"前置题 {dep:03d} 不存在")

    for cycle in _find_cycles(by_id):
        node = by_id[cycle[0]]
        chain = " -> ".join(f"{n:03d}" for n in cycle)
        ctx.error(node.path, "PREREQ_CYCLE", "prerequisites",
                  f"前置关系成环: {chain}")

    # 编号断档只是提醒: 计划里的题本来就可能先做后面的。
    if by_id:
        lowest, highest = min(by_id), max(by_id)
        missing = [n for n in range(lowest, highest + 1) if n not in by_id]
        if missing and len(by_id) >= 3:
            shown = ", ".join(f"{n:03d}" for n in missing[:8])
            more = " 等" if len(missing) > 8 else ""
            ctx.warn(ctx.root, "ID_GAP", None,
                     f"编号不连续, 缺少 {shown}{more} ({len(missing)} 个)")


def _find_cycles(by_id: dict[int, Problem]) -> list[tuple[int, ...]]:
    WHITE, GREY, BLACK = 0, 1, 2
    color: dict[int, int] = {ident: WHITE for ident in by_id}
    stack: list[int] = []
    cycles: list[tuple[int, ...]] = []
    seen_cycles: set[frozenset[int]] = set()

    def visit(node: int) -> None:
        color[node] = GREY
        stack.append(node)
        problem = by_id[node]
        deps = problem.values.get("prerequisites")
        for dep in sorted(d for d in (deps or []) if isinstance(d, int) and d in by_id):
            if color[dep] == GREY:
                start = stack.index(dep)
                cycle = tuple(stack[start:]) + (dep,)
                key = frozenset(cycle)
                if key not in seen_cycles:
                    seen_cycles.add(key)
                    cycles.append(cycle)
            elif color[dep] == WHITE:
                visit(dep)
        stack.pop()
        color[node] = BLACK

    for ident in sorted(by_id):
        if color[ident] == WHITE:
            visit(ident)
    return cycles


# ============================================================================
# 7. 输出
# ============================================================================

_ANSI = {"red": "31", "yellow": "33", "green": "32", "dim": "2", "bold": "1", "cyan": "36"}


def _enable_ansi() -> bool:
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                return False
            return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
        except Exception:
            return False
    return True


class Styler:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, text: str, *styles: str) -> str:
        if not self.enabled or not styles:
            return text
        codes = ";".join(_ANSI[s] for s in styles)
        return f"\x1b[{codes}m{text}\x1b[0m"


def _relative(path: Path, cwd: Path) -> str:
    try:
        return path.relative_to(cwd).as_posix()
    except ValueError:
        return str(path)


def render_text(ctx: Context, verbose: bool, paint: Styler, strict: bool = False) -> str:
    out: list[str] = []
    errors = [i for i in ctx.issues if i.severity == "error"]
    warnings = [i for i in ctx.issues if i.severity == "warning"]

    out.append(paint("100MATH  meta.yml 校验", "bold"))
    out.append(paint(f"根目录  {_relative(ctx.root, ctx.cwd)}", "dim"))
    out.append("")

    grouped: dict[Path, list[Issue]] = {}
    for issue in ctx.issues:
        grouped.setdefault(issue.file, []).append(issue)

    clean = [p for p in ctx.problems if p.path not in grouped]
    for problem in ctx.problems:
        issues = grouped.get(problem.path)
        if not issues:
            if verbose:
                out.append(f"  {paint('ok', 'green')}  {_relative(problem.path, ctx.cwd)}")
            continue
        has_error = any(i.severity == "error" for i in issues)
        tag = paint("FAIL", "red", "bold") if has_error else paint("warn", "yellow", "bold")
        out.append(f"  {tag}  {_relative(problem.path, ctx.cwd)}")
        ordered = sorted(issues, key=lambda i: (i.severity != "error", i.field or ""))
        for issue in ordered:
            color = "red" if issue.severity == "error" else "yellow"
            label = paint(f"{issue.severity:<7}", color)
            code = paint(f"{issue.code:<20}", "cyan")
            where = f"{issue.field}: " if issue.field else ""
            out.append(f"        {label} {code} {where}{issue.message}")
        out.append("")

    if clean and not verbose and ctx.problems:
        if len(clean) == len(ctx.problems):
            out.append(paint(f"  全部 {len(clean)} 个题目通过", "green"))
        else:
            out.append(paint(f"  另有 {len(clean)} 个题目全部通过", "green"))
        out.append("")

    # 汇总
    out.append("-" * 68)
    failed = len({i.file for i in errors})
    out.append(
        f"{len(ctx.problems)} 个题目 | "
        f"{failed} 个有错误 | "
        f"{paint(str(len(errors)), 'red')} 错误 | "
        f"{paint(str(len(warnings)), 'yellow')} 警告"
    )

    for label, key, allowed in (("状态", "status", STATUS_KEYS),
                                ("领域", "domain", DOMAIN_KEYS)):
        counter: dict[str, int] = {}
        for problem in ctx.problems:
            value = problem.values.get(key)
            if isinstance(value, str) and value in allowed:
                counter[value] = counter.get(value, 0) + 1
        if counter:
            detail = " · ".join(
                f"{name} {count}" for name, count in sorted(counter.items(), key=lambda kv: -kv[1])
            )
            out.append(paint(f"{label}    {detail}", "dim"))

    out.append("")
    if errors:
        out.append(paint("校验未通过", "red", "bold"))
    elif strict and warnings:
        out.append(paint("校验未通过 (--strict: 警告按错误处理)", "yellow", "bold"))
    else:
        out.append(paint("校验通过", "green", "bold"))
    return "\n".join(out)


# ============================================================================
# 8. 生成 JSON Schema (给编辑器用)
# ============================================================================

def build_json_schema() -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for spec in FIELDS:
        node: dict[str, Any] = {"description": spec.doc}
        if spec.kind == "int":
            node["type"] = "integer"
            if spec.minimum is not None:
                node["minimum"] = spec.minimum
            if spec.maximum is not None:
                node["maximum"] = spec.maximum
        elif spec.kind == "text":
            node["type"] = "string"
            node["minLength"] = 1
        elif spec.kind == "slug":
            node["type"] = "string"
            node["pattern"] = SLUG_RE.pattern
        elif spec.kind == "date":
            node["type"] = "string"
            node["format"] = "date"
        elif spec.kind == "enum":
            node["type"] = "string"
            node["enum"] = list(spec.choices)
        elif spec.kind == "list-text":
            node["type"] = "array"
            node["items"] = {"type": "string"}
        elif spec.kind == "list-int":
            node["type"] = "array"
            node["items"] = {"type": "integer", "minimum": 1, "maximum": 100}
        elif spec.kind == "list-enum":
            node["type"] = "array"
            node["items"] = {"type": "string", "enum": list(spec.choices)}
        properties[spec.key] = node

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "100MATH problem metadata",
        "type": "object",
        "properties": properties,
        "required": [spec.key for spec in FIELDS if spec.required],
        "additionalProperties": False,
    }


# ============================================================================
# 9. 主流程
# ============================================================================

def collect_problems(root: Path, ctx: Context) -> list[Problem]:
    if (root / "meta.yml").exists():
        return [Problem(dirname=root.name, path=root / "meta.yml")]

    problems: list[Problem] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith((".", "_")):
            continue
        meta = child / "meta.yml"
        if meta.exists():
            problems.append(Problem(dirname=child.name, path=meta))
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        prog="validate_meta.py",
        description="校验 100MATH 题库里每道题的 meta.yml",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python tools/validate_meta.py\n"
            "  python tools/validate_meta.py --path problems/007-pin-fin\n"
            "  python tools/validate_meta.py --strict --json > report.json\n"
        ),
    )
    parser.add_argument("--path", default=str(repo_root / "problems"),
                        help="要校验的目录, 或单个题目目录 (默认 problems/)")
    parser.add_argument("--json", action="store_true", help="输出 JSON, 便于 CI 解析")
    parser.add_argument("--strict", action="store_true", help="警告也算失败")
    parser.add_argument("--verbose", "-v", action="store_true", help="连通过的题目也列出来")
    parser.add_argument("--no-color", action="store_true", help="强制关闭颜色")
    parser.add_argument("--emit-schema", metavar="PATH",
                        help="把 JSON Schema 写到指定路径然后退出")
    args = parser.parse_args(argv)

    if args.emit_schema:
        target = Path(args.emit_schema)
        target.parent.mkdir(parents=True, exist_ok=True)
        # newline="\n": 让 Windows 和 Linux 生成的文件字节完全一致, 便于 CI 比对
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(
                json.dumps(build_json_schema(), ensure_ascii=False, indent=2) + "\n"
            )
        print(f"已写出 JSON Schema: {target}")
        return 0

    root = Path(args.path)
    if not root.is_absolute():
        root = (Path.cwd() / root).resolve()
    if not root.exists():
        sys.stderr.write(f"找不到目录: {root}\n")
        return 2

    ctx = Context(root=root, cwd=Path.cwd())
    ctx.problems = collect_problems(root, ctx)

    if not ctx.problems:
        print(f"在 {root} 下没有找到任何 meta.yml")
        return 0

    for problem in ctx.problems:
        validate_one(problem, ctx)
    validate_cross_file(ctx)

    errors = [i for i in ctx.issues if i.severity == "error"]
    warnings = [i for i in ctx.issues if i.severity == "warning"]
    failed = bool(errors) or (args.strict and bool(warnings))

    if args.json:
        report = {
            "ok": not failed,
            "root": str(root),
            "checked": len(ctx.problems),
            "errors": [i.as_dict() for i in errors],
            "warnings": [i.as_dict() for i in warnings],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        paint = Styler(_enable_ansi() and not args.no_color)
        print(render_text(ctx, args.verbose, paint, strict=args.strict))

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
