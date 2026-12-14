from __future__ import annotations

import argparse
import json
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from create_machine_room_templates import add_layer, add_text, rect, render_preview, solid_marker


OBD_WIDTH = 420.0
OBD_HEIGHT = 594.0
GPQX_WIDTH = 594.0
GPQX_HEIGHT = 420.0


def new_document() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2007", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.styles.get("Standard").dxf.font = "simfang.ttf"
    if "CHINESE" not in doc.styles:
        doc.styles.add("CHINESE", font="simfang.ttf")
    for name, color, lineweight in (
        ("BORDER", 7, 35),
        ("CABINET", 3, 35),
        ("DEVICE", 7, 25),
        ("PORT", 7, 18),
        ("USED_PORT", 3, 30),
        ("JUMPER", 3, 50),
        ("JUMPER_TEXT", 3, 25),
        ("OPTICAL_CABLE", 5, 70),
        ("CABLE_TEXT", 5, 25),
        ("LABEL", 7, 18),
        ("TITLE", 7, 25),
        ("REFERENCE", 8, 13),
    ):
        add_layer(doc, name, color, lineweight)
    return doc


def title_block(msp: object, width: float, title: str, drawing_no: str) -> None:
    rect(msp, 12, 12, width - 24, 50, layer="BORDER", lineweight=35)
    msp.add_line((width * 0.58, 12), (width * 0.58, 62), dxfattribs={"layer": "BORDER"})
    msp.add_line((width * 0.78, 12), (width * 0.78, 62), dxfattribs={"layer": "BORDER"})
    msp.add_line((12, 37), (width - 12, 37), dxfattribs={"layer": "BORDER"})
    add_text(msp, title, (width * 0.29, 49.5), height=4.0, layer="TITLE")
    add_text(msp, "参考用户DWG重制·字段可修改", (width * 0.29, 24.5), height=2.6, layer="REFERENCE")
    add_text(msp, "图号", (width * 0.64, 49.5), height=2.6, layer="LABEL")
    add_text(msp, drawing_no, (width * 0.68, 24.5), height=2.8, layer="LABEL")
    add_text(msp, "版本", (width * 0.83, 49.5), height=2.6, layer="LABEL")
    add_text(msp, "V2.0", (width * 0.89, 24.5), height=2.8, layer="LABEL")


def legend(msp: object, x: float, y: float) -> None:
    add_text(msp, "图例", (x, y), height=2.8, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 25, y), (x + 58, y), dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 50})
    add_text(msp, "跳纤", (x + 64, y), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 104, y), (x + 137, y), dxfattribs={"layer": "OPTICAL_CABLE", "color": 5, "lineweight": 70})
    add_text(msp, "光缆", (x + 143, y), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    solid_marker(msp, (x + 195, y), 1.8)
    add_text(msp, "使用端口", (x + 202, y), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)


def add_route(
    msp: object,
    points: list[tuple[float, float]],
    label: str,
    label_position: tuple[float, float],
    *,
    cable: bool = False,
) -> None:
    layer = "OPTICAL_CABLE" if cable else "JUMPER"
    text_layer = "CABLE_TEXT" if cable else "JUMPER_TEXT"
    msp.add_lwpolyline(
        points,
        dxfattribs={"layer": layer, "color": 5 if cable else 3, "lineweight": 70 if cable else 50},
    )
    add_text(msp, label, label_position, height=2.7, layer=text_layer)


def draw_obd_terminal_strip(msp: object, x: float, y: float) -> list[tuple[float, float]]:
    rect(msp, x, y, 205, 34, layer="DEVICE", lineweight=25)
    add_text(msp, "12芯端子排", (x + 102.5, y + 27), height=2.8, layer="LABEL")
    centers: list[tuple[float, float]] = []
    for index in range(12):
        center = (x + 17 + index * 15.5, y + 11)
        centers.append(center)
        rect(msp, center[0] - 4.5, center[1] - 4, 9, 8, layer="PORT")
        add_text(msp, f"{index + 1:02d}", (center[0], y - 5), height=1.9, layer="LABEL")
    solid_marker(msp, centers[0], 2.0)
    return centers


def draw_fusion_disk(msp: object, x: float, y: float) -> tuple[float, float]:
    rect(msp, x, y, 110, 130, layer="DEVICE", lineweight=25)
    msp.add_arc((x + 55, y + 92), 44, 25, 155, dxfattribs={"layer": "DEVICE"})
    msp.add_arc((x + 55, y + 38), 44, 205, 335, dxfattribs={"layer": "DEVICE"})
    rect(msp, x + 43, y + 103, 24, 10, layer="DEVICE")
    rect(msp, x + 43, y + 17, 24, 10, layer="DEVICE")
    add_text(msp, "熔纤盘", (x + 55, y + 65), height=4.8, layer="TITLE")
    fusion_port = (x, y + 65)
    msp.add_circle(fusion_port, 3.0, dxfattribs={"layer": "PORT"})
    solid_marker(msp, fusion_port, 1.8)
    add_text(msp, "A1", (x + 10, y + 65), height=2.4, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    return fusion_port


def draw_ground_bar(msp: object, x: float, y: float) -> None:
    msp.add_line((x, y), (x, y + 130), dxfattribs={"layer": "DEVICE"})
    msp.add_line((x + 5, y), (x + 5, y + 130), dxfattribs={"layer": "DEVICE"})
    for index in range(8):
        msp.add_circle((x - 8, y + 15 + index * 14), 3.5, dxfattribs={"layer": "PORT"})
    add_text(msp, "接地", (x - 20, y + 65), height=3.6, layer="LABEL", rotation=90)


def draw_obd_splitter(msp: object, x: float, y: float) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    rect(msp, x, y, 115, 62, layer="CABINET", lineweight=25)
    add_text(msp, "插片式1×8分光器", (x + 57.5, y + 52), height=3.0, layer="TITLE")
    in_port = (x + 11, y + 22)
    msp.add_circle(in_port, 2.8, dxfattribs={"layer": "PORT"})
    add_text(msp, "IN", (in_port[0], y + 10), height=2.3, layer="LABEL")
    outputs: list[tuple[float, float]] = []
    for index, label in enumerate(range(8, 0, -1)):
        center = (x + 32 + index * 10, y + 22)
        outputs.append(center)
        msp.add_line((center[0], y + 15), (center[0], y + 29), dxfattribs={"layer": "PORT"})
        add_text(msp, str(label), (center[0], y + 36), height=2.1, layer="LABEL")
    solid_marker(msp, in_port, 1.8)
    return in_port, outputs


def build_obd_template() -> ezdxf.document.Drawing:
    doc = new_document()
    msp = doc.modelspace()
    rect(msp, 7, 7, OBD_WIDTH - 14, OBD_HEIGHT - 14, layer="BORDER", lineweight=35)
    add_text(msp, "2槽位分纤箱（OBD箱）通用面板图", (OBD_WIDTH / 2, 573), height=5.8, layer="TITLE")
    add_text(msp, "地点类型：2槽位分纤箱（OBD箱）", (OBD_WIDTH / 2, 560), height=3.0, layer="LABEL")

    cabinet_x, cabinet_y, cabinet_w, cabinet_h = 65.0, 93.0, 290.0, 445.0
    rect(msp, cabinet_x, cabinet_y, cabinet_w, cabinet_h, layer="CABINET", lineweight=35)
    rect(msp, cabinet_x + 8, cabinet_y + 8, cabinet_w - 16, cabinet_h - 16, layer="CABINET")
    divider_x = cabinet_x + cabinet_w - 48
    msp.add_line((divider_x, cabinet_y + 8), (divider_x, cabinet_y + cabinet_h - 8), dxfattribs={"layer": "CABINET"})
    msp.add_line((divider_x + 5, cabinet_y + 8), (divider_x + 5, cabinet_y + cabinet_h - 8), dxfattribs={"layer": "CABINET"})
    for lock_y in (cabinet_y + 145, cabinet_y + 315):
        msp.add_ellipse((divider_x + 24, lock_y), major_axis=(0, 20), ratio=0.35, dxfattribs={"layer": "DEVICE"})
        rect(msp, divider_x + 35, lock_y - 9, 12, 18, layer="DEVICE")
    for gland_x in (cabinet_x + 25, cabinet_x + 100):
        msp.add_ellipse((gland_x, cabinet_y - 2), major_axis=(8, 0), ratio=0.45, dxfattribs={"layer": "DEVICE"})
        rect(msp, gland_x - 5, cabinet_y - 2, 10, 14, layer="DEVICE")

    terminal_ports = draw_obd_terminal_strip(msp, 105, 463)
    fusion_port = draw_fusion_disk(msp, 115, 260)
    draw_ground_bar(msp, 98, 245)
    splitter_in, _ = draw_obd_splitter(msp, 228, 330)
    add_text(msp, "箱号：OBD01（可修改）", (210, 523), height=3.4, layer="TITLE")
    add_text(msp, "至上联位置：________", (105, 448), height=2.8, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)

    add_route(msp, [(65, fusion_port[1]), fusion_port], "来缆", (84, fusion_port[1] + 7), cable=True)
    add_route(
        msp,
        [fusion_port, (91, fusion_port[1]), (91, 430), (216, 430), (216, splitter_in[1]), splitter_in],
        "FC-SC-3M（可修改）",
        (165, 438),
    )
    msp.add_lwpolyline(
        [fusion_port, (91, fusion_port[1]), (91, 485), terminal_ports[0]],
        dxfattribs={"layer": "REFERENCE", "color": 8, "linetype": "DASHED"},
    )
    add_text(msp, "熔纤盘A1/端子01对应", (160, 493), height=2.4, layer="REFERENCE")
    add_text(msp, "说明：OBD箱默认只画上级熔纤盘至分光器IN；OUT口按业务另行填写。", (210, 76), height=2.6, layer="REFERENCE")
    legend(msp, 82, 68)
    title_block(msp, OBD_WIDTH, "2槽位分纤箱（OBD箱）模板", "V2-OBD-001")
    return doc


def draw_72_core_panel(msp: object, x: float, y: float) -> list[tuple[float, float]]:
    width, height = 190.0, 222.0
    rect(msp, x, y, width, height, layer="DEVICE", lineweight=25)
    add_text(msp, "72芯端口区", (x + width / 2, y + height - 12), height=3.2, layer="TITLE")
    centers: list[tuple[float, float]] = []
    start_x = x + 35
    start_y = y + height - 35
    x_gap = 23.5
    y_gap = 14.0
    for row in range(12):
        first = row * 6 + 1
        last = first + 5
        py = start_y - row * y_gap
        add_text(msp, f"{first:02d}", (x + 18, py), height=2.1, layer="LABEL")
        add_text(msp, f"{last:02d}", (x + width - 10, py), height=2.1, layer="LABEL", align=TextEntityAlignment.MIDDLE_RIGHT)
        for column in range(6):
            center = (start_x + column * x_gap, py)
            centers.append(center)
            rect(msp, center[0] - 7.5, center[1] - 4, 15, 8, layer="PORT")
            msp.add_circle(center, 1.5, dxfattribs={"layer": "PORT"})
    return centers


def draw_box_splitter(msp: object, x: float, y: float) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    rect(msp, x, y, 105, 155, layer="CABINET", lineweight=25)
    add_text(msp, "盒式1×8分光器", (x + 52.5, y + 142), height=3.0, layer="TITLE")
    msp.add_arc((x + 52.5, y + 110), 20, 0, 180, dxfattribs={"layer": "DEVICE"})
    msp.add_arc((x + 52.5, y + 45), 20, 180, 360, dxfattribs={"layer": "DEVICE"})
    in_port = (x, y + 92)
    msp.add_circle(in_port, 3.0, dxfattribs={"layer": "PORT"})
    add_text(msp, "IN", (x + 12, y + 92), height=2.3, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    outputs: list[tuple[float, float]] = []
    for index in range(8):
        center = (x + 18 + (index % 2) * 18, y + 74 - (index // 2) * 15)
        outputs.append(center)
        msp.add_circle(center, 2.5, dxfattribs={"layer": "PORT"})
        add_text(msp, str(index + 1), (center[0] + 7, center[1]), height=1.9, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    return in_port, outputs


def build_gpqx_template() -> ezdxf.document.Drawing:
    doc = new_document()
    msp = doc.modelspace()
    rect(msp, 7, 7, GPQX_WIDTH - 14, GPQX_HEIGHT - 14, layer="BORDER", lineweight=35)
    add_text(msp, "GPQX分纤箱通用面板图", (GPQX_WIDTH / 2, 402), height=5.5, layer="TITLE")
    add_text(msp, "地点类型：分纤箱（壁挂式72芯）", (GPQX_WIDTH / 2, 390), height=3.0, layer="LABEL")

    cabinet_x, cabinet_y, cabinet_w, cabinet_h = 45.0, 80.0, 430.0, 290.0
    rect(msp, cabinet_x, cabinet_y, cabinet_w, cabinet_h, layer="CABINET", lineweight=35)
    rect(msp, cabinet_x + 8, cabinet_y + 8, cabinet_w - 16, cabinet_h - 16, layer="CABINET")
    splitter_in, splitter_outputs = draw_box_splitter(msp, 70, 160)
    core_ports = draw_72_core_panel(msp, 190, 125)
    rect(msp, 390, 180, 55, 115, layer="DEVICE", lineweight=25)
    add_text(msp, "熔纤区", (417.5, 282), height=3.0, layer="TITLE")
    for index in range(6):
        msp.add_circle((417.5, 197 + index * 14), 3.0, dxfattribs={"layer": "PORT"})
    add_text(msp, "72芯", (417.5, 237.5), height=3.2, layer="LABEL", rotation=90)
    rect(msp, 430, 100, 32, 55, layer="DEVICE")
    for row in range(3):
        for column in range(2):
            msp.add_circle((440 + column * 12, 115 + row * 15), 3.2, dxfattribs={"layer": "PORT"})
    add_text(msp, "接地", (446, 92), height=2.5, layer="LABEL")

    solid_marker(msp, splitter_in, 1.8)
    solid_marker(msp, splitter_outputs[0], 1.8)
    solid_marker(msp, core_ports[0], 1.8)
    solid_marker(msp, core_ports[12], 1.8)
    add_route(
        msp,
        [(45, 112), (178, 112), (178, core_ports[0][1]), core_ports[0]],
        "来缆/上联",
        (110, 120),
        cable=True,
    )
    add_route(
        msp,
        [core_ports[0], (core_ports[0][0], 350), (58, 350), (58, splitter_in[1]), splitter_in],
        "盒式分光器IN（不标尾纤型号）",
        (145, 358),
    )
    add_route(
        msp,
        [splitter_outputs[0], (180, splitter_outputs[0][1]), (180, core_ports[12][1]), core_ports[12]],
        "OUT1→第13芯（示例）",
        (175, 192),
    )

    add_text(msp, "箱号：GPQX01（可修改）", (260, 356), height=3.5, layer="TITLE")
    add_text(msp, "上联去向：________", (490, 330), height=2.8, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "下联去向：________", (490, 312), height=2.8, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "分光器型号：盒式1×8（可选1×2～1×64）", (490, 285), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "端口填写：熔纤盘/端口1～72", (490, 267), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "盒式分光器：画连接线，不标注尾纤型号", (490, 249), height=2.5, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    legend(msp, 70, 70)
    title_block(msp, GPQX_WIDTH, "GPQX分纤箱模板", "V2-GPQX-001")
    return doc


def write_templates(output_dir: Path) -> list[dict[str, object]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    jobs = {
        "01_2槽位分纤箱_OBD箱_通用模板_v2": build_obd_template(),
        "02_GPQX分纤箱_72芯通用模板_v2": build_gpqx_template(),
    }
    manifest: list[dict[str, object]] = []
    for stem, document in jobs.items():
        dxf_path = output_dir / f"{stem}.dxf"
        png_path = output_dir / f"{stem}.png"
        document.saveas(dxf_path)
        render_preview(document, png_path)
        manifest.append(
            {
                "stem": stem,
                "dxf": dxf_path.name,
                "dwg": f"{stem}.dwg",
                "png": png_path.name,
                "dxf_version": document.dxfversion,
                "entities": len(document.modelspace()),
            }
        )
    (output_dir / "CAD模板清单.json").write_text(
        json.dumps({"version": "V2", "templates": manifest}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/cad_templates_v2/交付"))
    args = parser.parse_args()
    print(json.dumps(write_templates(args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
