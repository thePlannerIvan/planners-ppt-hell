# 项目与版本契约

`_internal/00_project/page_manifest.json` 保留 `version: "5.0"` 与 `route: "slides"`。底稿在 `_internal/01_content/page_content.json`，共同方向在同目录 `design_direction.md`。`page_key` 稳定，不随页序变化。

## 存储与命令接口（Store）

Store 位于 `_internal/06_workbench`；`_internal/06_ppt_output` 为按需导出的独立输出目录。根目录 `review-backend.json` 声明 Planner's Desk v3 后端名片（`contract: "review-backend/1"`、`backend_id: "svg-workbench/1"`、`entry: "scripts/workbench_store.py"`、`model_only_routes`）。

- **模型侧入口（`workbench_store.py --root <project>`）**：
  - **参数化子命令（推荐，自动生成幂等 `operation_id` 并按需补齐 `base_revision`）**：`state`、`get`、`checkout`、`save`、`add-page`、`delete-page`、`resolve`（具体参数见 `<subcmd> --help`）。
  - **JSON stdin 管道（完整兼容）**：`--command-json` 接收 JSON 命令对象（含 `order`、`task` 等），同次重试须复用同一 `operation_id`。
- **读取与服务端 `inline_svg`**：`ensure(root)` 首次导入兼容 SVG，之后核对外部改写；`state` 返回 `order`、`pages[key].revision`、`pages[key].layout_id` 与 pending `tasks[id]`；`get` 返回原始 `svg`、`notes`、`protected`、`history`，以及经唯一样式内联引擎（`scripts/lib/svg_style_inline.py`）展开 `<style>`/`:root` 并隔离页面 ID 的 `inline_svg`——前端初始加载、热同步与历史预览一律消费 `inline_svg`，原始不可变版本快照保留未展开源码供下次 `checkout` 使用。
- **页面集合与修改**：`add-page`（`add_page`）与 `delete-page`（`delete_page`）是页面集合的唯一写入口；`add-page` 以候选 SVG 创建首个 revision，`delete-page` 从当前 `order` 移除但保留 revision 历史（不可删除唯一页面）。`save` 须附 `author="model"`、`candidate` 与 `base_revision`。
- **画布直改原语（`apply_edits`）**：支持文本节点与图片节点编辑——多行文本按行数组更新 `<tspan>` 结构（增行克隆末行坐标与递增 `dy`，减行截断多余节点）；图片直改使用 `kind: "image"`、`asset_rel`（严格校验位于当前项目上传/素材目录且为合法图片格式）与 `preserve_aspect_ratio`（`xMidYMid slice | xMidYMid meet`），保存时自动经 `freeze_assets` 冻结进版本资产。用户画布改字后，`sync_human_copy` 按原文本在 `page_content.json` 原地精确替换对应段落（及匹配的标题），不往末尾重复追加。
- **版式与任务字段（`layout_id` / `template_id`）**：模型 `save` / `add-page` 可带 `layout_id` 写入页面记录并随 `get`/`state` 返回；浏览器人工保存（`--browser`）不写入 `layout_id`。工作台提交的任务可带 `template_id`（整套模板）与逐页 `layout_id`；只有 `template_id`、无页面目标的任务合法，`resolve` 时 `results` 传空对象 `{}`。
- **变更回执（`changes`）与不可变快照**：`save` 回执包含 `changes`（元素增删改 ID/数量、图片和文本变化 ID、`notes`/`protected` 变化、序列化字节差、`no_change`）。图片按冻结内容哈希识别；`no_change` 仅提醒，表示未产生有效改动。版本 SVG 与资产保存后不可重写；兼容 `_internal/02_svg_source` 仅为可重建视图，直接修改会被检测而不静默视为模型新版本。
- **保护与任务生命周期**：用户人工修改守卫（`guards`，含文字与 `x`/`y`/`transform` 几何）与任务在同一 `head` 持久化。仅浏览器提交的批注任务才可声明 `rewrite_elements` 改写授权范围。`resolve` 绑定真实结果 `revision` 映射与处理 `note`，不代表用户批准。模型收件只读取 pending task；resolved task 留存历史区而不重入新任务。

## 派生证据与新鲜度

PNG 预览与 `validate_svg_layout.py` 检查结果绑定页面版本（位图预览统一在 `check` 阶段按需渲染并缓存，浏览器自动保存不触发后台无头渲染）；旧证据不能代表新版本，渲染失败不取消已保存的 SVG，也不把旧预览冒充当前画面。

`project_state.review_current` 仅依据页面 `versions`、`order`、`png_hashes`、`source_sha256` 与工作台入口 HTML 哈希判定新鲜度（不再检查已退役的看图打卡记录）。

## 模板

模板与页面是不同主体。模板包统一采用 v2 `Template Pack`（`Theme` + `Layouts`）结构，见 [模板包契约](template_package.md)。模板入库批准绑定当前 HTML、`review_id`、`template_version` 与包文件哈希；重新提炼或修改包后旧批准失效。

## 选定版本输出

仅当用户在工作台点击导出（唤醒携带 `snapshot.path`）或明确指示导出 `.pptx` / `.pdf` / 冻结快照时执行：

1. **命令入口**：
   ```bash
   python3 scripts/orchestrate/ppt_pipeline.py <project> export [--snapshot <snapshot.json绝对路径>] [--format pptx|pdf|both]
   ```
   - 网页导出会先保存末次输入并提交冻结快照，宿主唤醒携带确切 `snapshot.path`，导出必须原样消费该路径（不可丢弃路径重取 live 页面）；未指定 `--snapshot` 时才冻结当前 Store 状态生成新快照，指定无效路径直接报错。
   - `--format` 默认为 `pptx`；`pdf` 使用同一冻结快照内的全部页面 SVG 经 `svg_style_inline.py` 展开内联，交无头 Chromium 按画幅精确尺寸零边距打印为矢量 PDF（零字体替换走样）；`both` 同时输出两种格式。
2. **快照与校验契约**：`snapshot(root, purpose='slides')` 冻结 SVG、资产、notes、变更摘要与项目画幅 `canvas`，导出只读快照内资源，不依赖 live 目录或后来变化的画幅。未处理反馈不阻塞导出；`validate_svg_layout.py` 技术硬错误仍阻塞输出。
3. **产物路径与复核边界**：实际输出、`speaker_notes.json` 与 `conversion.json` 隔离写入 `_internal/06_ppt_output/<snapshot_id>/`（`export.json` 记录的 `output_path` / `pdf_output_path` 为权威证据，同快照加锁并复用已验证产物）；项目根目录 `final_deck.pptx` / `final_deck.pdf` 为最近成功输出的兼容副本。当前快照未冻结 live 模板目录与 `design_direction.md`，导出记录 `template_verification=intrinsic_svg_only`，严禁拿后来变化的模板替旧快照背书；导出后 `Workbench` 继续保持可编辑，不写永久完成态。

## 项目画幅

机器画幅由 `page_manifest.json.canvas` 保存（`width`、`height`，正整数 SVG 像素）；初始化用 `--width` / `--height`，旧项目缺省沿用 `1920×1080`。解析归 `canvas_frame.py`。快照冻结 `canvas`，选定快照的检查与导出只消费快照画幅；已有 SVG 改画幅需提交新版本。
