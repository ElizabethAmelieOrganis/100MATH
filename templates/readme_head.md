# 100MATH

> 用 AI 辅助完成 **100 道数学建模问题**，范围覆盖 **传热学、流体力学与能源动力工程**。
> 每题包含问题重述、建模记录、可运行代码与论文，全部开源。

<!-- 本文件由 tools/build_readme.py 自动生成。请勿直接编辑；
     改动请修改 templates/readme_head.md、templates/readme_foot.md 或各题的 meta.yml。 -->

## 这是什么

这不是题解集。每道题的目录结构是固定的：

| 内容 | 文件 | 说明 |
|---|---|---|
| 声明 | `meta.yml` | 编号、学科、方法、状态，由校验器核对与磁盘产物是否一致 |
| 过程 | `statement.md` / `model.md` | 题面转写、假设、推导与适用性分析 |
| 产物 | `code/` / `results/` | 可重跑的求解代码与结果数据、图形 |
| 成文 | `paper/main.pdf` | 技术报告 |

一条贯穿全项目的原则：**声明必须与产物一致**。`status` 写"已发布"，就必须真的能找到论文和代码——
`tools/validate_meta.py` 会逐题核对这一点。

## 目录结构

```
100MATH/
├─ problems/            每题一个目录：三位编号-短横线名称
├─ templates/           meta.yml 模板、README 头尾模板
└─ tools/
   ├─ validate_meta.py  元数据校验器
   ├─ new_problem.py    新建题目骨架
   └─ build_readme.py   生成本文件的总表
```

## 快速开始

```bash
# 校验全部题目的 meta.yml（CI 会跑这个）
python tools/validate_meta.py

# 建一道新题
python tools/new_problem.py 7 pin-fin-natural-convection \
    --domain heat-transfer --methods pde,finite-volume

# 重新生成本文件
python tools/build_readme.py
```
