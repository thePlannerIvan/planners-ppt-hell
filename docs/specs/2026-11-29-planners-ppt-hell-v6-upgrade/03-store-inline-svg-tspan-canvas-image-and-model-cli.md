# 03: Store 关键路径升级（服务端 inline_svg、多行 tspan、画布换图、基线替换与模型 CLI）

**What to build:** 加固 `Store` 作为页面修订与人机共编唯一真相源的核心能力：读取页面时由服务端直接返回同源展开的 `inline_svg`，支持多行 `<tspan>` 安全增减行与画布直接换图并冻结资产，修复用户改字后的文案基线原地替换同步，并为模型日常写回提供参数化便捷 CLI 子命令。

**Blocked by:** #01: 单一 PPT 路线收敛与历史包袱退役清扫

**Status:** done

- [x] `Store` 的页面读取（`get`）在继续保持不可变 `Revision` 原始 SVG（保留 `<style>` 与 `:root` 变量）的同时，新增返回经唯一 Python 样式内联引擎展开、移除 `<style>` 并完成页面级 ID 前缀隔离的 `inline_svg` 字段。
- [x] 升级 `apply_edits` 的多行文本编辑逻辑：按行数组更新 `<tspan>` 节点，行数增加时克隆末行 `<tspan>` 并继承坐标与递增 `dy` 行距，行数减少时安全截断多余节点，彻底避免退化为扁平换行导致单行溢出。
- [x] 扩展 `apply_edits` 支持 `kind: "image"` 的浏览器即时换图与显示模式操作：
  ```json
  {
    "element_id": "<svg_image_workbench_id>",
    "kind": "image",
    "asset_rel": "<project_uploaded_image_relative_path>",
    "preserve_aspect_ratio": "xMidYMid slice | xMidYMid meet"
  }
  ```
  严格校验 `asset_rel` 位于当前项目上传或素材目录之内且为合法图片格式，更新引用与 `preserveAspectRatio` 后自动经资产冻结流程固化进新 `Revision` 并同步页面记录。
- [x] 修复 `sync_human_copy`：用户在工作台直接改字保存后，按原文本在页面底稿正文中精准原地匹配替换（匹配对应标题时同步更新页标题），不再往正文末尾盲目追加导致基线膨胀。
- [x] 在保留 `--command-json` 管道接口全兼容的基础上，为 `Store` CLI 增设参数化模型子命令（`state`、`get`、`checkout`、`save`、`add-page`、`delete-page`、`resolve`），自动生成稳定 `operation_id` 并按需补齐 `base_revision`。
- [x] Seam 1 Store 契约测试全部通过：覆盖服务端 `inline_svg` 展开、多行 `<tspan>` 增减行、画布直接换图与越界路径拦截、人改文案原地替换，以及参数化 CLI 与 `--command-json` 行为等价。
