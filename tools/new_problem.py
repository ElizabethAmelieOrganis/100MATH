#!/usr/bin/env python3
"""100MATH - 新题目骨架生成器。

一条命令建好一道题的目录、meta.yml 和 statement.md 草稿, 并在最后自动跑一次
校验。目的有两个: 省掉手工复制模板, 更重要的是不让编号、slug、枚举值写错。

用法:
    python tools/new_problem.py 7 pin-fin-natural-convection \
        --domain heat-transfer --methods pde,finite-volume \
        --title "针肋阵列的自然对流散热"

必填:
    id           1-100, 会成为目录名的三位前缀
    slug         小写短横线标识, 会成为目录名的后半段
    --domain     学科, 取值见 tools/validate_meta.py 的 DOMAINS
    --methods    逗号分隔, 取值见 METHODS

可选:
    --title      题目标题, 缺省用 slug
    --difficulty 1-5, 默认 3
    --status     默认 planned
    --prereq     逗号分隔的前置题目编号
    --data       额外创建 data/raw、data/processed 和 data/README.md
    --problems-dir  题目根目录, 默认 problems/(测试时用)

退出码: 0 成功 / 1 生成后校验未通过 / 2 参数或冲突问题
"""

from __future__ import annotations

import argparse
import difflib
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_meta as vm  # noqa: E402  (需要先把 tools/ 放进 sys.path)

# 裸写会改变含义的标量: YAML 1.1 会把它们解析成布尔值或别的类型。
_YAML_RESERVED = {
    "", "~", "null", "true", "false", "yes", "no", "on", "off", "y", "n",
}


def _yaml_scalar(text: str) -> str:
    """把字符串写成安全的 YAML 标量: 能裸写就裸写, 否则加双引号。"""
    plain = (
        text == text.strip()
        and text.lower() not in _YAML_RESERVED
        and not text[0].isdigit()
        and text[0] not in "-?:,[]{}#&*!|>'\"%@`"
        and ": " not in text
        and " #" not in text
        and "\n" not in text
    )
    if plain:
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _split_list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _write(path: Path, text: str) -> None:
    """统一用 LF 写入, 避免 Windows 上生成的文件与仓库的换行符规则不一致。"""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _scan_existing(problems_dir: Path) -> tuple[dict[int, str], dict[str, str]]:
    """返回 (编号 -> 目录名, slug -> 目录名), 用于查重。"""
    by_id: dict[int, str] = {}
    by_slug: dict[str, str] = {}
    for child in sorted(problems_dir.iterdir()):
        if not child.is_dir() or child.name.startswith((".", "_")):
            continue
        matched = vm.DIR_RE.match(child.name)
        if not matched:
            continue
        by_id[int(matched.group("prefix"))] = child.name
        by_slug[matched.group("slug")] = child.name
    return by_id, by_slug


def _render_meta(
    ident: int,
    slug: str,
    title: str,
    domain: str,
    methods: list[str],
    difficulty: int,
    status: str,
    prereqs: list[int],
    today: str,
) -> str:
    lines = [
        "# yaml-language-server: $schema=../../tools/meta.schema.json",
        "# 由 tools/new_problem.py 生成。字段说明见 tools/README.md",
        f"id: {ident}",
        f"slug: {slug}",
        f"title: {_yaml_scalar(title)}",
        f"domain: {domain}",
        f"methods: [{', '.join(methods)}]",
        f"difficulty: {difficulty}",
        f"status: {status}",
        f"created: {today}",
        f"updated: {today}",
    ]
    if prereqs:
        lines.append(f"prerequisites: [{', '.join(str(n) for n in prereqs)}]")
    lines += [
        "",
        "# 可选字段: tags / software / validation / summary / references / note",
        "# status=published 时必须补上 summary 和 validation",
    ]
    return "\n".join(lines) + "\n"


def _render_statement(ident: int, title: str) -> str:
    return (
        f"# {ident:03d} {title}\n"
        "\n"
        "## 原题\n"
        "(原题照抄, 不要改写 —— 题面的措辞里往往藏着边界条件。)\n"
        "\n"
        "## 要求回答什么\n"
        "1. \n"
        "\n"
        "## 已知与约定\n"
        "- 单位: SI\n"
        "- \n"
        "\n"
        "## 我的补充假设\n"
        "- (题目未说明、但建模必须确定的量。写在这里, 论文里可直接引用。)\n"
    )


def _render_data_readme(today: str) -> str:
    return (
        "# 数据说明\n"
        "\n"
        "## 来源\n"
        f"(作者, 期刊, 年份, DOI / URL; 获取日期 {today})\n"
        "\n"
        "## 变量\n"
        "| 列 | 含义 | 单位 |\n"
        "|---|---|---|\n"
        "\n"
        "## 规模与校验\n"
        "(行数 × 列数; 文件哈希)\n"
        "\n"
        "## 许可\n"
        "(能否随仓库公开分发。不能公开的, 写清获取方式, 只提交处理脚本。)\n"
        "\n"
        "## 已知问题\n"
        "(原始数据里的异常点、缺失值、单位疑点。不要在这里修, 在 code/ 里处理。)\n"
        "\n"
        "---\n"
        "计算文件哈希:\n"
        "\n"
        "```powershell\n"
        "Get-FileHash data\\raw\\<文件名> -Algorithm SHA256\n"
        "```\n"
    )


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        prog="new_problem.py",
        description="生成一道新题目的骨架目录并校验",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python tools/new_problem.py 7 pin-fin-natural-convection \\\n"
            "      --domain heat-transfer --methods pde,finite-volume \\\n"
            '      --title "针肋阵列的自然对流散热"\n'
            "\n"
            "查看可选枚举:\n"
            "  python -c \"import sys; sys.path.insert(0,'tools'); "
            "import validate_meta as v; "
            "print(v.DOMAIN_KEYS); print(v.METHOD_KEYS)\"\n"
        ),
    )
    parser.add_argument("id", type=int, help="题目编号 1-100")
    parser.add_argument("slug", help="小写短横线标识")
    parser.add_argument("--domain", required=True, help="学科归属 (必填)")
    parser.add_argument("--methods", required=True, help="逗号分隔的方法 (必填)")
    parser.add_argument("--title", help="题目标题, 缺省用 slug")
    parser.add_argument("--difficulty", type=int, default=3, help="难度 1-5, 默认 3")
    parser.add_argument("--status", default="planned", help="进度状态, 默认 planned")
    parser.add_argument("--prereq", default="", help="逗号分隔的前置题目编号")
    parser.add_argument("--data", action="store_true", help="同时创建 data/ 目录")
    parser.add_argument("--problems-dir", default=str(repo_root / "problems"),
                        help="题目根目录, 默认 problems/")
    args = parser.parse_args(argv)

    problems_dir = Path(args.problems_dir)
    if not problems_dir.is_absolute():
        problems_dir = (Path.cwd() / problems_dir).resolve()

    title = args.title or args.slug
    methods = _split_list(args.methods)
    prereqs_raw = _split_list(args.prereq)
    today = date.today().isoformat()

    # ---------------- 先把参数全查一遍, 一个问题都不写进磁盘 ----------------
    problems: list[str] = []

    if not 1 <= args.id <= 100:
        problems.append(f"编号 {args.id} 超出范围 1-100")
    if not vm.SLUG_RE.match(args.slug):
        problems.append(
            f"slug {args.slug!r} 不是小写短横线格式 (只允许 a-z 0-9 和 -)"
        )
    if args.domain not in vm.DOMAIN_KEYS:
        near = difflib.get_close_matches(args.domain, list(vm.DOMAIN_KEYS), n=1, cutoff=0.5)
        hint = f", 是否想写 {near[0]!r}?" if near else ""
        problems.append(f"未知学科 {args.domain!r}{hint} (可选: {', '.join(vm.DOMAIN_KEYS)})")
    if not methods:
        problems.append("--methods 不能为空")
    for method in methods:
        if method not in vm.METHOD_KEYS:
            near = difflib.get_close_matches(method, list(vm.METHOD_KEYS), n=1, cutoff=0.5)
            hint = f", 是否想写 {near[0]!r}?" if near else ""
            problems.append(f"未知方法 {method!r}{hint}")
    if not 1 <= args.difficulty <= 5:
        problems.append(f"难度 {args.difficulty} 超出范围 1-5")
    if args.status not in vm.STATUS_KEYS:
        problems.append(
            f"未知状态 {args.status!r} (可选: {', '.join(vm.STATUS_KEYS)})"
        )

    prereqs: list[int] = []
    for item in prereqs_raw:
        if not item.isdigit():
            problems.append(f"前置编号 {item!r} 不是正整数")
        else:
            prereqs.append(int(item))
    if not 1 <= len(title) <= 200:
        problems.append("标题长度不合理")

    target = problems_dir / f"{args.id:03d}-{args.slug}"
    by_id: dict[int, str] = {}
    by_slug: dict[str, str] = {}
    if problems_dir.is_dir():
        by_id, by_slug = _scan_existing(problems_dir)
    else:
        problems.append(f"题目根目录不存在: {problems_dir}")
    if target.exists():
        problems.append(f"目录已存在: {target.name}")
    if args.id in by_id:
        problems.append(f"编号 {args.id:03d} 已被 {by_id[args.id]} 占用")
    if args.slug in by_slug:
        problems.append(f"slug {args.slug!r} 已被 {by_slug[args.slug]} 占用")
    for dep in prereqs:
        if dep not in by_id:
            problems.append(f"前置题 {dep:03d} 还不存在 (会写进 meta.yml, 校验会报错)")
        if dep == args.id:
            problems.append("前置题不能是自己")

    if problems:
        sys.stderr.write("无法创建, 先解决这些问题:\n")
        for item in problems:
            sys.stderr.write(f"  - {item}\n")
        return 2

    # ---------------- 写入 ----------------
    target.mkdir(parents=True)
    try:
        _write(
            target / "meta.yml",
            _render_meta(args.id, args.slug, title, args.domain, methods,
                         args.difficulty, args.status, prereqs, today),
        )
        _write(target / "statement.md", _render_statement(args.id, title))
        for name in ("code", "results", "paper"):
            directory = target / name
            directory.mkdir()
            _write(directory / ".gitkeep", "")
        if args.data:
            for name in ("data/raw", "data/processed"):
                directory = target / name
                directory.mkdir(parents=True)
                _write(directory / ".gitkeep", "")
            _write(target / "data" / "README.md", _render_data_readme(today))
    except OSError as exc:
        sys.stderr.write(f"写入失败: {exc}\n")
        return 2

    # ---------------- 报告 ----------------
    def rel(path: Path) -> str:
        try:
            return path.relative_to(Path.cwd()).as_posix()
        except ValueError:
            return str(path)

    print(f"\n已创建 {rel(target)}/")
    print("  meta.yml")
    print("  statement.md")
    if args.data:
        print("  data/raw/  data/processed/  data/README.md")
    print("  code/  results/  paper/")
    print()

    code = vm.main(["--path", str(target)])
    if code != 0:
        sys.stderr.write("\n骨架已生成, 但校验没通过 —— 请按上面的提示修改 meta.yml\n")
        return 1

    print()
    print("下一步:")
    print(f"  1. 写 {rel(target / 'statement.md')} 的「我的补充假设」")
    print(f"  2. 把 status 改成 in-progress, 并同步 updated")
    print(f"  3. python tools/validate_meta.py --path {rel(target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
