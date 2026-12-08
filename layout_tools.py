"""MCP schemas for document layout, production and preview tools."""

from pathlib import Path


SCRIPT = Path(__file__).with_name("layout.jsx").read_text(encoding="utf-8")
PREVIEW_MAX_BYTES = 375_000
TEXT = {"type": "string", "minLength": 1}
BOOL = {"type": "boolean"}
NUMBER = {"type": "number"}
COLOR = {"anyOf": [{"type": "string"}, {"type": "object"}]}
ITEMS = {"type": "array", "items": TEXT, "minItems": 1, "maxItems": 50}
BOARD = {"type": ["string", "integer"], "description": "画板名称或从 1 开始的编号，默认当前画板。"}
MAX_SIDE = {"type": "integer", "minimum": 160, "maximum": 900, "default": 540}


def choices(*values):
    return {"type": "string", "enum": list(values)}


def definition(name, description, properties, required=(), *, edit_preview=True):
    if edit_preview:
        properties = {**properties, "preview": {
            "type": "boolean", "description": "同一次调用修改后返回当前画板 PNG。",
        }}
    return {
        "name": name, "description": description,
        "inputSchema": {"type": "object", "properties": properties, "required": list(required)},
    }


TOOLS = [
    definition(
        "ai_layers",
        "列图层树、创建图层/子图层、改名、设可见性及锁定、激活或移动对象到图层。"
        "除 list 外需要 name。create 可用 parent 指定上级，move 需要 items。",
        {"action": choices("list", "create", "update", "activate", "move"),
         "name": TEXT, "parent": TEXT, "new_name": TEXT, "visible": BOOL, "locked": BOOL, "items": ITEMS},
        ("action",),
    ),
    definition(
        "ai_groups",
        "同一容器内的对象编组、解组、制作或释放剪切蒙版。items 从前到后排列。"
        "clip 的 mask 指向独立闭合路径，items 只放被遮罩对象。name 是新组或要操作的现有组。",
        {"action": choices("group", "ungroup", "clip", "release_clip"), "name": TEXT, "items": ITEMS, "mask": TEXT},
        ("action", "name"),
    ),
    definition(
        "ai_arrange",
        "按可见边界对齐或沿轴等间距分布。selection 相对所选对象外包围框，artboard 相对当前画板。"
        "分布需要至少三个命名对象。",
        {"action": choices("left", "center", "right", "top", "middle", "bottom",
                           "distribute_horizontal", "distribute_vertical"),
         "items": ITEMS, "relative_to": choices("selection", "artboard")},
        ("action", "items"),
    ),
    definition(
        "ai_pathfinder",
        "对同一容器内的闭合路径做联集、减去顶层、交集或排除，返回展开后的命名结果组。"
        "items 从前到后排列，subtract 从最后一项减去前面的项。replace 默认 true，成功后移除输入。",
        {"action": choices("unite", "subtract", "intersect", "exclude"),
         "name": TEXT, "items": ITEMS, "replace": BOOL},
        ("action", "name", "items"),
    ),
    definition(
        "ai_artboards",
        "列出、添加、激活、改名、改尺寸或移除画板。添加会在最右侧建立并激活画板。"
        "尺寸为 pt，更新或移除画板边界不移动已有图稿。",
        {"action": choices("list", "add", "activate", "update", "remove"), "board": BOARD,
         "name": TEXT, "width": NUMBER, "height": NUMBER},
        ("action",),
    ),
    definition(
        "ai_palette",
        "列色板/渐变，创建或更新全局工艺色/专色，或新建线性/径向渐变。"
        "全局色和专色必须匹配文档色彩模式。{swatch:名称,tint:百分比} 或 {gradient:名称} 可用于填色。",
        {"action": choices("list", "global", "spot", "gradient"), "name": TEXT, "color": COLOR,
         "kind": choices("linear", "radial"),
         "stops": {"type": "array", "minItems": 2, "maxItems": 24,
                   "items": {"type": "object", "required": ["position", "color"],
                             "properties": {"position": NUMBER, "color": COLOR, "opacity": NUMBER}}}},
        ("action",),
    ),
    definition(
        "ai_text_format",
        "定义、列出并应用字符/段落样式，设置字体、字号、行距、字距、段间距、对齐，或转曲。"
        "font 用 PostScript 名。keep_text=true 时保留可编辑原文并隐藏。",
        {"action": choices("list_styles", "define_character", "define_paragraph", "format", "outline"), "name": TEXT,
         "character_style": TEXT, "paragraph_style": TEXT, "font": TEXT, "size": NUMBER,
         "leading": NUMBER, "tracking": NUMBER, "space_after": NUMBER,
         "align": choices("left", "center", "right", "justify"), "color": COLOR, "keep_text": BOOL},
        ("action",),
    ),
    definition(
        "ai_appearance",
        "列出、应用或叠加文档图形样式，或追加实时圆角/高斯模糊效果。radius 单位 pt。",
        {"action": choices("list", "apply", "merge", "effect"), "items": ITEMS, "style": TEXT,
         "effect": choices("round_corners", "gaussian_blur"), "radius": NUMBER},
        ("action",),
    ),
    definition(
        "ai_print",
        "查看 RGB/CMYK 模式与 PDF 预设，设置栅格效果分辨率或路径填充/描边叠印。"
        "PDF 预设、画板范围和裁切标记由 ai_export 设置。",
        {"action": choices("inspect", "overprint", "raster"), "items": ITEMS, "fill": BOOL, "stroke": BOOL, "dpi": NUMBER},
        ("action",),
    ),
    definition(
        "ai_preview",
        "立即返回当前或指定画板的缩略 PNG，供模型检查文字、位置和比例。"
        "最长边默认 540 px，恢复原活动画板，不改变文件关联。",
        {"board": BOARD, "max_side": MAX_SIDE}, edit_preview=False,
    ),
]
SCHEMAS = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
