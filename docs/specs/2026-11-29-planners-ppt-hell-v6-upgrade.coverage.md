# 覆盖表：`2026-11-29-planners-ppt-hell-v6-upgrade.md`

规格的每一节都要有负责它的票。改动规格时同步更新本表；`_maintenance/check-spec-coverage.mjs` 会拿它与规格正文对账，缺一节即报错退出。

| 规格节 | 负责的票 |
|---|---|
| 文档引导、初始化与出口控制 | #01, #02, #09 |
| 关键路径、确定性防线与双格式导出 | #01, #03, #04 |
| 工作台底座稳定性与同步体验 | #05, #07 |
| `Selection`（选择）与轻量直改交互 | #06 |
| `Annotation`（批注）与右栏减噪 | #07 |
| 模板提取与复用体验 | #01, #08 |
| 1. 单一 PPT 路线与彻底退役清扫 | #01 |
| 2. 文档架构与 `writing-for-agents` 收口 | #09 |
| 3. 跨 Skill 接缝对齐（Planner's Desk v3 兼容演进） | #02, #05 |
| 4. Store 版本库、服务端 `inline_svg` 与关键路径升级 | #03 |
| 5. 确定性检查防线与双格式导出 | #04 |
| 6. 前端模块化架构（「共享底座 + 按面插拔控制器」）与六项引擎故障根治 | #05 |
| 7. 画布交互重构：`Selection`（选择）与 `Annotation`（批注） | #06, #07 |
| 8. 工作台版面、右栏减噪与模板两面体验 | #07, #08 |

## 不在实现范围

模板自带章节（Problem Statement / Solution / User Stories / Implementation Decisions / Testing Decisions / Out of Scope / Further Notes）由验收标准、`#09` 集成终验与整体规格边界承接，不单独挂票。
