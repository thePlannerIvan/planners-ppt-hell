# 6. 收敛为单一 PPT 路线并彻底退役历史包袱

- **Status**: accepted

`planners-ppt-hell` 彻底退役全部 Video 路线（含 `--route video`、`visual-plan.json` 5.0 适配与 `script_hash` 绑定）、旧版 `v1 fidelity` 模板锁层（含唯一残留旧包 `planner-simple-default`）、旧版 `bypage-production/1` JSON 导入口以及 pre-store 审阅状态机与旧反馈收件层，收敛为纯粹的单一 PPT 视觉工作台与单一 v2 `Template Pack` 格式。

## Considered Options

- **继续在 `planners-ppt-hell` 内维持 `slides`/`video` 双路线与 v1/v2 兼容壳**：需要长期维护约 1,500+ 行跨文件分叉代码与测试包袱，而上游 `video-idea-system` 已退役、`video-craft` v3 已切到 Remotion 4 与 `storyboard.json`，双路线并存持续制造死分支与状态校验回退（如 `review_current` 仍误检已退役的 `inspected`）。
- **收敛为单一 PPT 视觉工作台与单一 v2 模板包格式**：工作台默认交付持久化 SVG 且支持自定义画幅，即便未来视频偶发需要 PPT 衍生静页，直接消费 SVG 即可，无需在内部维护两套路线、两套校验与两代模板格式。

## Consequences

- 代码、文档、校验器与评测集全部单一真相源化，`validate_svg_layout.py` 不再切分双路线半套规则。
- `ppt_pipeline` 收束为 `check`、`review`、`export`、`template-select`、`template-review` 五个无状态核心入口，`export` 顺势扩展支持 `pptx`、`pdf`（Chromium 零字体替换导出）与 `both`；后台每次自动保存拉起无头浏览器重渲 PNG（`render_revision.py`）同步退役。
- `video-manager` 与 `video-craft` 文档中残留的 `--route video` 提及另案清理，本批次不跨界修改 `video-craft`。
