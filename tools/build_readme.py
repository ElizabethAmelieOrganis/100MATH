#!/usr/bin/env python3
"""从各题的 meta.yml 生成仓库首页 README.md 的总表。

设计原则：**README 完全由数据派生**。手写内容放在 templates/readme_head.md 与
templates/readme_foot.md，脚本只负责中间的题目总表与进度统计。这样 100 道题时
总表不会与实际脱节，也不会有人忘了更新。

用法：
    python tools/build_readme.py            # 生成 README.md
    python tools/build_readme.py --check    # 只检查是否最新（CI 用），过期返回 1
    python tools/build_readme.py --force    # 即使有校验错误也生成
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_meta as vm  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBLEMS_DIR = REPO_ROOT / "problems"
HEAD_FILE = REPO_ROOT / "templates" / "readme_head.md"
FOOT_FILE = REPO_ROOT / "templates" / "readme_foot.md"
README_FILE = REPO_ROOT / "README.md"

BEGIN = "<!-- BEGIN:PROBLEMS （自动生成，勿手改） -->"
END = "<!-- END:PROBLEMS -->"

DOMAIN_LABEL = dict(vm.DOMAINS)
METHOD_LABEL = dict(vm.METHODS)
STATUS_LABEL = {
    "planned": "计划",
    "in-progress": "进行中",
    "review": "待复查",
    "published": "已发布",
    "archived": "已归档",
}


def load_problems() -> tuple[list[vm.Problem], vm.Context]:
    ctx = vm.Context(root=PROBLEMS_DIR, cwd=Path.cwd())
    if not PROBLEMS_DIR.is_dir():
        raise SystemExit(f"找不到题目目录: {PROBLEMS_DIR}")
    ctx.problems = vm.collect_problems(PROBLEMS_DIR, ctx)
    for problem in ctx.problems:
        vm.validate_one(problem, ctx)
    vm.validate_cross_file(ctx)
    return ctx.problems, ctx


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _stars(level: object) -> str:
    try:
        value = int(level)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "—"
    value = max(0, min(5, value))
    return "★" * value + "☆" * (5 - value)


def _status(values: dict) -> str:
    raw = values.get("status")
    if not isinstance(raw, str):
        return "—"
    return STATUS_LABEL.get(raw, raw)


def _methods(values: dict, limit: int = 3) -> str:
    raw = values.get("methods")
    if not isinstance(raw, list) or not raw:
        return "—"
    labels = [METHOD_LABEL.get(item, str(item)) for item in raw]
    if len(labels) > limit:
        return "、".join(labels[:limit]) + f" 等 {len(labels)} 项"
    return "、".join(labels)


def _links(problem: vm.Problem) -> str:
    base = problem.path.parent
    parts: list[str] = []
    paper = base / "paper" / "main.pdf"
    if paper.exists():
        parts.append(f"[论文]({_rel(paper)})")
    model = base / "model.md"
    if model.exists():
        parts.append(f"[建模]({_rel(model)})")
    if (base / "code").is_dir():
        parts.append(f"[代码]({_rel(base / 'code')})")
    return " · ".join(parts) if parts else "—"


def build_block(problems: list[vm.Problem]) -> str:
    lines: list[str] = [BEGIN, ""]

    total = len(problems)
    counts: dict[str, int] = {}
    for problem in problems:
        status = problem.values.get("status")
        if isinstance(status, str):
            counts[status] = counts.get(status, 0) + 1

    published = counts.get("published", 0)
    active = counts.get("in-progress", 0) + counts.get("review", 0)

    lines.append("## 进度")
    lines.append("")
    lines.append(
        f"**{total} / 100** 题已建档　·　已发布 {published}　·　"
        f"进行中/待复查 {active}　·　计划 {counts.get('planned', 0)}"
    )
    lines.append("")

    domain_counts: dict[str, int] = {}
    for problem in problems:
        domain = problem.values.get("domain")
        if isinstance(domain, str):
            domain_counts[domain] = domain_counts.get(domain, 0) + 1
    if domain_counts:
        shown = [
            f"{DOMAIN_LABEL.get(key, key)} {count}"
            for key, count in sorted(domain_counts.items(), key=lambda kv: -kv[1])
        ]
        lines.append("学科分布：" + "　·　".join(shown))
        lines.append("")

    lines.append("## 题目总表")
    lines.append("")

    if not problems:
        lines.append("_暂无题目。用 `python tools/new_problem.py` 建第一道题。_")
        lines.append("")
        lines.append(END)
        return "\n".join(lines)

    lines.append("| 编号 | 题目 | 学科 | 方法 | 难度 | 状态 | 链接 |")
    lines.append("|:---:|---|---|---|:---:|:---:|---|")
    ordered = sorted(
        problems,
        key=lambda p: (p.values.get("id") if isinstance(p.values.get("id"), int) else 999, p.dirname),
    )
    for problem in ordered:
        values = problem.values
        ident = values.get("id")
        number = f"{ident:03d}" if isinstance(ident, int) else "—"
        title = values.get("title")
        title = title if isinstance(title, str) else problem.dirname
        domain = values.get("domain")
        domain_text = DOMAIN_LABEL.get(domain, str(domain)) if isinstance(domain, str) else "—"
        lines.append(
            f"| {number} | [{title}]({_rel(problem.path.parent)}) | {domain_text} "
            f"| {_methods(values)} | {_stars(values.get('difficulty'))} "
            f"| {_status(values)} | {_links(problem)} |"
        )
    lines.append("")
    lines.append(END)
    return "\n".join(lines)


def build_readme(problems: list[vm.Problem]) -> str:
    head = HEAD_FILE.read_text(encoding="utf-8").rstrip()
    foot = FOOT_FILE.read_text(encoding="utf-8").rstrip()
    return f"{head}\n\n{build_block(problems)}\n\n{foot}\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    parser = argparse.ArgumentParser(
        prog="build_readme.py",
        description="从 problems/*/meta.yml 生成仓库首页 README.md",
    )
    parser.add_argument("--check", action="store_true",
                        help="只检查 README 是否最新，过期返回 1（CI 用）")
    parser.add_argument("--force", action="store_true",
                        help="即使 meta.yml 有校验错误也生成")
    args = parser.parse_args(argv)

    problems, ctx = load_problems()
    errors = [issue for issue in ctx.issues if issue.severity == "error"]
    if errors and not args.force:
        sys.stderr.write(f"meta.yml 有 {len(errors)} 个错误，先修复再生成：\n")
        for issue in errors[:10]:
            sys.stderr.write(f"  {issue.file}: {issue.message}\n")
        sys.stderr.write("（如确需生成，加 --force）\n")
        return 1

    content = build_readme(problems)

    if args.check:
        current = README_FILE.read_text(encoding="utf-8") if README_FILE.exists() else ""
        # 归一化后再比较：BOM 与 CRLF 是编辑器/checkout 的格式差异，不是内容差异，
        # 不该让 CI 失败。
        def _normalize(text: str) -> str:
            return text.lstrip("\ufeff").replace("\r\n", "\n")

        if _normalize(current) != _normalize(content):
            sys.stderr.write(
                "README.md 与 meta.yml 不一致，请运行：python tools/build_readme.py\n"
            )
            return 1
        print("README.md 已是最新")
        return 0

    README_FILE.write_text(content, encoding="utf-8", newline="\n")
    print(f"已生成 {README_FILE.name}：{len(problems)} 道题")
    for problem in sorted(problems, key=lambda p: p.values.get("id", 999)):
        print(f"  {problem.values.get('id', '?'):>3}  {problem.dirname}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
