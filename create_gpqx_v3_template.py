from __future__ import annotations

import argparse
import json
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from create_distribution_box_v2_templates import (
    GPQX_HEIGHT,
    GPQX_WIDTH,
    add_route,
    draw_box_splitter,
    new_document,
)
from create_machine_room_templates import add_text, rect, render_preview, solid_marker


def row_notes(gb_count: int, capacity: int = 72) -> list[str]:
    if not 0 <= gb_count <= 20:
        raise ValueError("下联GB箱数量必须在0至20之间")
    if capacity not in {48, 72, 96, 144}:
        raise ValueError("分纤箱容量仅支持48、72、96或144芯")
    cores_per_row = 12 if capacity in {96, 144} else 6
    row_count = capacity // cores_per_row
    destinations: dict[int, str] = {core: "上联去向" for core in range(1, 13)}
    for index in range(gb_count):
        start = 13 + index * 3
        for core in range(start, min(start + 3, capacity + 1)):
            destinations[core] = f"GB{index + 1:02d}"

    notes: list[str] = []
    for row in range(row_count):
        first = row * cores_per_row + 1
        last = first + cores_per_row - 1
        if last <= 12:
            notes.append(f"{first:02d}-{last:02d}芯至上联去向")
            continue
        segments: list[str] = []
        segment_start = first
        destination = destinations.get(first, "备用")
        for core in range(first + 1, last + 2):
            next_destination = destinations.get(core, "备用") if core <= last else None
            if next_destination != destination:
                segment_end = core - 1
                core_range = f"{segment_start:02d}" if segment_start == segment_end else f"{segment_start:02d}-{segment_end:02d}"
                suffix = "芯备用" if destination == "备用" else f"芯至{destination}"
                segments.append(f"{core_range}{suffix}")
                segment_start = core
                destination = next_destination or "备用"
        notes.append("；".join(segments))
    return notes


def draw_fusion_panel(
    msp: object,
    x: float,
    y: float,
    gb_count: int,
    capacity: int = 72,
) -> list[tuple[float, float]]:
    if capacity not in {48, 72, 96, 144}:
        raise ValueError("分纤箱容量仅支持48、72、96或144芯")
    width, height = 180.0, 222.0
    columns = 12 if capacity in {96, 144} else 6
    row_count = capacity // columns
    rect(msp, x, y, width, height, layer="DEVICE", lineweight=25)
    add_text(msp, f"{capacity}芯熔接端口区", (x + width / 2, y + height - 12), height=3.2, layer="TITLE")
    add_text(msp, "（本区域即熔接位置）", (x + width / 2, y + height - 24), height=2.2, layer="REFERENCE")
    notes = row_notes(gb_count, capacity)
    centers: list[tuple[float, float]] = []
    start_x = x + (30 if columns == 6 else 23)
    start_y = y + height - 42
    x_gap = 21.5 if columns == 6 else (width - 46) / 11
    y_gap = 14.0
    port_width = 13.4 if columns == 6 else 8.2
    for row in range(row_count):
        first = row * columns + 1
        last = first + columns - 1
        py = start_y - row * y_gap
        add_text(msp, f"{first:02d}", (x + 15, py), height=2.0, layer="LABEL")
        add_text(msp, f"{last:02d}", (x + width - 8, py), height=2.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_RIGHT)
        for column in range(columns):
            center = (start_x + column * x_gap, py)
            centers.append(center)
            rect(msp, center[0] - port_width / 2, center[1] - 3.7, port_width, 7.4, layer="PORT")
            msp.add_circle(center, 1.2 if columns == 12 else 1.35, dxfattribs={"layer": "PORT"})
        add_text(
            msp,
            notes[row],
            (x + width + 10, py),
            height=2.15,
            layer="LABEL",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )
    return centers


def draw_72_core_fusion_panel(
    msp: object,
    x: float,
    y: float,
    gb_count: int,
) -> list[tuple[float, float]]:
    """Backward-compatible wrapper for existing 72-core templates."""
    return draw_fusion_panel(msp, x, y, gb_count, 72)


def add_white_cable(
    msp: object,
    points: list[tuple[float, float]],
    label: str,
    label_position: tuple[float, float],
) -> None:
    msp.add_lwpolyline(
        points,
        dxfattribs={"layer": "OPTICAL_CABLE", "color": 7, "lineweight": 70},
    )
    add_text(msp, label, label_position, height=2.6, layer="CABLE_TEXT", color=7)


def add_splitter_tail(
    msp: object,
    points: list[tuple[float, float]],
    label: str = "",
    label_position: tuple[float, float] = (0, 0),
) -> None:
    msp.add_lwpolyline(
        points,
        dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 50},
    )
    if label:
        add_text(msp, label, label_position, height=2.4, layer="JUMPER_TEXT")


def title_block_v3(msp: object) -> None:
    rect(msp, 12, 12, GPQX_WIDTH - 24, 50, layer="BORDER", lineweight=35)
    msp.add_line((345, 12), (345, 62), dxfattribs={"layer": "BORDER"})
    msp.add_line((470, 12), (470, 62), dxfattribs={"layer": "BORDER"})
    msp.add_line((12, 37), (GPQX_WIDTH - 12, 37), dxfattribs={"layer": "BORDER"})
    add_text(msp, "GPQX 72芯分纤箱模板", (178.5, 49.5), height=4.0, layer="TITLE")
    add_text(msp, "逐行去向备注·GB箱数量可配置", (178.5, 24.5), height=2.6, layer="REFERENCE")
    add_text(msp, "图号", (382, 49.5), height=2.6, layer="LABEL")
    add_text(msp, "V3-GPQX-001", (407.5, 24.5), height=2.8, layer="LABEL")
    add_text(msp, "版本", (505, 49.5), height=2.6, layer="LABEL")
    add_text(msp, "V3.0", (532, 24.5), height=2.8, layer="LABEL")


def legend_v3(msp: object, x: float, y: float) -> None:
    add_text(msp, "图例", (x, y), height=2.8, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 25, y), (x + 58, y), dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 50})
    add_text(msp, "箱内连接", (x + 64, y), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 125, y), (x + 158, y), dxfattribs={"layer": "OPTICAL_CABLE", "color": 7, "lineweight": 70})
    add_text(msp, "光缆（白色）", (x + 164, y), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    solid_marker(msp, (x + 250, y), 1.8)
    add_text(msp, "使用端口", (x + 257, y), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)


def build_gpqx_v3_template(gb_count: int = 3) -> ezdxf.document.Drawing:
    document = new_document()
    document.layers.get("OPTICAL_CABLE").dxf.color = 7
    document.layers.get("CABLE_TEXT").dxf.color = 7
    msp = document.modelspace()
    rect(msp, 7, 7, GPQX_WIDTH - 14, GPQX_HEIGHT - 14, layer="BORDER", lineweight=35)
    add_text(msp, "GPQX 72芯分纤箱通用面板图 V3", (GPQX_WIDTH / 2, 402), height=5.5, layer="TITLE")
    add_text(msp, "72芯端口区即熔接区；逐行标注上联、GB箱及备用芯去向", (GPQX_WIDTH / 2, 390), height=3.0, layer="LABEL")

    rect(msp, 45, 80, 510, 290, layer="CABINET", lineweight=35)
    rect(msp, 53, 88, 494, 274, layer="CABINET")
    splitter_in, splitter_outputs = draw_box_splitter(msp, 65, 165)
    core_ports = draw_72_core_fusion_panel(msp, 185, 125, gb_count)

    # Keep grounding hardware; the deleted element is only the redundant 72-core fusion-area box.
    rect(msp, 515, 185, 30, 55, layer="DEVICE")
    for row in range(3):
        for column in range(2):
            msp.add_circle((524 + column * 12, 199 + row * 15), 3.0, dxfattribs={"layer": "PORT"})
    add_text(msp, "接地", (530, 178), height=2.4, layer="LABEL")

    used_cores = [1]
    for index in range(gb_count):
        used_cores.append(13 + index * 3)
    for core in used_cores:
        if core <= 72:
            solid_marker(msp, core_ports[core - 1], 1.8)
    solid_marker(msp, splitter_in, 1.8)
    for index in range(min(gb_count, len(splitter_outputs))):
        solid_marker(msp, splitter_outputs[index], 1.6)

    # Upstream cable and splitter IN route; cable/text are ACI 7 (white on CAD dark background).
    add_white_cable(
        msp,
        [(45, 112), (175, 112), (175, core_ports[0][1]), core_ports[0]],
        "上联光缆/来缆",
        (108, 120),
    )
    add_route(
        msp,
        [core_ports[0], (core_ports[0][0], 350), (56, 350), (56, splitter_in[1]), splitter_in],
        "盒式分光器IN（不标尾纤型号）",
        (140, 357),
    )

    # Default: each GB box consumes three consecutive cores starting at core 13.
    for index in range(min(gb_count, len(splitter_outputs))):
        core = 13 + index * 3
        target = core_ports[core - 1]
        lane_x = 171 + index * 3.5
        approach_y = target[1] + (5.0 if index % 2 == 0 else 8.0)
        add_splitter_tail(
            msp,
            [
                splitter_outputs[index],
                (lane_x, splitter_outputs[index][1]),
                (lane_x, approach_y),
                (target[0], approach_y),
                target,
            ],
            "OUT口至GB对应芯（盒式不标尾纤型号）" if index == 0 else "",
            (151, 194),
        )
        cable_y = 101 + index * 5
        exit_y = target[1] - (5.0 if index % 2 == 0 else 8.0)
        outside_x = 370 + index * 3.0
        add_white_cable(
            msp,
            [target, (target[0], exit_y), (outside_x, exit_y), (outside_x, cable_y), (553, cable_y)],
            f"至GB{index + 1:02d}光缆",
            (480, cable_y + 3),
        )

    add_text(msp, "箱号：GPQX01（可修改）", (300, 356), height=3.4, layer="TITLE")
    add_text(msp, "上联去向：________", (440, 344), height=2.6, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT, color=7)
    add_text(msp, "下联GB箱数量：", (440, 329), height=2.6, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT, color=7)
    add_text(msp, str(gb_count), (530, 329), height=3.0, layer="CABLE_TEXT", color=7)
    add_text(msp, "分配规则：每个GB箱默认3芯，从第13芯连续分配", (440, 314), height=2.3, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "白色线/字：上、下联光缆；绿色线：箱内分光器连接", (440, 299), height=2.3, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    legend_v3(msp, 70, 70)
    title_block_v3(msp)
    return document


def write_output(output_dir: Path, gb_count: int) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    document = build_gpqx_v3_template(gb_count)
    stem = f"GPQX_72芯分纤箱_逐行去向模板_v3_GB{gb_count:02d}"
    dxf_path = output_dir / f"{stem}.dxf"
    png_path = output_dir / f"{stem}.png"
    document.saveas(dxf_path)
    render_preview(document, png_path)
    result = {
        "stem": stem,
        "gb_count": gb_count,
        "dxf": dxf_path.name,
        "dwg": f"{stem}.dwg",
        "png": png_path.name,
        "dxf_version": document.dxfversion,
        "row_notes": row_notes(gb_count),
    }
    (output_dir / "GPQX_V3模板清单.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gb-count", type=int, default=3)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/gpqx_template_v3/交付"))
    args = parser.parse_args()
    print(json.dumps(write_output(args.output_dir, args.gb_count), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
