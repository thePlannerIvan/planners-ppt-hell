# 转可编辑 PPT 与 PDF 导出的专属约束（SVG-to-PPT Rules v6.0）

本文件说明 `native_svg_to_ppt.py` 的 PPTX 转换约束及外发导出校验要求。`<style>`/`:root` 变量、`<tspan dy>` 多行结构与轴对齐 `transform` 等通用规则见 [SVG 规则](svg_rules.md)，版式力学见 [页面构图力学](page_composition.md)。

---

## 1. 物理尺寸与字号换算

- **默认标尺示例**：`1920 × 1080 px` 对应 `13.333 × 7.5 in` 时：
  - **1 SVG px = 0.5 pt**（`FONT_SCALE = 0.5`）
  - `44px = 22pt`（主标题）｜`28px = 14pt`（卡片主标题）｜`20px = 10pt`（正文）｜`14px = 7pt`（辅助标签/图注）
字号技术下限由检查器按页面 `mode` 执行；实际阅读效果由看图判断，不以最低可转换字号作为设计推荐。

控制器使用 `--auto-size --match-aspect`，画幅由冻结 SVG 推导；具体主题采用其当前 `SPEC.md` / `tokens.css`。

---

## 2. PPTX 转换器专属能力与字体硬约束

`font-family` 的**第一位必须是具体字体名**（如 `'PingFang SC'`）。CSS 通用族（`system-ui`、`-apple-system`、`sans-serif`、`serif`、`monospace`）不是具体字体名，写进 PPT 的 `typeface` 只会被 PowerPoint／LibreOffice 替换走样；转换器遇到通用族或空值会**直接判转换失败并点名元素**。

在 [SVG 规则](svg_rules.md) 定义的 `<style>`/`:root`、`<tspan dy>` 与 `transform` 基础之上，转换器另提供以下 PowerPoint 原生映射（复杂组合以转换报告与实际渲染为准）：

1. **原生虚线与 `1px` 细分割线**：`<line>`、`<rect>`、`<path>`、`<circle>` 上的 `stroke-dasharray` 自动映射为 PowerPoint 原生 `ROUND_DOT` / `DASH` / `LONG_DASH`；`width="1"` 或 `height="1"` 的 `<rect>` 细分割线（`≥ 0.2px`）保留为原生无边框填充色条。
2. **文字透明度、`rgba()`、`letter-spacing` 与垂直基线**：`<text>` 与祖先 `<g>` 的 `opacity` / `fill-opacity` 及 `rgba()` 写入 DrawingML `<a:alpha>`；`letter-spacing` 乘以 `FONT_SCALE` 写入 `<a:rPr spc>`；`dominant-baseline` 自动补偿文本框 Y 偏移；胶囊与多行文本框内置宽度余量。
3. **`<linearGradient>` / `<radialGradient>` 原生渐变**：`<defs>` 中的线性/径向渐变直接生成 PowerPoint 原生 `<a:gradFill>` XML（含色标位置、颜色、透明度与角度）。

---

## 3. 转换器明确禁用的特性（会被 `validate_svg_layout.py` 拦截）

- **禁用标签**：`foreignObject`、`filter`（`feDropShadow`、`feGaussianBlur` 等，阴影靠浅色底差或底层偏移 `<rect>` 表达）、`use`、`marker`（箭头一律用显式 `<polygon>` 或 `<path>` 绘制）、`mask`、`animate`、`animateTransform`。
- **禁用属性**：`textLength`、`lengthAdjust`、`marker-start`、`marker-mid`、`marker-end`。
- **禁用非轴对齐几何变形**：禁止在容器 `<g>`、`<rect>`、`<path>` 上使用 `rotate()`、`skewX()`、`skewY()` 或含旋转分量的 `matrix()`（单个 `<text transform="rotate(...)">` 支持旋转角映射）。
- **禁用系统 Emoji**：`<text>` 内严禁出现位图 Emoji（`EMOJI_IN_SLIDE_TEXT`）。

---

## 4. 胶囊与容器防溢出写法建议

结合检查器的 `PingFang SC` `+10%` 实测字宽校准，设计胶囊标签（Pill Badge）与窄指标卡时应遵循：
- 胶囊 `<rect>` 宽度按 **`中文字符数 × 字号 × 1.10 + 英文字符数 × 字号 × 0.62 + 左右内边距 32px`** 预算；
- 胶囊内文字优先使用 `text-anchor="middle"` 并将 `x` 设为胶囊中心点 `rect_x + rect_width / 2`。

---

## 5. 双格式导出（PPTX / PDF）与输出复核

- `ppt_pipeline.py <project> export [--snapshot <snapshot.json>] [--format pptx|pdf|both]` 消费冻结快照（契约细节见 [项目契约](../contracts/project_contract.md#选定版本输出)），逐页运行 `validate_svg_layout.py`，error 阻断输出：
  - `--format pptx`（默认）：调用 `native_svg_to_ppt.py` 输出原生可编辑 `.pptx`、`speaker_notes.json` 与 `conversion.json`。
  - `--format pdf`：复用快照内全部页面 SVG 与 `svg_style_inline.py` 展开内联，经无头 Chromium 按画幅精确尺寸零边距打印为 100% 矢量 PDF（零字体替换走样）。
  - `--format both`：同时产出可编辑 PPTX 与矢量 PDF。
- 导出后应按需使用实际可用的渲染工具核对文字换行、层级与图片裁切，未实际渲染时如实报告未复核；`template_verification=intrinsic_svg_only` 记录当前模板核验边界。
