# 页面制作与候选提交

读 `page_content.json`、共同方向、所选视觉样张与模板/主题定义，以及当前页用户修改和待办任务。模板是当前页的设计起点，按内容任务选用或重组；需要改分页或证据时回到内容决定，不为套原语静默删改。
画幅由 `canvas_frame.py` 管理；SVG 特性与防线见 [SVG 规则](../domain/svg_rules.md)，导出规则见 [转换规则](../domain/svg_to_ppt_rules.md)，存储与字段契约以 [项目契约](../contracts/project_contract.md) 为唯一权威。
通用阅读层级、双密度调度与拓扑原型见 [页面构图力学](../domain/page_composition.md)，共享视觉数值来自主题，原语坐标是示例实现。

## Checkout → 修改 → Save

日常操作推荐使用 `workbench_store.py` 参数化子命令（自动生成幂等 `operation_id` 并按需补齐 `base_revision`，亦兼容 `--command-json` stdin 批处理，参数详情见 `<subcmd> --help`）：

```bash
python3 scripts/workbench_store.py --root <project> state
python3 scripts/workbench_store.py --root <project> get --page alpha
python3 scripts/workbench_store.py --root <project> checkout --page alpha
# 编辑返回的 candidate 文件后保存：
python3 scripts/workbench_store.py --root <project> save --page alpha --file <candidate路径> --notes "<本次notes>" [--layout-id <版式ID>] [--task-id <任务ID>]
```

- **路径与基准**：`checkout` 返回的 `candidate` 已将图片 `href` 定位到固定资产；新资产放项目内并使用相对 `candidate` 可解析的路径。首次空页 `base_revision` 为 `null`，写入完整 SVG 后保存。
- **回执与守卫**：核对回执 `ok`、`revision` 与 `changes`（`no_change` 提醒表示未产生有效变动，不可据此声称完成）。同一任务多次迭代时，首次保存后重新 `checkout` 最新版即可，最终 `resolve` 绑定最新结果版本。冲突不覆盖当前页，保留候选重新 `checkout`；候选遗漏 `protected` 用户直改（含文字与 `x`/`y`/`transform` 位置）会被拦下，须拿到工作台反馈里的显式 `rewrite_elements` 授权才能改写。
- **禁止绕过存储**：`_internal/02_svg_source` 仅为可重建兼容视图，不手写它，也不手写 `head`、`revision`、保护记录或任务完成戳。

## 按版式请求改页

工作台提交的待办任务可能带 `template_id` 与页面 `layout_id`，先通过 `workbench_store.py --root <project> state` 读出 pending `tasks`：

1. `template_id` 与当前模板不同：运行 `python3 scripts/template/template_library.py apply <project> --template-id <id>`（整套换模板只换视觉语言，不自动重排已有页）。
2. 查看指定版式：`python3 scripts/template/layout_index.py <模板包>` 找到 `primitive`（或直接看 `_internal/00_project/template_pack/primitives/<layout_id>.svg` 与缩略图）。**版式是参考起点**：按它组织该页，内容冲突时优先保住主张与证据，在 `notes` 或回执里说明偏离。
3. `checkout` → 编辑候选 → `save --layout-id <layout_id>` → `resolve`（覆盖目标页 `revision`；纯换模板任务传空 `--results '{}'`）。不为套骨架删证据、改分页或搬用样张占位字。

## 用生成器重建整页

当整页由脚本从零生成时，新 SVG 会丢失用户画布直改，触发 `human_edits_lost` 拦截。回执返回的 `elements` 与 `guards` 是精确保留配方：

1. 生成新 SVG；
2. 对 `guards` 中每个 `data-workbench-id` 在原位保留对应 `text`、`attributes`（含坐标）或遵守 `deleted: true` 删除标记；
3. 再次 `save` 校验通过即保留了人类决定。不要用手写授权绕过守卫。

## 换图与路径

先用 `image_diagnostics.py` 测量当前页图片 ID、槽位、源图尺寸与比例，再 `checkout` 按稳定元素 ID 换图（源图保存后冻结为内容哈希，不依赖原文件名长期不变）：

| 路径形态 | 基准与用途 |
|---|---|
| `source/extra/…` 或 `source/assets/…` | 项目素材位置；写入 `href` 前转为相对 `candidate` 文件的路径 |
| `candidate` 中 `../revisions/…/assets/…` | `checkout` 返回的固定资产引用，按 `candidate` 所在目录解析 |
| `revision` 中 `assets/…` | `save` 冻结后的版本资产，按该 `revision` 的 SVG 目录解析 |

`validate_svg_layout.py` 共用 `image_diagnostics.py` 计算本地矩形与源图比例，不推断画面主体；`slice` 可见面积、`meet` 填充率仅作提醒，以实际看图为准。

## Check → 看图 → 打开工作台

```bash
python3 scripts/orchestrate/ppt_pipeline.py <project> check --pages alpha omega --summary
python3 scripts/orchestrate/ppt_pipeline.py <project> review [--surface-only]
```

- `--pages` 用空格分隔，省略即检查全页。`--summary` 按需渲染缓存 PNG 预览（位于 `_internal/03_png_preview/pages/<page_key>.png`）并返回技术校验、缓存标记与双向文案对表状态；完整报告在 `_internal/04_validation/`。`COPY_UNCHECKED` 不是通过，`COPY_NOT_IN_BASELINE` 与 `COPY_MISSING_FROM_SVG` 均需核对确认。
- 运行 `check` 后**直接打开逐页 PNG 大图**，对照所选模板 `SPEC.md` 与 [页面构图力学](../domain/page_composition.md) 检查层级、断行、留白密度与图片裁切；发现问题立即修候选重跑。
- 待办任务处理完后执行 `resolve` 绑定结果 `revision` 与具体 `note`，随后运行 `review`（有侧栏插件时加 `--surface-only`）打开并交付 `Workbench` 即完成本轮工作（见 [工作台反馈](07_visual_review.md)）。仅在用户显式要求或工作台点击导出唤醒时，才按 [项目契约](../contracts/project_contract.md#选定版本输出) 执行导出。

## 页序与增删页收尾

新增页用 `workbench_store.py --root <project> add-page --page <key> --file <candidate> --title <标题> [--before <key>] [--layout-id <id>]`；删除页用 `delete-page --page <key>`（保留历史 `revision`，不可删除唯一页面）；调整页序可通过 `--command-json` 提交 `order`（携带完整页列表与 `base_order`）。所有待办任务完成后执行 `resolve`：

```bash
python3 scripts/workbench_store.py --root <project> resolve --task-id <原任务ID> --result alpha=<结果revision> --note "<实际完成的修改>"
```
