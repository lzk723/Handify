# Handify · 理工科手写体作业生成器与可视化工作台

将 Markdown / 纯文本（含 LaTeX 数学公式、表格与 SVG 简图）一键转换为高保真 **A4 本地手写体扫描件 / 实拍图（PNG / PDF / ZIP）** 的离线工具与可视化工作台。

> 100% 本地离线运行，无需上传任何作业文稿；内置手写字库与可视化 Web 工作台（支持浏览器模式及基于 `pywebview` 的独立桌面窗口模式）。

---

## 效果预览

| 纯白 A4 清晰扫描件（默认 Yozai 纯黑） | 横线作业本（基线自动踩线 + 竖式分式） | 高等数学复杂公式（矩阵 / 方程组 / 积分） |
| :---: | :---: | :---: |
| ![纯白 A4 效果](examples/outputs/sample_markdown.png) | ![横线作业本效果](examples/outputs/sample_lined_snap.png) | ![复杂理工科公式效果](examples/outputs/sample_advanced_math.png) |

---

## 核心特性

1. **所见即所得可视化工作台（Handify Studio）**
   - 三栏现代工作台：左侧 Markdown / 公式编辑（支持拖拽 `.md` / `.txt` 与上传 `.svg` 附图）、中间 A4 画布实时缩放翻页预览、右侧全量参数滑块即时调节。
   - **极速分页预览**：将布局分页与像素光栅化彻底解耦，编辑/调参仅重绘当前查看页（约 0.5 秒/页），同时与最终 200 DPI 导出保持 100% 一致的分页结果。
   - 内置 5 套一键风格预设：**纯白清晰扫描 / 横线作业本 / 扫描全能王风 / 桌面手机实拍 / 蓝黑钢笔笔记**。
2. **面向理工科的复杂 LaTeX 数学排版**
   - 支持 `$...$`、`$$...$$` 及常见大模型输出的 `\(...\)`、`\[...\]`、`\begin{aligned}` 多行对齐公式。
   - 完整支持**分段函数 / 大括号方程组**（`\begin{cases}`）、**矩阵与行列式**（`\begin{bmatrix}` / `pmatrix` / `vmatrix` / `matrix`）、**积分 / 求和 / 连乘 / 极限上下限**（`\int_a^b`、`\sum_{i=1}^n`、`\lim_{x\to 0}`）及**自适应高度手绘大括号**（`\left( ... \right)` / `\left[ ... \right]` / `\left| ... \right|`）。
   - 递归上下标（`_{...}` / `^{...}`）、**手绘竖式分式**（`\frac` 及行内数学斜杠分数自动转竖式，同时智能保护 `km/h`、`m/s^2`、`kN/m`、`g CO₂/km` 等物理单位）、**手绘根号**（`\sqrt{...}`）与顶标符号（`\dot`、`\ddot`、`\bar`、`\vec`、`\hat`）。
3. **Word 文档导入与普通图片转手绘线稿**
   - 支持直接导入 **`.docx`（Word 作业）**，自动解析标题、列表、原生表格、**Word 原生 OMML 数学公式**及内嵌插图。
   - 支持插入普通位图（`.png` / `.jpg` / `.webp` / `.bmp`），内置**自适应去白底手绘黑笔线稿提取算法**，让曲线图、电路图、受力示意图无缝融入白纸、横线纸与方格纸（无丑陋白框），亦可切换为灰度扫描融合模式。
4. **高拟真手写物理管线**
   - 基于 TrueType `cmap` 表逐字检测覆盖率，主字体默认采用 **`Yozai`（悠哉手写体）**，生僻字/特殊符号自动无感降级到 **`LXGWWenKai`（霞鹜文楷）**；支持把自定义 `.ttf/.otf` 直接放进 `assets/fonts/` 即插即用。
   - 逐字图块独立仿射微扰（字号、宽高比、微倾角、基线起伏）+ 纸浆纤维底纸 + 扫描仪/扫描全能王/台灯实拍物理光影后处理。
   - **横线纸基线自动吸附**：横线纸模式下正文严格踩在横线上，高分式/根号自动跨两行排布不压字。
5. **手绘表格与 SVG 简图**
   - Markdown 表格自动重绘为直尺黑笔表格（带轻微交角出头，超长表自动续页并重复表头）。
   - 支持将内嵌 `.svg` 示意图重绘为手绘微抖线稿与手写体标注。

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
# 1. 将单个 Markdown 或 Word (.docx) 转为纯白 A4 纯黑手写图 + 合并 PDF
python src/handwrite_cli.py -i examples/inputs/sample_markdown.md -o output --paper blank --pdf
python src/handwrite_cli.py -i your_homework.docx -o output --paper lined --pdf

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
│       ├── config.py             # 全量可调参数 RenderConfig 与路径/色板常量
│       ├── fonts.py              # TrueType cmap 精确覆盖率检测与字体管理
│       ├── importers.py          # Word (.docx) 解析、OMML 公式转 LaTeX 与嵌入图提取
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
- [ ] **V1.2 个人专属字迹融合**：字形微弹性形变打破同字同骨架规律；提供高频 200~300 字真迹采集模板，生成“个人高频真迹 + 开源字库兜底”的混合字库渲染。

---

## 开源协议与字库致谢

- 本项目源码采用 [MIT License](LICENSE) 开源。
- 内置字体文件位于 `assets/fonts/`，均遵循 **SIL Open Font License 1.1**，致谢各位开源字体作者：
  - [Yozai Font（悠哉字体）](https://github.com/lxgw/yozai-font)
  - [LXGW WenKai（霞鹜文楷）](https://github.com/lxgw/LxgwWenKai)
  - [Long Cang（龙藏体）](https://fonts.google.com/specimen/Long+Cang)
