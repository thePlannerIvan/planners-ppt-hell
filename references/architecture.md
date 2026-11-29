# 职责与接口

本 Skill 将内容与视觉参考制作成可持续编辑的 SVG 视觉工作台（`Workbench`），按需冻结快照导出可编辑 PPTX 或矢量 PDF。

## 唯一主人

| 决定 | 唯一主人与接口 | 调用方的职责 |
|---|---|---|
| 内容、来源、分页与叙事 | 当前内容稿；Bypage（`planners-doc/2`）接入由 `init_svg_project.py` 调用 `planners-fact-check` 门禁校验 `fact-audit.json` 与 `by-page.assets.json`，见 [内容接收](workflow/02_content_stage.md) | 页面设计保留事实与身份；需要拆页或改写时更新内容并保留变化，不为套样张删证据 |
| 文案表达 | `slide-copy`（按需调用） | 采用适合该页任务的表达，不从文案规范继承固定构图 |
| 项目用途与视觉选择 | `design_direction.md`；机器画幅保存在 `page_manifest.json.canvas`，由 `canvas_frame.py` 解释 | 记录所选视觉来源和项目调整；方向文档引用机器画幅，不维护第二份数值 |
| 模板的定义与复用范围 | [模板契约](contracts/template_package.md)（统一 v2 `Template Pack`：`Theme` + `Layouts`） | 提取流程据此生产，页面设计据此使用，不各自重定义模板 |
| 视觉身份 | 所选模板（`Template Pack`）；共享数值在 `tokens.css`，`SPEC.md` 解释用途，样张表达实际效果 | 项目选择引用它；页面设计按内容重组；临时参考不必先制成模板包 |
| 当前页面的构图 | 页面设计，见 [制作](workflow/04_svg_stage.md)；[页面构图力学](domain/page_composition.md) 供层级、双密度与原型判断 | 内容、模板及技术能力是输入；原语坐标属于该原语，不自动成为全局坐标 |
| SVG 规则、样式展开与技术检查 | [SVG 规则](domain/svg_rules.md)；`scripts/lib/svg_style_inline.py`（唯一样式内联实现）；`validate_svg_layout.py` 执行技术检查 | 校验器、转换器、工作台 `inline_svg` 与 PDF 导出共用内联与几何实现 |
| 图片槽位与源图比例测量 | `image_diagnostics.py`；校验器共用 | 只报告预计裁切/填充和测量限制，页面设计结合实际图判断 |
| 双向页面文案对表 | `copy_audit.py` 读取 `page_content.json` 与既有来源绑定 | 双向检测新增文字与遗漏/截断段落；不另造权威稿，未确认明确 `unchecked` |
| 页面集合、页序、版本、保护、资产与快照 | `workbench_store.py`（`review-backend.json` 声明 `review-backend/1` / `svg-workbench/1`）；`get` 返回服务端展开 `inline_svg`，`apply_edits` 支持多行 `<tspan>` 与 `kind: "image"` 即时换图，`sync_human_copy` 原地同步基线；见 [项目契约](contracts/project_contract.md) | 浏览器、模型与导出共用同一 Store 接口；位图预览统一在 `check` 阶段按需渲染缓存 |
| 无状态编排与双格式导出 | `ppt_pipeline.py` 五个子命令：`check`、`review`、`export`（`--format pptx\|pdf\|both`）、`template-select`、`template-review`；`project_state.review_current` 判定新鲜度 | 导出只读冻结快照；Chromium PDF 与 PPTX 转换均消费快照内确定性资产 |
| 审阅前端模块化构建 | `scripts/lib/review_html_builder.py` 装配 `assets/review/`（`shell.html`、`ui-base.css`、`workbench.css`、`icons.js`、`js/core/`、`js/slides/`、`js/template/`）；`generate_review_html.template_fingerprint()` 纳入全部源码模块哈希 | 构建自包含单文件 HTML 适配 DSH 不透明源 iframe 与本地宿主，共享底座与空间批注 |
| 模板包校验、确认与入库 | `template_library.py`、`generate_template_select_html.py`（单屏卡片网格）、`generate_template_review_html.py`（复用底座空间批注） | 普通制作不承担入库流程；入库批准绑定当前包 |
| 模板版式目录、脚手架与索引 | `template/layout_catalog.py`、`template/scaffold_template_pack.py`、`template/layout_index.py`（只读） | 画廊不复制第二份版式清单，执行归页面设计；版式是参考不是锁层 |

## 单一主线与数据流

材料或逐页稿 → 内容适配与门禁 → 视觉参考/模板选择 → `Store` 候选制作与 `check` 自检 → 打开并交付 `Workbench`（按需冻结快照导出 PPTX / PDF）。

`SKILL.md` 负责导航与触发边界，不复制底层参数或重复契约；核心领域词表见 [GLOSSARY.md](../GLOSSARY.md)，关键架构裁决见 [docs/adr/](../docs/adr/)。

## 工程门禁与候选验证

- **模板库完整性闸门**（修改 `assets/template_library/` 后必跑）：`python3 scripts/template/template_library.py verify`
- **全量测试（4 条接缝覆盖）**：在 Skill 根运行 `PPT_BROWSER_TESTS=1 PPT_WORKBENCH_BROWSER_TESTS=1 python3 -m unittest discover -s scripts/test -p 'test_*.py'`，完整结果以本轮实测为准。
- **静态结构检查**：`python3 /Users/ivan/.gemini/config/skills/planning-before-create-skill/scripts/lint_skill.py .`（需零错误、零 `REVIEW:` 告警）。
