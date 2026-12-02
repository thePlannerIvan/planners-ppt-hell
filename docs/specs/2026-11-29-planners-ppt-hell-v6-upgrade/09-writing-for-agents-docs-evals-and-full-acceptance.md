# 09: writing-for-agents 文档与评测收口 + 四接缝终验与真实样本目检

**What to build:** 按 `writing-for-agents` 准则完成 `planners-ppt-hell` 入口与参考文档重构及评测集刷新，执行全量四条测试接缝验收与全库治理门禁校验，使用真实样本生成一套新版工作台用 Chrome 打开供用户实测体验，并把本次耐久架构裁决沉淀进工作记忆收件箱。

**Blocked by:** #02: Bypage 接收门禁与 Planner's Desk v3 后端声明对齐, #04: 双向文案审计、高频视觉防线与 Chromium PDF 导出, #06: 画布 Selection（选择）交互、纯 Icon 浮动条与画布即时换图, #08: 模板双面升级：单屏卡片多选 template-select 与可批注 template-review

**Status:** done

- [x] 按 `writing-for-agents` 重构全部文档与评测集：
  - 重写 `SKILL.md` 的触发 `description`，前置「做 PPT」「幻灯片」「Deck」「模板提取」自然触发词并去除正文冗余；将按需导出（PPTX / PDF）移出主入口至按需读取契约文档，消除正文里的否定禁令句；
  - 消除主入口、页面制作、视觉工作台、项目契约、图形规则与转换规则之间对 Store 命令、`layout_id` 及 `<style>`/`:root`/`transform`/`<tspan>` 的重复描述，确保每条事实只有一个唯一主人；
  - 清理跨技能指针告警（明确标注属 `planners-bypage`），同步刷新 `evals` 行为用例覆盖新版能力并移除已退役场景。
- [x] 跑通全部 4 条测试接缝与全库门禁：全量 `unittest`（含浏览器端到端回归）、`template_library verify`、`planning-before-create-skill` 静态检查器零错误零告警，以及工作区全库 `validate_library` 检查。
- [x] 使用真实业务样本生成一套新版 `Workbench`，跑通 `check` 零硬错误并用 Chrome 打开工作台，交付用户实际试用并确认交互体感。
- [x] 将本次 v6 重构的关键架构裁决与边界写入 `00-chief-of-staff/inbox/`（暂不合并 `master` 或执行三端运行时同步与 GitHub 推送，待 Chrome 试用确认后统一发布）。
