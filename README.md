# Planner's PPT Hell

[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-2563eb)](LICENSE)
[![Skill](https://img.shields.io/badge/Codex%20%2F%20Claude-Skill-111827)](SKILL.md)

**先把每一页做成人眼看得见、能按图挑刺的清晰 SVG，在工作台实时排布共创，并按需一键导出真正可编辑的 PowerPoint（`.pptx`）或零字体替换高清 PDF（`.pdf`）。**

> 作者：阿祖不看 TVC（小红书同名）· [demyth.info](https://demyth.info) · [Lawyif@163.com](mailto:Lawyif@163.com)

---

## 一句话看懂：它的核心路径与生态卡位

很多 AI 生成的 PPT 之所以“不能交稿”，是因为字体叠车、盒子只是死截图、改一个字得全套重生成。**Planner's PPT Hell** 反过来：所有页面先以高可控 SVG 写成，经确定性排版与双向文案审计自检后，直接在**可视化 SVG 视觉工作台（Workbench）**共创排布与局部修改，最后按需冻结快照输出原生可编辑 `.pptx` 或矢量 `.pdf`：

```text
输入（planners-bypage 逐页包 / 直接资料 / 已有 PPTX·PDF 模板）：
  → 挑模板或现场提取模板 → AI 设计每页 SVG → 技术防线 + 看图自查
  → 打开工作台：画布直选多选 / 纯 Icon 改字换图 / 空间批注返修 / 拖拽排序
  → 按需外发导出：原生可编辑 PowerPoint（final_deck.pptx + 演讲者备注）或高清矢量 PDF（final_deck.pdf）
```

*(注：只需要写逐页文案先不急着排版，请用 [`planners-bypage`](https://github.com/thePlannerIvan/planners-bypage)。)*

---

## 开箱自带：3 套旗舰模板库 + “直接从现有 PPT / PDF 提取模板”

你既不用从零凑样式，也不必被死板的几套默认模板绑死：

### 1. 内置 3 套开箱视觉模板（统一 v2 双层 `Theme` + `Layouts`）

| 模板包名称 | 视觉风格与适合场景 |
| --- | --- |
| `agency-social-proposal` | **整合营销与社媒种草提案**：高对比杂志编辑感 + 实战种草卡片与排期表 |
| `consulting-product-strategy` | **商业分析与产品战略报告**：深空蓝黑冷峻数据秩序 + KPI 仪表带、2×2 象限与四阶传导 |
| `dark-titanium-cockpit` | **瑞士先锋排印与暗钛金驾驶舱**：强字阶对比、极细发丝网格与单点高对比破局色 |

### 2. 从任意旧 PPTX / PDF 提取专属品牌模板

手上有客户 VI 手册或过往优秀提案 `.pptx` / `.pdf`？可直接提取配色、字体规范、底壳与可复用版式家族——在**单屏卡片网格（`template-select`）**中一屏勾选想要的骨架家族，再在**可画布批注的模板审阅页（`template-review`）**逐版式审阅入库，随后在工作台一键切换复用。

### 3. 可直改、可批注、可回溯的 SVG 视觉工作台

在工作台里你可以随时：
- **画布选择与轻量直改（`Selection`）**：单击或空白拖框多选元素，拖拽吸附或方向键精调位置，纯 Icon 浮动条一键调字号、加粗、换模板色、原地多行改字、**即时画布换图与裁满/完整切换 + 四角等比缩放**，支持 `Cmd/Ctrl+Z` 撤销重做；
- **空间批注（`Annotation`）**：在画布任意区域连续划框提修改意见、点击编号针原地编辑，或在意见框旁 `📎` 附参考图发给 AI；
- **换模板与版式 / 看历史版本**：整套切换模板或单页指定参考版式，随时切入带时间戳的可读历史版本对比或恢复；
- **按需外发导出**：点击导出生成冻结快照，保证“网页里点选的版本”就是输出的 `.pptx` 或零字体替换 `.pdf`。

*(如果改了某页的核心事实或数据结论，Skill 会按需请 [`planners-fact-check`](https://github.com/thePlannerIvan/planners-fact-check) 复查那一页；仅调整排版时直接快速重渲染。)*

---

## 什么时候选我 vs 选别的 Skill

| 你现在手里有什么 | 用哪个 Skill | 原因 |
| --- | --- | --- |
| 文档零散、还没定好每页该写什么故事和数字依据 | 先用 [`planners-bypage`](https://github.com/thePlannerIvan/planners-bypage) | 先写出经得起审计的逐页文案与配图，再来做版面 |
| 内容或结构已有思路，现在要做 SVG 页面、套/提模板、导出可编辑 `.pptx` / `.pdf` | **本 Skill (`planners-ppt-hell`)** | 负责视觉呈现、工作台共创与可编辑 PPTX / 矢量 PDF 导出 |
| 静态画面做完了（或手头是实拍视频片段），要剪口播、加动效、出词级字幕、合成最终视频 | 交给 [`video-craft`](https://github.com/thePlannerIvan/video-craft) | 本 Skill 聚焦单一 PPT 路线，不制作视频时间轴动画或音频剪辑 |

---

## 快速开始与安装

### 1. DSH 用户（推荐）

通过 [Planners Form](https://github.com/thePlannerIvan/planners-form) 在 DSH 设置里勾选 `planners-ppt-hell` 一键安装。

### 2. Codex / Claude Code 用户

```bash
npx skills add https://github.com/thePlannerIvan/planners-ppt-hell --skill planners-ppt-hell
```

或克隆到本地 Skill 目录：

```bash
git clone https://github.com/thePlannerIvan/planners-ppt-hell.git ~/.codex/skills/planners-ppt-hell
# 或
git clone https://github.com/thePlannerIvan/planners-ppt-hell.git ~/.claude/skills/planners-ppt-hell
```

### 3. 安装 Python 渲染依赖

```bash
pip install -r scripts/requirements.txt   # python-pptx / lxml / Pillow / playwright / PyMuPDF
playwright install chromium             # 用于 PNG 预览渲染与零字体替换矢量 PDF 导出
```

### 4. 直接这样调用

**做 PPT：**

```text
使用 $planners-ppt-hell 读取这个逐页内容包（或这批项目资料），先用 consulting-product-strategy 模板做出前两页打开工作台让我看。
```

**提取旧 PPT 模板：**

```text
使用 $planners-ppt-hell 从这份客户参考.pptx 里提取一套可复用模板包，打开网页让我勾选需要的版式。
```

**按需导出：**

```text
把工作台当前确认的版本导出为可编辑 PPTX 和高清 PDF。
```

### 真实运行时依赖

- **核心环境**：Python 3（见 `scripts/requirements.txt` + Playwright Chromium）与 Node.js 20+（审阅宿主）。
- **代码级自动加载底座**（缺了会自动拉取至 `~/.planners-modules/`）：[`planners-review-core`](https://github.com/thePlannerIvan/planners-review-core)（看图审阅台）、按需校验使用的 [`planners-source-index`](https://github.com/thePlannerIvan/planners-source-index) 与 [`planners-fact-check`](https://github.com/thePlannerIvan/planners-fact-check)。（**不依赖 `planners-report-kit`**。）
- **按需协同的同行 Skill**（环境中存在时自动参考）：[`slide-copy`](https://github.com/thePlannerIvan/slide-copy)（微调页面文案）、[`planners-method-wiki`](https://github.com/thePlannerIvan/planners-method-wiki)（补充论证关系）。

---

<details>
<summary>开发者说明：环境变量、输出目录规范、模板校验闸门与单测（普通用户可忽略）</summary>

### 公共模组解析与离线开关

适配器（`scripts/lib/planners_modules.py`）按顺序查找本地公共模组：
`$PLANNERS_MODULES_HOME` → `<skills-root>` → `02-skills-library/<分类>` → 用户级目录（`$PLANNERS_MODULES_INSTALL_DIR` → `$PLANNERS_MODULES_HOME` → `~/.planners-modules/`）。设 `PLANNERS_NO_AUTO_INSTALL=1` 可在 CI/离线环境禁用自动克隆。

### 导出目录与版本存储

- 工作台采用 `store checkout → 编辑 candidate → save` 与版本冲突保护（声明 `review-backend.json`）；`_internal/02_svg_source` 仅为可重建兼容视图。
- 固定版本导出产物位于 `_internal/06_ppt_output/<snapshot_id>/`，根目录 `final_deck.pptx` / `final_deck.pdf` 为最近成功输出的兼容副本。

### 验证与模板库完整性闸门

**在 Skill 根目录运行**（修改过 `assets/template_library/` 后发布前必跑 `verify`）：

```bash
python3 scripts/template/template_library.py verify
PPT_BROWSER_TESTS=1 PPT_WORKBENCH_BROWSER_TESTS=1 python3 -m unittest discover -s scripts/test -p 'test_*.py'
```

### 目录结构

```text
planners-ppt-hell/
├── SKILL.md
├── GLOSSARY.md              # 领域统一术语表
├── review-backend.json      # Planner's Desk v3 后端声明名片
├── agents/openai.yaml
├── assets/
│   ├── review/              # 模块化审阅工作台底座与控制器源码（shell / core / slides / template）
│   └── template_library/    # 3 套内置 v2 模板包
├── docs/adr/                # 关键架构决策记录（ADR-0001..0007）
├── evals/
├── examples/minimal_deck/
├── references/              # 架构契约、领域排版规则与工作流文档
└── scripts/                 # Store、几何校验、样式内联、SVG→PPTX/PDF 导出与模板工具
```

</details>

---

## 品牌边界、开源协议与商业合作

- **许可协议**：以 [AGPL-3.0-only](LICENSE) 发布，可商业使用，修改版或通过网络提供的服务须公开源码。
- **署名边界**：源码与审阅工作台保留作者标识；默认**不得**把 Planner's PPT Hell、作者或站点信息写入客户最终 `.pptx`、导出 PDF/SVG 或 PNG。修改或衍生规范见 [TRADEMARK.md](TRADEMARK.md)，归属声明见 [NOTICE](NOTICE)。
- **商业支持**：企业定制品牌模板包、私有部署、工作流定制或闭源授权，请联系 `Lawyif@163.com` 或访问 [demyth.info](https://demyth.info)，详见 [COMMERCIAL.md](COMMERCIAL.md)。

## 相关项目

- [Planners Bypage](https://github.com/thePlannerIvan/planners-bypage) —— 上游多源资料整理、逐页文案与配图包
