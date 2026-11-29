# 论文编译

源码是 XeLaTeX 文档（`ctexart`），需要能处理中文的 TeX 发行版。

```bash
xelatex main.tex
bibtex  main
xelatex main.tex
xelatex main.tex
```

第一次 `xelatex` 之后必须跑 `bibtex`，否则参考文献为空；再跑两遍以解析交叉引用。

## 依赖的 TeX 包

```
ctex  xeCJK  zhnumber  fontspec  caption  booktabs  float  geometry  hyperref  amsmath
```

TinyTeX 用户：

```bash
tlmgr install ctex xecjk zhnumber fontspec caption hyperref xcolor
```

## 图

正文引用的图来自上一级目录的 `../results/*.png`（由 `code/plot.py` 生成），
`\graphicspath` 已配好，无需复制。

## 产物

`main.pdf` 已随仓库提供（18 页）。其余 `.aux/.log/.bbl` 等为中间文件，已被
`.gitignore` 排除。
