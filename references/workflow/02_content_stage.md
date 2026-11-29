# 内容输入与核查时机

## Bypage 成品

接收 Bypage、委派资料整理或恢复这条链路时，读取上游 `planners-bypage` Skill 的内容交接文档（content-handoff），复用同一 `project-memory.md`、权威 `source-index.json`、正式稿 `.planners/by-page.md`、事实核查 `fact-audit.json` 与图片清单 `by-page.assets.json` 的原路径；不在 PPT Hell 另造第二份权威索引或把本地派生稿冒充正式稿。

按上游交付形态选择初始化入口（已有项目继续原工作台，不重新初始化覆盖用户修改）：

- **现行 `planners-doc/2` 逐页稿（`<Project>/.planners/by-page.md`）**：
  ```bash
  python3 scripts/init_svg_project.py <project> --source "<Project>/.planners/by-page.md"
  ```
  脚本检测 `contract: planners-doc/2` + `doc: by-page` 文档头，按章节（`#`）、页（`##`）、`### 正文 / 口播 / 制作` 与页末 `>` 出处填充 `_internal/01_content/page_content.json`（标记 `copy_confirmed: true`），抽取正文/制作说明引用的本地图片进 `source_assets.json`，并调用 `planners-fact-check` 统一门禁校验 `fact-audit.json` 与 `by-page.assets.json` 的 SHA-256 绑定、存在性及阻塞裁决（任一失败或缺失资产即非零拦截）。

同时承接原项目记忆中的方法采用记录和已确认论证关系。出现新的表达组织问题时可按需调用 `planners-method-wiki`，只发展适用的画面或论证表达；方法查询不另建来源索引、不重复事实核查，也不重新决定策略。

## 事实核查的时机

上游有效 audit 只覆盖它实际绑定的 Bypage 原稿；没有内容变化时沿用，不重复建立 source index 或伪造一份已核查 PPT。
模型或用户改数字、主体、时间、单位、来源、关键限定或证据，先对照原索引回源，用 `planners-fact-check` 的现有契约核查受影响内容；保留结果与核查范围。压缩措辞也检查是否改变命题。缺来源明确报告，不把“未核查”写成“通过”。
新页面版本与输出快照保留变化事实；`content_delta` / `changed_needs_check` 不自动沿用原 audit 为改版背书。必要核查在把改版内容作为事实交付前完成；技术 `export` 不承担事实批准。

## 直接材料与内容展开

Bypage 是已有生产包的适配入口，不是使用本 Skill 的前置条件。用户提供材料、逐页稿或需求时，可先整理成 Markdown，再用 `--source` 初始化并填写 `page_content.json`。多源研究或需要完整来源审阅时可调用 Bypage；已有完整内容无需重跑上游。
直接整理也需实际阅读材料和图片，保留来源与未解决问题。没有上游审计就报告实际核查范围，不伪造生产包或审核通过。复杂内容不足以开始设计时，先完成必要的内容整理。

## 页面身份与图片

每页有稳定 `page_key`、`title`、`content`、`notes`、`source_assets`，可选 `mode` 为“讲”或“读”（默认读）。新页使用新 ID；现有工作台页序以 Store `order` 为准，不能只改底稿数组冒充已保存页序。
图片用途开局一次确认。源图须被页面使用或在 `unused_assets` 写明原因。

## 双向文案对表（`copy_audit.py`）

页面内容以当前确认稿为依据；新增表达需有内容来源或用户授权。`page_content.json` 是页面制作接口，不替代上游正式稿。`copy_audit.py` 对当前 SVG 的 `<text>` 与该页已确认 `title` + `content` 做**双向软核对**（不拿备注、制作说明或模板示例文字当作上屏授权）：

- **疑似新增（`COPY_NOT_IN_BASELINE`）**：合并 `tspan`、忽略换行与空格、剥离 Markdown 标记，单独归类短编号与箭头等结构文字后，列出 SVG 中未出现在确认稿的文字。
- **疑似遗漏/截断（`COPY_MISSING_FROM_SVG`）**：将确认页 `title` 与 `content` 按段落与语句切分并剥离 Markdown 标记后逐项核对 SVG 文本全集，列出被遗漏或大幅截断的关键句。
- **原地基线同步**：用户在工作台画布直接改字后，Store 的 `sync_human_copy` 按原文本在 `page_content.json` 原地替换对应段落与标题，不往末尾重复追加。

Bypage 适配器为页面写入 `copy_confirmed: true`，来源绑定沿用 manifest 既有 upstream；直接输入在完成逐页稿整理并确认后才标记 `copy_confirmed: true`（未整理或无该字段时返回 `unchecked`）。不要为了清除警告改写基准或伪造确认。`matched` 仅表示未发现额外增字或片段遗漏，不证明数字逻辑无误或图片内文字已核查。
