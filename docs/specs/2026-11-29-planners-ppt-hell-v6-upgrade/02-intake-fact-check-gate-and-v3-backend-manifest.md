# 02: Bypage 接收门禁与 Planner's Desk v3 后端声明对齐

**What to build:** 对齐 Planner's Desk v3 底座收敛约定，为本 Skill 补齐声明式后端名片（同时保持既有 Store CLI 入口零破坏兼容），将 `planners-doc/2` 逐页稿接收校验统一交由 `planners-fact-check` 唯一交付门禁并校验随附图片清单，同时清除初始化输出中诱导模型提前导出可编辑 PPTX 的暗示。

**Blocked by:** #01: 单一 PPT 路线收敛与历史包袱退役清扫

**Status:** done

- [x] 在 Skill 根目录新增符合 Planner's Desk v3 约定的 `review-backend/1` 声明式后端清单：
  ```json
  {
    "contract": "review-backend/1",
    "backend_id": "svg-workbench/1",
    "runner": "python3",
    "args": ["--command-json", "--browser"],
    "model_only_routes": ["save_model", "add_page", "delete_page", "checkout", "resolve"],
    "max_input_bytes": 16777216
  }
  ```
  并完整保留现有 Store CLI 入口路径与 `--command-json --browser` 传输契约，确保在公共审阅底座尚未切换发现机制前零中断兼容。
- [x] 项目初始化接入 `planners-doc/2` 逐页稿时，移除手工编写的半套事实核查解析，改为调用 `planners-fact-check` 的唯一交付门禁进行核验，并强制校验随附图片资产清单与来源索引的哈希绑定完整性。
- [x] 清除项目初始化标准输出中把可编辑 PPTX 列为默认交付物的暗示文案，仅在用户向交付物中列出可视化 `Workbench` 入口。
- [x] Seam 1 接收契约红绿测试全部通过：故意注入未解决 `confirmed` / `no_source`、哈希失配或损坏的图片资产清单时初始化非零拦截；合法逐页稿与直接材料初始化通过且输出符合预期。
