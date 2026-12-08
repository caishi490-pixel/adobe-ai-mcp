"""Illustrator MCP integration test and editable two-artboard layout example.

Run with Python on a computer with Illustrator installed. Output is temporary
unless --output points to a directory for the two previews, AI and press PDF.
"""

import argparse
import base64
import json
from pathlib import Path
import statistics
import struct
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.make_artwork import Mcp


def cmyk(c, m, y, k):
    return dict(c=c, m=m, y=y, k=k)


PAPER = cmyk(3, 5, 12, 0)
INK = cmyk(86, 48, 64, 68)
MUTED = cmyk(55, 33, 46, 32)
TEAL = cmyk(82, 36, 58, 42)
CORAL = cmyk(0, 64, 67, 3)
WHITE = cmyk(0, 0, 0, 0)


def test_pathfinder(call):
    doc, _ = call("ai_new_document", width=280, height=160)
    areas = {"unite": 9600, "subtract": 3600, "intersect": 2400, "exclude": 7200}
    try:
        for operation, area in areas.items():
            first, second = operation + "-top", operation + "-base"
            call("ai_add_rect", name=first, x=80, y=40, width=100, height=60)
            call("ai_add_rect", name=second, x=20, y=40, width=100, height=60)
            call("ai_pathfinder", action=operation, items=[first, second], name=operation)
            readback, _ = call("ai_run_script", code="""
function areaOf(item) {
  if (item.typename === "PathItem") { return item.area; }
  var children = item.typename === "CompoundPathItem" ? item.pathItems : item.pageItems;
  var area = 0;
  for (var i = 0; i < children.length; i++) {
    if (children[i].parent === item) { area += areaOf(children[i]); }
  }
  return area;
}
return Math.abs(areaOf(__AMI.itemByName(%s)));
""" % json.dumps(operation))
            assert abs(readback["result"] - area) < 1, (operation, readback)
        call("ai_add_path", name="Disjoint A", d="M10 10 L70 10 L10 70 Z")
        call("ai_add_path", name="Disjoint B", d="M100 100 L100 45 L45 100 Z")
        try:
            call("ai_pathfinder", action="intersect", items=["Disjoint A", "Disjoint B"], name="Empty result")
        except RuntimeError as error:
            assert "原对象已保留" in str(error), str(error)
        else:
            raise AssertionError("Disjoint intersection should have no printable geometry.")
        call("ai_layers", action="create", name="Layer regression")
        call("ai_layers", action="create", name="Nested regression", parent="Layer regression")
        call("ai_layers", action="move", name="Nested regression", items=["Disjoint A", "Disjoint B"])
        call("ai_groups", action="group", name="Inner regression", items=["Disjoint A", "Disjoint B"])
        call("ai_groups", action="group", name="Outer regression", items=["Inner regression"])
        call("ai_groups", action="ungroup", name="Inner regression")
        items, _ = call("ai_list_items")
        remaining = {row["name"]: row.get("group") for row in items["items"]}
        assert remaining["Disjoint A"] == remaining["Disjoint B"] == "Outer regression"
        assert "Empty result" not in remaining and "Inner regression" not in remaining
    finally:
        call("ai_close_document", name=doc["document"])


def export_preview(call, output, name, filename):
    elapsed = []
    for _ in range(3):
        start = time.perf_counter()
        result, image = call("ai_preview", board=name)
        elapsed.append(time.perf_counter() - start)
    assert result["preview"]["artboard"] == name
    assert len(image) == result["preview"]["bytes"]
    assert image[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", image[16:24])
    assert max(width, height) == 540 and width > height, (width, height)
    (output / filename).write_bytes(image)
    return statistics.median(elapsed)


def build_proof(client, output):
    artifacts = ("meridian.ai", "meridian-press.pdf", "meridian-cover.png", "meridian-press.png")
    existing = [name for name in artifacts if (output / name).exists()]
    if existing:
        raise FileExistsError("Choose an empty output directory. Existing files: " + ", ".join(existing))

    def call(tool, **args):
        text, imgs = client.call(tool, **args)
        image = base64.b64decode(imgs[0]["data"]) if imgs else None
        return json.loads(text), image

    def rect(name, x, y, w, h, fill, **extra):
        return call("ai_add_rect", name=name, x=x, y=y, width=w, height=h, fill=fill, **extra)

    def label(name, content, x, y, size, color=INK, bold=False, **extra):
        result, _ = call("ai_add_text", name=name, text=content, x=x, y=y, size=size, color=color,
                         font="Arial-BoldMT" if bold else "ArialMT", **extra)
        assert not result["warning"], result
        return result

    test_pathfinder(call)
    doc, _ = call("ai_new_document", width=880, height=520, color_mode="CMYK")
    filename = "meridian.ai"
    try:
        call("ai_artboards", action="update", name="01 Cover")
        for name in ("Paper", "Typography", "Artwork", "Proof notes"):
            call("ai_layers", action="create", name=name)
        call("ai_layers", action="create", name="Landscape", parent="Artwork")
        tree, _ = call("ai_layers", action="list")
        assert any(child["name"] == "Landscape" for layer in tree["layers"] for child in layer["children"])
        spot, _ = call("ai_palette", action="global", name="Meridian Pine", color=TEAL)
        assert spot["model"] == "ColorModel.PROCESS"
        call("ai_palette", action="spot", name="Meridian Ember", color=CORAL)
        call("ai_palette", action="gradient", name="Horizon", stops=[
            {"position": 0, "color": cmyk(8, 20, 62, 0)},
            {"position": 56, "color": cmyk(0, 48, 59, 0)},
            {"position": 100, "color": cmyk(16, 67, 64, 11)},
        ])
        setup, _ = call("ai_print", action="raster", dpi=300)
        assert setup["color_mode"] == "CMYK" and setup["raster_effects_dpi"] == 300

        rect("Cover / paper", 0, 0, 880, 520, PAPER, layer="Paper")
        rect("Cover / rule", 45, 85, 790, 1, MUTED, layer="Typography")
        label("Cover / masthead", "MERIDIAN", 45, 43, 20, bold=True, layer="Typography")
        label("Cover / collection", "FIELD EQUIPMENT   /   VOL. 01", 553, 47, 12, MUTED, layer="Typography")
        label("Cover / Head 1", "Take the", 44, 134, 66, bold=True, layer="Typography")
        label("Cover / Head 2", "long way.", 44, 209, 66, bold=True, layer="Typography")
        label("Cover / Deck", "Field equipment for slow miles.\r"
              "Made to carry less and notice more.", 47, 311, 16, MUTED, layer="Typography",
              box_width=401, box_height=75)
        call("ai_text_format", action="define_paragraph", name="Meridian Deck", leading=24, space_after=4)
        call("ai_text_format", action="format", name="Cover / Deck", paragraph_style="Meridian Deck",
             font="ArialMT", size=16, color=MUTED)
        rect("Landscape / mask", 520, 108, 315, 340, WHITE, layer="Landscape")
        rect("Landscape / sky", 500, 98, 360, 360, {"gradient": "Horizon"}, layer="Landscape")
        call("ai_add_ellipse", name="Landscape / sun", cx=716, cy=218, rx=57, ry=57,
             fill=cmyk(1, 5, 24, 0), layer="Landscape")
        call("ai_add_path", name="Landscape / ridge", layer="Landscape", fill={"swatch": "Meridian Pine", "tint": 78},
             d="M 507 431 L 507 352 C 555 334 591 292 627 311 S 688 368 721 341 S 792 264 851 301 L 851 460 Z")
        call("ai_add_path", name="Landscape / fore", layer="Landscape", fill=INK,
             d="M 503 410 C 594 339 631 410 687 397 S 788 340 855 366 L 855 463 L 503 463 Z")
        clip, image = call("ai_groups", action="clip", name="Landscape Clip", mask="Landscape / mask",
                           items=["Landscape / fore", "Landscape / ridge", "Landscape / sun", "Landscape / sky"],
                           preview=True)
        assert clip["clipped"] and clip["bounds"]["width"] == 315 and image
        label("Cover / footer", "48° N    /    WAYFINDING SERIES", 45, 474, 11, MUTED, layer="Typography")
        for index, (x, y) in enumerate([(46, 432), (167, 438), (325, 435)], 1):
            rect(f"Spec dot {index}", x, y, 13, 13, {"swatch": "Meridian Ember"}, layer="Typography")
        dots = [f"Spec dot {i}" for i in range(1, 4)]
        call("ai_arrange", action="top", items=dots)
        _, image = call("ai_arrange", action="distribute_horizontal", items=dots, preview=True)
        assert image
        items, _ = call("ai_list_items")
        marks = sorted([i["bounds"] for i in items["items"] if i["name"] in dots], key=lambda p: p["left"])
        assert len(marks) == 3
        assert max(m["top"] for m in marks) - min(m["top"] for m in marks) < 0.01
        assert abs((marks[2]["left"] - marks[1]["right"]) - (marks[1]["left"] - marks[0]["right"])) < 0.01
        call("ai_groups", action="group", name="Edition marks", items=dots)
        call("ai_appearance", action="effect", items=["Spec dot 1"], effect="round_corners", radius=5)

        call("ai_artboards", action="add", name="02 Press proof", width=880, height=520)
        rect("Proof / paper", 0, 0, 880, 520, PAPER, layer="Paper")
        label("Proof / kicker", "MERIDIAN FIELD EQUIPMENT   /   PRINT SYSTEM", 45, 47, 12, MUTED, layer="Proof notes")
        rect("Proof / rule", 45, 83, 790, 1, MUTED, layer="Proof notes")
        label("Proof / title", "Production proof", 45, 109, 50, bold=True, layer="Proof notes")
        label("Proof / descriptor", "Color separations, vector mark and type specimen", 48, 184, 14, MUTED, layer="Proof notes")
        for x, name, spec, line in [
            (45, "Pine", {"swatch": "Meridian Pine"}, "PROCESS   82 / 36 / 58 / 42"),
            (245, "Ember", {"swatch": "Meridian Ember"}, "SPOT   0 / 64 / 67 / 3"),
            (445, "Horizon", {"gradient": "Horizon"}, "LINEAR   3 STOPS"),
        ]:
            rect("Chip / " + name, x, 235, 178, 107, spec, layer="Proof notes")
            label("Chip title / " + name, name, x, 359, 21, bold=True, layer="Proof notes")
            label("Chip notes / " + name, line, x, 395, 10, MUTED, layer="Proof notes")
        rect("Proof / mark card", 646, 235, 189, 172, WHITE, layer="Proof notes")
        call("ai_add_ellipse", name="Mark / disk", cx=744, cy=311, rx=48, ry=48, fill=INK, layer="Proof notes")
        call("ai_add_ellipse", name="Mark / aperture", cx=761, cy=298, rx=36, ry=36, fill=WHITE, layer="Proof notes")
        call("ai_pathfinder", action="subtract", items=["Mark / aperture", "Mark / disk"], name="Meridian mark")
        label("Proof / outlined mark name", "MERIDIAN", 697, 374, 17, bold=True, layer="Proof notes")
        outlined, _ = call("ai_text_format", action="outline", name="Proof / outlined mark name", keep_text=True)
        assert outlined["type"] == "GroupItem" and outlined["source_hidden"]
        rect("Proof / registration divider", 45, 446, 790, 1, cmyk(0, 0, 0, 100), layer="Proof notes")
        call("ai_print", action="overprint", items=["Proof / registration divider"], fill=True)
        label("Proof / footnotes", "CMYK   /   300 PPI RASTER EFFECTS   /   TRIM MARKS", 45, 470, 11, MUTED, layer="Proof notes")

        times = [
            export_preview(call, output, "01 Cover", "meridian-cover.png"),
            export_preview(call, output, "02 Press proof", "meridian-press.png"),
        ]
        assert (output / "meridian-cover.png").read_bytes() != (output / "meridian-press.png").read_bytes()
        boards, _ = call("ai_artboards", action="list")
        assert [b["active"] for b in boards["artboards"]] == [False, True]
        call("ai_save", path=str(output / filename))
        call("ai_export", path=str(output / "meridian-press.pdf"), format="pdf",
             pdf_preset=setup["pdf_presets"][0], artboard_range="2",
             trim_marks=True, preserve_editability=False)
        assert (output / "meridian-press.pdf").read_bytes()[:5] == b"%PDF-"
        assert (output / filename).stat().st_size > 1000
        print("PASS: four Pathfinder areas, clipping, alignment, distribution, CMYK and artboard previews.")
        print("Warm preview medians:", ", ".join(f"{n * 1000:.0f} ms" for n in times))
    finally:
        # PDF Save As may change association. Match the exact generated file
        # paths so another open document with the same basename is untouched.
        targets = [str(output / item) for item in ("meridian-press.pdf", filename)]
        call("ai_run_script", code="""
var expected = %s, untitled = %s;
for (var i = app.documents.length - 1; i >= 0; i--) {
  var document = app.documents[i], path = null;
  try { path = document.fullName.fsName.toLowerCase(); } catch (ignored) {}
  if ((path && (path === new File(expected[0]).fsName.toLowerCase() ||
                path === new File(expected[1]).fsName.toLowerCase())) ||
      (!path && document.name === untitled)) {
    document.close(SaveOptions.DONOTSAVECHANGES);
  }
}
return true;
""" % (json.dumps(targets), json.dumps(doc["document"])))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    client = Mcp()
    try:
        if args.output:
            args.output.mkdir(parents=True, exist_ok=True)
            build_proof(client, args.output.resolve())
        else:
            with tempfile.TemporaryDirectory() as directory:
                build_proof(client, Path(directory))
    finally:
        client.close()


if __name__ == "__main__":
    main()
