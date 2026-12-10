# Handify · 理工科手写体作业生成器与可视化工作台

将 Markdown / 纯文本（含 LaTeX 数学公式、表格与 SVG 简图）一键转换为高保真 **A4 本地手写体扫描件 / 实拍图（PNG / PDF / ZIP）** 的离线工具与可视化工作台。

> 100% 本地离线运行，无需上传任何作业文稿；内置手写字库与可视化 Web 工作台（支持浏览器模式及基于 `pywebview` 的独立桌面窗口模式）。

---

## 效果预览

| 纯白 A4 清晰扫描件 | 横线作业本（基线踩线） | 复杂理工科公式（矩阵/积分） | 局部选色批注 + 排版直调（v1.2） |
| :---: | :---: | :---: | :---: |
| ![纯白 A4 效果](examples/outputs/sample_markdown.png) | ![横线作业本效果](examples/outputs/sample_lined_snap.png) | ![复杂理工科公式效果](examples/outputs/sample_advanced_math.png) | ![多色批注与排版直调效果](examples/outputs/sample_rich_annotation.png) |

---

## 核心特性

1. **所见即所得可视化工作台（Handify Studio）与直观画布微调**
   - **选中文字自由变色与标注**：在编辑区选中任意文字，一键设为红笔 / 蓝笔 / 黑笔 / 绿笔 / 紫笔 / 自定义颜色，或添加手绘下划线、红色重点线、波浪线与局部字号放大（语法直白：`[red]...[/red]`、`[blue]...[/blue]`、`[u]...[/u]`、`[ru]...[/ru]`、`[wave]...[/wave]`）。
   - **画布框选与拖拽直调排版**：在右侧 A4 预览图上开启 **「✋ 框选调排版」**，支持点击单个元素或拖拉框选多个段落/公式/表格/插图，**直接鼠标拖拽移动位置（支持方向键微调）、拖动右下角手柄缩放表格/插图大小、悬浮栏一键改色/加下划线/定位源码**；所有微调原生作用于矢量渲染层，不破坏纸纹横线，导出 200 DPI PDF 完整保留。
   - **极速分页预览**：分页规划与光栅化彻底解耦，单页交互预览仅约 260~500 ms，内置 5 套一键风格预设。
2. **多源文稿导入与扫描件离线 OCR 识别**
   - 支持直接导入 **Markdown（`.md`）/ 纯文本（`.txt`）/ Word（`.docx`，含原生 OMML 公式、表格与内嵌图片）/ PDF（`.pdf`）/ 笔记拍照图片**。
   - **智能双路 PDF 解析**：电子版文字 PDF 自动通过 `pymupdf4llm` 转为结构化 Markdown；纯图像扫描版 PDF 与拍照笔记自动调用离线 **RapidOCR** 识别为可编辑文稿再用手写体重排。
   - 普通位图（`.png` / `.jpg` / `.webp`）支持一键去白底转为透明手绘黑笔线稿无缝融入纸面。
3. **面向理工科的复杂 LaTeX 数学排版**
   - 支持 `$...$`、`$$...$$` 及常见大模型输出的 `\(...\)`、`\[...\]`、`\begin{aligned}` 多行对齐公式。
   - 完整支持**分段函数 / 大括号方程组**（`\begin{cases}`）、**矩阵与行列式**（`\begin{bmatrix}` / `pmatrix` / `vmatrix` / `matrix`）、**积分 / 求和 / 连乘 / 极限上下限**（`\int_a^b`、`\sum_{i=1}^n`、`\lim_{x\to 0}`）及**自适应高度手绘大括号**（`\left( ... \right)` / `\left[ ... \right]` / `\left| ... \right|`）。
   - 递归上下标、手绘竖式分式（行内数学斜杠自动转竖式并智能保护物理单位）、手绘根号与顶标（`\dot` / `\ddot` / `\bar` / `\vec` / `\hat`）。
4. **多维真实手写引擎与个人高频真迹融合（V1.2）**
   - **打破字体机械感**：新增**单字非刚性弹性微形变**（同字不同形）、**笔尖粗细**（0.38mm ↔ 0.7mm）、**整体书写倾角**（左倾 ↔ 右倾行书）、独立可调的字号起伏 / 角度微抖 / 行基线波浪 / 笔压浓淡变化，以及可选**拟真划错涂改彩蛋**。
   - **个人高频真迹工坊**：一键下载 2 页 A4 采集表（覆盖 180 个高频汉字、数字、字母与符号），手写拍照上传自动透视拉正切图入库，高频字使用本人真迹、生僻字自动由 `Yozai` / `LXGWWenKai` 兜底融合。
   - **横线纸基线自动吸附** + 手绘直尺表格（超长表自动续页重复表头）+ SVG 矢量简图手绘重绘。

---

## 快速开始

### 1. 环境准备

建议使用 Python 3.10+：

```bash
git clone https://github.com/lzk723/Handify.git
cd Handify
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 启动可视化工作台（推荐）

- **Windows 一键启动**：直接双击根目录的 `launch_studio.bat`（自动打开浏览器）。
- **命令行启动**：

```bash
# 默认浏览器工作台模式（推荐，下载导出最顺畅）
python run_studio.py --mode browser

# 独立原生桌面窗口模式（基于 pywebview）
python run_studio.py --mode desktop

# 局域网共享模式（同 Wi-Fi 下手机/平板可直接访问）
python run_studio.py --host 0.0.0.0 --port 8765 --no-open
```

### 3. 命令行批量转换（CLI）

同样保留完整 CLI 入口，适合自动化或批量出图：

```bash
# 1. 将 Markdown / Word (.docx) / PDF (.pdf，扫描件自动离线 OCR) 转为手写图 + PDF
python src/handwrite_cli.py -i examples/inputs/sample_markdown.md -o output --paper blank --pdf
python src/handwrite_cli.py -i your_homework.docx -o output --paper lined --pdf
python src/handwrite_cli.py -i scanned_notes.pdf -o output --paper lined --pdf

# 2. 按二级标题 (## ) 逐题拆分导出（适合多题汇总作业）
python src/handwrite_cli.py -i your_homework.md -o output --split-h2 --pdf

# 3. 切换横线纸、桌面手机实拍质感与蓝黑钢笔墨水
python src/handwrite_cli.py -i examples/inputs/sample_markdown.md -o output_photo \
  --paper lined --style photo --ink blue_black --font yozai
```

---

## 目录结构

```text
Handify/
├── README.md                     # 项目说明文档
├── LICENSE                       # MIT 开源协议
├── requirements.txt              # Python 依赖清单
├── run_studio.py                 # 可视化工作台启动入口（browser / desktop）
├── launch_studio.bat             # Windows 双击一键启动脚本
├── src/
│   ├── handwrite_cli.py          # 通用命令行入口
│   └── handify/                  # 核心引擎模块化包
│       ├── config.py             # 全量可调参数 RenderConfig、色板与单块排版覆盖层
│       ├── custom_glyphs.py      # 个人高频真迹 A4 采集表生成、自动切图与真迹库加载
│       ├── fonts.py              # TrueType cmap 精确覆盖率检测与字体管理
│       ├── importers.py          # Word (.docx) + 电子/扫描 PDF（离线 RapidOCR）导入器
│       ├── parser.py             # Markdown + 复杂 LaTeX 编译器与 Token/Block 解析
│       ├── layout.py             # 递归度量与中文避头尾自动折行
│       ├── renderer.py           # 分页规划 + 逐字拟人微扰 + 表格/SVG 手绘管线
│       ├── paper.py              # 底纸生成 + 扫描件/扫描全能王/桌面实拍后处理
│       ├── exporter.py           # 高清 PNG / 合并 PDF / ZIP 导出
│       └── web/                  # FastAPI 后端与无构建单页工作台前端
│           ├── app.py
│           └── static/           # index.html / styles.css / app.js
├── assets/
│   └── fonts/                    # 内置开源手写字库（Yozai / LongCang / LXGWWenKai）
└── examples/
    ├── inputs/                   # 示例输入文稿
    └── outputs/                  # 效果验收样张
```

---

## 发展路线图

- [x] **V1.0 核心模块化重构与可视化工作台**：拆分核心引擎包、新增 FastAPI 本地 Web 工作台与 `pywebview` 桌面窗口启动、修复横线纸基线自动踩线、新增扫描全能王与桌面手机实拍质感预设。
- [x] **V1.1 复杂理工科公式与多格式输入**：新增矩阵（`bmatrix`/`pmatrix`/`vmatrix`）、分段函数/方程组（`cases`）、积分/求和/极限上下限与自适应大括号；支持直接导入 Word（`.docx` + 原生 OMML 公式）以及普通 PNG/JPG 图片自动去底转手绘黑笔线稿。
- [x] **V1.2 交互式画布直调、PDF 离线 OCR 与个人字迹精调**：新增选中文字多色/下划线局部标注、A4 画布框选与拖拽位移/缩放直调排版、电子/扫描版 PDF 与拍照笔记离线 OCR 识别、单字弹性微形变与多维笔锋参数、以及个人 180 高频真迹采集表与混合字库融合。
- [ ] **V1.3 进阶增强**：支持扫描件数学公式专项识别（LaTeX OCR）、手写页眉页脚模板（姓名/学号/日期/页码）、多页面批量拖拽跨页微调。

---

## 开源协议与字库致谢

- 本项目源码采用 [MIT License](LICENSE) 开源。
- 内置字体文件位于 `assets/fonts/`，均遵循 **SIL Open Font License 1.1**，致谢各位开源字体作者：
  - [Yozai Font（悠哉字体）](https://github.com/lxgw/yozai-font)
  - [LXGW WenKai（霞鹜文楷）](https://github.com/lxgw/LxgwWenKai)
  - [Long Cang（龙藏体）](https://fonts.google.com/specimen/Long+Cang)
