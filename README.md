# adobe-ai-mcp 1.1.0 · Adobe Illustrator MCP

让 Claude / Codex / 任何支持 MCP 的 AI 助手，直接用 ExtendScript 在 Adobe Illustrator 里画矢量图。

**[下载 Windows ZIP](https://github.com/caishi490-pixel/adobe-ai-mcp/releases/download/v1.1.0/adobe-ai-mcp-1.1.0-windows.zip)** · [查看 v1.1.0 发布说明](https://github.com/caishi490-pixel/adobe-ai-mcp/releases/tag/v1.1.0)

- 画矩形、椭圆、多边形、星形、直线、任意 SVG 路径、文字
- 改样式（填充/描边/线宽/不透明度）、移动、缩放、旋转、删除
- 管理图层与多画板、编组和剪切蒙版、对齐分布、路径查找器
- 全局工艺色、专色、渐变、区域文字、段落与字符样式、转曲、图形样式和实时效果
- 打开 / 保存 / 关闭文档，导出 PNG / JPG / SVG / PDF / AI
- 随时预览当前或指定画板，排版工具可在同一次调用返回修改后的画面
- 兜底工具 `ai_run_script`：直接跑任意 ExtendScript

**零第三方依赖**：Python 标准库 + 系统自带的 Windows PowerShell。
不需要 pywin32，不需要 npm，不需要装 Illustrator 插件。

## 工作原理

```
AI 助手(Codex/Claude)
   │  MCP stdio（换行分隔 JSON-RPC）
   ▼
server.py（Python，30 个工具）
   │  写临时 .jsx → 持久 PowerShell 进程
   ▼
scripts/com_bridge.ps1
   │  COM 连接 Illustrator（GetActiveObject / CreateInstance）
   ▼
Adobe Illustrator → app.DoJavaScript(jsx) → 结果写回 → 解析 JSON
```

## 环境要求

- Windows 10 / 11（本工程在 Windows 11 + Illustrator 2026 + Python 3.14 实测通过）
- Adobe Illustrator 2020 或更新版本，已激活
- Python 3.8+（只用到标准库）

## 安装与配置

下载上方的 Windows ZIP 并解压到固定位置，也可以克隆仓库运行源码。保留目录结构，将下方示例替换为实际的 `server.py` 完整路径。已经配置了 `adobe_ai` 时，更新该条目的路径即可。重启客户端后，调用 `ai_status` 验证连接。

**Codex**（`~/.codex/config.toml`）：

```toml
[mcp_servers.adobe_ai]
command = "python"
args = ["C:/Users/you/adobe-ai-mcp/server.py"]
```

**Claude Code**：

```bash
claude mcp add adobe-ai -- python C:/Users/you/adobe-ai-mcp/server.py
```

**Claude Desktop**（`claude_desktop_config.json`）：

```json
{
  "mcpServers": {
    "adobe-ai": {
      "command": "python",
      "args": ["C:/Users/you/adobe-ai-mcp/server.py"]
    }
  }
}
```

重启客户端后，对 AI 说"画一张 800x600 的矩形海报"就能开工。

## 工具清单

| 工具 | 作用 |
| --- | --- |
| `ai_status` | 看 Illustrator 是否安装/运行、版本、打开的文档（不会启动它） |
| `ai_launch` | 启动 Illustrator（首次约 1 分钟） |
| `ai_new_document` | 新建文档/画板，可选单位 pt/px/mm/cm/in 和 RGB/CMYK |
| `ai_add_rect` | 矩形（支持圆角），(x, y)=左上角 |
| `ai_add_ellipse` | 椭圆/圆，(cx, cy)=圆心，rx/ry=半径 |
| `ai_add_polygon` | 正多边形，(cx, cy)=中心，radius=外接半径 |
| `ai_add_star` | 多角星，外半径/内半径/角数 |
| `ai_add_line` | 直线段 |
| `ai_add_path` | 用 SVG path 数据画可编辑路径（M/L/H/V/C/S/Q/T/A/Z，支持绝对和相对命令） |
| `ai_add_text` | 文字（字体名可在 `ai_list_fonts` 里查） |
| `ai_set_style` | 改填充/描边/线宽/不透明度（按名字或当前选中） |
| `ai_transform` | 平移/缩放/旋转 |
| `ai_delete` | 删除对象 |
| `ai_list_items` | 列出文档对象和图层 |
| `ai_list_fonts` | 查询可用字体（PostScript 名） |
| `ai_open` / `ai_save` / `ai_close_document` | 文档三件套 |
| `ai_export` | 导出 png / jpg / svg / pdf / ai，PNG/JPG 默认内嵌返回 |
| `ai_run_script` | 直接执行任意 ExtendScript 兜底 |
| `ai_layers` / `ai_groups` | 图层树、移动对象、编组和剪切蒙版 |
| `ai_arrange` / `ai_pathfinder` | 按可见外框对齐及等距分布。对闭合路径做联集、减去顶层、交集或排除 |
| `ai_artboards` | 列出、新建、切换、改名、调整尺寸和移除画板 |
| `ai_palette` | 全局工艺色、专色、线性或径向渐变 |
| `ai_text_format` | 定义及应用字符/段落样式，设字号字距行距、段间距和对齐，转曲 |
| `ai_appearance` | 应用或叠加图形样式，追加实时圆角或高斯模糊 |
| `ai_print` | 检查文档色彩模式、设叠印和栅格效果分辨率、列出 PDF 预设 |
| `ai_preview` | 直接返回指定或当前画板的 PNG，最长边默认 540 px |

## 坐标系与颜色

- 原点在**当前画板左上角**，x 向右，y **向下**，单位是点（pt，72pt = 1 英寸）。用 `ai_artboards` 激活另一画板后，坐标随之切换。
- mm/cm/in 只在 `ai_new_document` 里做换算；之后一律用 pt
- 颜色写法：`"#RRGGBB"` / `"none"` / `{"r":255,"g":0,"b":0}` / `{"c":0,"m":100,"y":100,"k":0}` / `{"gray":0.5}` / `{"swatch":"Meridian Pine","tint":80}` / `{"gradient":"Horizon"}`
- 给对象起 `name`，之后 `ai_set_style`、`ai_transform`、`ai_delete` 就能精准点名

## 使用示例（跟 AI 说）

> 新建一个 1200x750 的文档，浅米色背景，右上角画太阳，底部用路径画两座山，
> 中间写一行标题"你好"，然后导出 png 给我看。

AI 会依次调 `ai_new_document` → `ai_add_rect` → `ai_add_ellipse` → `ai_add_path` → `ai_add_text` → `ai_export`，
导出图直接出现在对话里。

## 示例作品

`examples/make_artwork.py` 全程走 MCP 协议画了一张复古日落海报（1200×750，53 个矢量对象），
产出 `artwork_retro_sunset.png`（2x）/ `.svg` / `.ai` 三件套；`tests/` 下两个烟测脚本分别验证桥接层与 MCP 协议全链路。

`python tests/test_layout.py --output <目录>` 会用 MCP 制作双画板品牌样张和 CMYK 校样，验证 Pathfinder、剪切蒙版、对齐分布及画板预览。流程中可把 `preview:true` 加到结构调整工具，同一条调用会回传画面。区域文字通过 `ai_add_text` 同时提供 `box_width` 和 `box_height` 创建。

Windows ZIP 内的 `examples/meridian/` 提供可编辑双画板源文件、两张 MCP 预览和单页 CMYK 校样。

![复古日落海报](examples/artwork_retro_sunset.png)

## 注意事项

- **冷启动**包括启动 Illustrator 或连接已有应用。后续请求复用 COM 连接。
- Illustrator 里如果有模态弹窗（未保存提示等），脚本会卡住，先处理弹窗
- 建议**串行调用**工具，避免多路 COM 挤在一起
- SVG 路径的 `A/a` 椭圆弧会拆成可编辑的三次贝塞尔曲线，每段最多跨 90°。例如 `M 10 50 A 40 25 0 0 1 90 50` 会画出一条半椭圆。
- **SVG 导出的坑**：Illustrator 的脚本化 SVG 导出会把当前文档关联为该 .svg 文件（文档名改变、关闭时不再提示保存）——这是 Illustrator 自身行为，工具会在返回里给出 warning；要保留可编辑工程，先 `ai_save` 存成 `.ai`
- `ai_export` 的 PNG/JPG 使用当前画板。PDF 可设 `pdf_preset`、`artboard_range`、`trim_marks`、`preserve_editability`。先保存可编辑 AI，PDF 的 Save As 会切换文档关联。
- Illustrator 2026 30.2.1 的脚本导出实测未应用自定义出血偏移。本工具提供裁切标记，带出血的交付应通过 Illustrator PDF 对话框核对。
- 外观支持图形样式的应用、叠加和指定实时效果。外观面板的任意属性逐层读取与重排由 Illustrator UI 处理。
- 字体要用 PostScript 名（如 `MicrosoftYaHei`、`SourceHanSansSC-Regular`），先 `ai_list_fonts` 查

## 许可证

MIT
