# SVG 画面的技术规则（SVG Rules v6.0）

模型负责画面判断；本文件是通用 SVG 语法规范与自动化技术防线（`validate_svg_layout.py`）的唯一权威文档。可编辑 PPTX 转换器与 PDF 导出的专属规则见 [转换规则](svg_to_ppt_rules.md)。

---

## 1. 画幅与检查

项目画幅保存在 `page_manifest.json.canvas`，由 `canvas_frame.py` 读取和解释；旧项目缺省为 `1920×1080`。SVG 根尺寸与 `viewBox` 使用同一画幅，检查与冻结输出读取同一选择。模板原语使用自己的示例坐标，放入项目时按画幅适配。本文件不规定页眉、横幅、配色或留白。

## 2. 基础表达、`<style>` / `:root`、`<tspan>` 与 `transform`

- **核心图元**：使用 `rect`、`line`、`circle`、`ellipse`、`polygon`、`polyline`、`path`、`text`、`image`、`linearGradient`、`radialGradient` 及结构化的 `g`。
- **原生支持 `<style>` 与 `:root` `var(--...)` 设计令牌**：
  - 页内支持 `<style>` 块与 `:root { --token: value; }` CSS 变量，以及 `.class` / `#id` / `tag` 规则。
  - 样式展开只有一份实现：`scripts/lib/svg_style_inline.py`。`workbench_store.py`（`get` 输出 `inline_svg`）、`validate_svg_layout.py`、`native_svg_to_ppt.py` 及 `ppt_pipeline.py`（PDF 导出）共同调用它，确保编辑、校验、工作台预览与导出渲染完全同源。
  - 页面引用未在 `:root` 定义的 `var(--...)`（即使写了 fallback），仍会被 `UNDEFINED_CSS_VAR` 拦截。
- **文本与多行 `<tspan>`**：
  - 多行段落优先使用带正值 `dy` 的 `<tspan x="..." dy="...">`（或每行独立 `<text>`）；工作台原地换行编辑与 PPTX 转换器均识别该结构并按行安全增减节点。
  - 同行内局部变色或加粗使用无 `dy`（或 `dy="0"`）的内联 `<tspan>`。
- **轴对齐 `transform`**：
  - `<g>` 及叶子节点（`rect`、`text`、`path`、`circle`、`ellipse`、`line`、`polygon`、`polyline`、`image`）均支持轴对齐 `transform="translate(tx, ty) scale(sx, sy)"`，校验器与转换器共用同一矩阵累乘模型。

---

## 3. 图片与可剥离占位层规范

```xml
<!-- 贴入真实图片时 -->
<image href="../00_project/source/assets/asset_001.png"
       x="104" y="276" width="472" height="380"
       data-asset-key="evidence" preserveAspectRatio="xMidYMid slice"/>

<!-- 尚未贴入真图、仅作占位提示时，必须包在可剥离组中 -->
<g data-slot="image-placeholder" class="slot-hint-removable">
  <rect x="104" y="276" width="472" height="380" rx="12" fill="#F1F5F9" stroke="#CBD5E1" stroke-dasharray="6 4"/>
  <text x="340" y="466" text-anchor="middle" font-size="16" fill="#64748B">[产品实拍图槽位 472×380]</text>
</g>
```

- 必须引用项目内真实存在的图片文件；完整显示用 `xMidYMid meet`，裁切铺满用 `xMidYMid slice`，**严禁使用 `none` 非等比拉伸**（会被 `IMAGE_STRETCHED` 拦截）。
- **卫生铁律**：一旦贴入真实 `<image>`，必须移除对应的 `<g data-slot="image-placeholder" class="slot-hint-removable">`，严禁在真照片底下残留占位文字。

---

## 4. 自动化检查防线（`validate_svg_layout.py` v6.0）

`validate_svg_layout.py` 与 `native_svg_to_ppt.py` **共用坐标变换、`<style>` 展开与多行 `<tspan dy>` 文本框估算模型**，在 `check` 与 `export` 阶段自动拦截以下缺陷：

1. **`LINE_CROSSES_TEXT`（error，分割线与手绘下划线切字拦截）**：
   - 检测水平/垂直 `<line>` 或细长分割线 `<rect>` 是否横穿 `<text>`（含多行 `<tspan dy>`）包围盒内部，**并专门识别紧贴或穿插 `<text>` 底缘/基线区的手绘强调下划线**。禁止用独立 `<line>` 或细 `<rect>` 手估坐标画下划线（易切字），请改用字重、底色标牌或 `<tspan>` 高亮；分割线须走在留白通道内。
2. **`LOW_CONTRAST_YELLOW_ON_LIGHT`（warning，亮底淡黄低对比预警）**：
   - 当 `<text>`、细长色条 `<rect>` 或细描边图形位于高亮度背景底板（`bg luma > 0.78`）之上且前景色属于高亮度淡黄系时发出预警，提示改用深色前景或垫深色底牌。
3. **`TEXT_OVERFLOWS_CONTAINER`（warning，含 `PingFang SC` +10% 实测宽度校准）**：
   - 估算 `<text>` 在胶囊标签或卡片 `<rect>` 内的可用宽度；对主字体为 `PingFang SC` / 苹方等中文混排的字符宽度乘以 `1.10` 实测宽系数，防止本地估算未超而渲染后贴边或越界溢出。
4. **`EMOJI_IN_SLIDE_TEXT`（error，禁用系统 Emoji）**：
   - 拦截 `<text>` 中混入的系统位图 Emoji，图标统一用原生 SVG 几何图形或等宽数字编号替代。
5. **`TEXT_OVERLAP` / `OUT_OF_BOUNDS` / `TEXT_OUT_OF_BOUNDS`（error，文字重叠与出画布拦截）**：
   - 精确计入叶子节点 `transform`、`dominant-baseline` 与多行 `<tspan dy>` 高度，拦截同层文字互相踩踏或元素超出当前画布。
6. **图片与样式完整性（`MISSING_IMAGE` / `IMAGE_STRETCHED` / `UNDEFINED_CSS_VAR` / `INVALID_FONT_WEIGHT`）**：
   - 拦截缺失图片、拉伸变形、未定义 CSS 变量与非法字重属性。

> **技术报告零报错 ≠ 页面已经好看**。检查后查看当前页面 PNG，按 [页面构图力学](page_composition.md) 记录实际发现。
