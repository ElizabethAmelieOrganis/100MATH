# 100MATH 题目元数据校验器

`tools/validate_meta.py` 校验每道题的 `meta.yml`。它做三件事:

1. **单文件**: 必填字段齐不齐、类型对不对、枚举值有没有拼错、有没有打错的键名。
2. **跨文件**: 编号唯一且与目录名一致、`slug` 与目录名一致、前置题存在、前置关系没有成环。
3. **一致性**: `status` 声称的进度, 磁盘上是否真有对应产物。

第三层是重点。格式正确只说明文件能读, 而 `status: published` 却找不到论文, 才是真正会让项目门面失信的问题。

## 依赖

```bash
python -m pip install -r requirements-dev.txt
```

## 用法

```bash
# 校验整个题库
python tools/validate_meta.py

# 只校验一道题(开发时最常用)
python tools/validate_meta.py --path problems/007-pin-fin-natural-convection

# 连通过的题也列出来
python tools/validate_meta.py -v

# 机器可读, 给 CI 用
python tools/validate_meta.py --strict --json > report.json

# 重新生成 JSON Schema(改了字段或枚举之后要跑)
python tools/validate_meta.py --emit-schema tools/meta.schema.json
```

退出码: `0` 通过, `1` 有错误, `2` 用法或环境问题。

> **Windows 上的一个坑**: Windows PowerShell 5.1 的 `>` 重定向会把输出写成 UTF-16,
> 直接 `python ... --json > report.json` 得到的文件, 其它程序按 UTF-8 读会失败。
> 需要落盘时用下面两种之一:
>
> ```powershell
> cmd /c "python tools/validate_meta.py --json > report.json"
> # 或
> python tools/validate_meta.py --json | Out-File -Encoding utf8 report.json
> ```
>
> 在 Linux / macOS 或 PowerShell 7 上直接 `>` 即可。

## 新建一道题

不用手工复制模板:

```powershell
python tools/new_problem.py 7 pin-fin-natural-convection `
    --domain heat-transfer --methods pde,finite-volume `
    --title "针肋阵列的自然对流散热"
```

它会建好目录、`meta.yml`、`statement.md` 草稿, 以及 `code/` `results/` `paper/` 三个空目录,
最后自动跑一次校验。加 `--data` 会额外创建 `data/raw`、`data/processed` 和 `data/README.md`。

参数有问题(编号重复、slug 已被占用、枚举拼错、前置题不存在)会直接拒绝创建, **一个文件都不写**,
所以不会留下半成品目录。

必填只有四项: 编号、slug、`--domain`、`--methods`。查看可选枚举:

```powershell
python -c "import sys; sys.path.insert(0,'tools'); import validate_meta as v; print(v.DOMAIN_KEYS); print(v.METHOD_KEYS)"
```

## 生成本仓库首页 README

仓库根目录的 `README.md` 是**生成出来的**, 不要手工编辑:

```powershell
python tools/build_readme.py            # 重新生成
python tools/build_readme.py --check    # 只检查是否最新 (CI 用), 过期返回 1
```

脚本读取所有 `problems/*/meta.yml`, 生成进度统计与题目总表。手写内容放在
`templates/readme_head.md` 与 `templates/readme_foot.md`, 脚本负责拼装, 因此
总表永远不会与实际题目脱节。

`--check` 会先归一化 BOM 与换行符再比较, 所以 Windows 上的 CRLF 不会造成误报;
但只要总表内容真的变了, 它就会失败。

## 字段

| 字段 | 必填 | 类型 | 说明 |
|---|---|---|---|
| `id` | 是 | 整数 1-100 | 必须等于目录名的三位前缀 |
| `slug` | 是 | 小写短横线 | 必须等于目录名的后半段 |
| `title` | 是 | 字符串 | 题目标题 |
| `domain` | 是 | 枚举 | 学科归属 |
| `methods` | 是 | 枚举列表 | 数学 / 数值方法, 至少 1 项 |
| `difficulty` | 是 | 整数 1-5 | 难度 |
| `status` | 是 | 枚举 | 进度状态 |
| `created` | 是 | 日期 | 建档日期 |
| `updated` | 是 | 日期 | 最近更新日期 |
| `tags` | 否 | 字符串列表 | 自由关键词 |
| `prerequisites` | 否 | 整数列表 | 前置题目编号 |
| `software` | 否 | 枚举列表 | 所用软件 / 工具 |
| `validation` | 否 | 枚举列表 | 验证方式, `published` 时必填 |
| `summary` | 否 | 字符串 | 摘要, `published` 时必填 |
| `references` | 否 | 字符串列表 | 文献 / 数据来源 |
| `note` | 否 | 字符串 | 备注 |

## 状态与产物的对应关系

| `status` | 目录里必须有什么 |
|---|---|
| `planned` | 只有 `meta.yml` 就行 |
| `in-progress` | 建议有 `statement.md` 或 `model.md`(缺失只警告) |
| `review` | `code/` 非空 + `paper/` 里有 `.tex` / `.md` / `.pdf` |
| `published` | 同上 + 写了 `summary` 和 `validation`; `results/` 建议非空 |
| `archived` | 不检查, 保留记录即可 |

改这些规则或加新枚举, 只动 `validate_meta.py` 顶部第 1 节和 `validate_artifacts()`, 不用碰校验逻辑。

## 测试用例

`tools/tests/fixtures/` 下是故意写坏的样例, 用来确认校验器真的能抓到错:

```bash
python tools/validate_meta.py --path tools/tests/fixtures/problems
python tools/validate_meta.py --path tools/tests/fixtures/single/001-id-mismatch
```

期望结果: 第一条命令报出的正是 `UNKNOWN_KEY` / `ENUM` / `SLUG_MISMATCH` / `PREREQ_MISSING` / `ARTIFACT` / `PREREQ_CYCLE` 这几类, 其余字段干净。

## 接到 CI(等仓库初始化之后)

```yaml
# .github/workflows/validate.yml
name: validate
on: [push, pull_request]
jobs:
  meta:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install -r requirements-dev.txt
      - run: python tools/validate_meta.py --strict
```
