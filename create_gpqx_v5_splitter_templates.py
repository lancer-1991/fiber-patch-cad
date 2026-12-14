from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from create_distribution_box_v2_templates import GPQX_HEIGHT, GPQX_WIDTH, add_route, new_document
from create_gpqx_v3_template import (
    add_splitter_tail,
    add_white_cable,
    draw_72_core_fusion_panel,
    legend_v3,
    row_notes,
)
from create_machine_room_templates import add_layer, add_text, rect, render_preview, solid_marker


SUPPORTED_RATIOS = (4, 8, 16, 32, 64)


def splitter_grid(ratio: int) -> tuple[int, int]:
    if ratio not in SUPPORTED_RATIOS:
        raise ValueError(f"分光比仅支持：{SUPPORTED_RATIOS}")
    columns = 2 if ratio <= 8 else 4 if ratio <= 32 else 8
    return columns, math.ceil(ratio / columns)


def draw_configurable_box_splitter(
    msp: object,
    x: float,
    y: float,
    ratio: int,
) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    columns, rows = splitter_grid(ratio)
    width, height = 110.0, 170.0
    rect(msp, x, y, width, height, layer="CABINET", lineweight=25)
    add_text(msp, f"盒式1×{ratio}分光器", (x + width / 2, y + height - 13), height=3.0, layer="TITLE")
    add_text(msp, f"OUT 01-{ratio:02d}", (x + width / 2, y + height - 28), height=2.2, layer="LABEL")

    in_port = (x, y + height - 48)
    msp.add_circle(in_port, 3.0, dxfattribs={"layer": "SPLITTER_PORT"})
    add_text(msp, "IN", (x + 12, in_port[1]), height=2.3, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)

    grid_left = x + 25
    grid_right = x + width - 12
    grid_top = y + height - 62
    grid_bottom = y + 18
    x_gap = (grid_right - grid_left) / max(columns - 1, 1)
    y_gap = (grid_top - grid_bottom) / max(rows - 1, 1)
    port_radius = 2.2 if ratio <= 8 else 1.8 if ratio <= 32 else 1.35
    outputs: list[tuple[float, float]] = []
    for index in range(ratio):
        row, column = divmod(index, columns)
        center = (grid_left + column * x_gap, grid_top - row * y_gap)
        outputs.append(center)
        msp.add_circle(center, port_radius, dxfattribs={"layer": "SPLITTER_PORT"})
        if ratio <= 8:
            add_text(msp, f"{index + 1:02d}", (center[0] + 6, center[1]), height=1.7, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)

    if ratio >= 16:
        for row in range(rows):
            first = row * columns + 1
            last = min(first + columns - 1, ratio)
            py = grid_top - row * y_gap
            add_text(
                msp,
                f"{first:02d}-{last:02d}",
                (x + 5, py),
                height=1.25 if ratio <= 32 else 1.0,
                layer="LABEL",
                align=TextEntityAlignment.MIDDLE_LEFT,
            )
    return in_port, outputs


def title_block_v5(msp: object, ratio: int) -> None:
    rect(msp, 12, 12, GPQX_WIDTH - 24, 50, layer="BORDER", lineweight=35)
    msp.add_line((345, 12), (345, 62), dxfattribs={"layer": "BORDER"})
    msp.add_line((470, 12), (470, 62), dxfattribs={"layer": "BORDER"})
    msp.add_line((12, 37), (GPQX_WIDTH - 12, 37), dxfattribs={"layer": "BORDER"})
    add_text(msp, f"GPQX 72芯分纤箱·盒式1×{ratio}", (178.5, 49.5), height=4.0, layer="TITLE")
    add_text(msp, "分光器端口随型号自动生成", (178.5, 24.5), height=2.6, layer="REFERENCE")
    add_text(msp, "图号", (382, 49.5), height=2.6, layer="LABEL")
    add_text(msp, f"V5-GPQX-{ratio:02d}", (407.5, 24.5), height=2.8, layer="LABEL")
    add_text(msp, "版本", (505, 49.5), height=2.6, layer="LABEL")
    add_text(msp, "V5.0", (532, 24.5), height=2.8, layer="LABEL")


def build_gpqx_v5_template(splitter_ratio: int = 8, gb_count: int = 3) -> ezdxf.document.Drawing:
    if splitter_ratio not in SUPPORTED_RATIOS:
        raise ValueError(f"分光比仅支持：{SUPPORTED_RATIOS}")
    if not 0 <= gb_count <= splitter_ratio:
        raise ValueError("GB箱数量不能超过分光器OUT口数量")
    document = new_document()
    add_layer(document, "SPLITTER_PORT", 7, 18)
    document.layers.get("OPTICAL_CABLE").dxf.color = 7
    document.layers.get("CABLE_TEXT").dxf.color = 7
    msp = document.modelspace()
    rect(msp, 7, 7, GPQX_WIDTH - 14, GPQX_HEIGHT - 14, layer="BORDER", lineweight=35)
    add_text(msp, f"GPQX 72芯分纤箱通用面板图 V5·盒式1×{splitter_ratio}", (GPQX_WIDTH / 2, 402), height=5.2, layer="TITLE")
    add_text(msp, "支持1×4/1×8/1×16/1×32/1×64；GB去向仅文字备注", (GPQX_WIDTH / 2, 390), height=3.0, layer="LABEL")

    rect(msp, 45, 80, 510, 290, layer="CABINET", lineweight=35)
    rect(msp, 53, 88, 494, 274, layer="CABINET")
    splitter_in, splitter_outputs = draw_configurable_box_splitter(msp, 62, 155, splitter_ratio)
    core_ports = draw_72_core_fusion_panel(msp, 185, 125, gb_count)

    rect(msp, 515, 185, 30, 55, layer="DEVICE")
    for row in range(3):
        for column in range(2):
            msp.add_circle((524 + column * 12, 199 + row * 15), 3.0, dxfattribs={"layer": "PORT"})
    add_text(msp, "接地", (530, 178), height=2.4, layer="LABEL")

    used_cores = [1] + [13 + index * 3 for index in range(gb_count)]
    for core in used_cores:
        if core <= 72:
            solid_marker(msp, core_ports[core - 1], 1.8)
    solid_marker(msp, splitter_in, 1.8)
    for index in range(gb_count):
        solid_marker(msp, splitter_outputs[index], 1.5)

    add_white_cable(
        msp,
        [(45, 112), (175, 112), (175, core_ports[0][1]), core_ports[0]],
        "上联光缆/来缆",
        (108, 120),
    )
    add_route(
        msp,
        [core_ports[0], (core_ports[0][0], 350), (55, 350), (55, splitter_in[1]), splitter_in],
        "盒式分光器IN（不标尾纤型号）",
        (140, 357),
    )

    for index in range(gb_count):
        core = 13 + index * 3
        target = core_ports[core - 1]
        lane_x = 174 + index * 2.5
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
            (150, 191),
        )

    add_text(msp, "箱号：GPQX01（可修改）", (300, 356), height=3.4, layer="TITLE")
    add_text(msp, "上联去向：________", (440, 344), height=2.6, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT, color=7)
    add_text(msp, "下联GB箱数量：", (440, 329), height=2.6, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT, color=7)
    add_text(msp, str(gb_count), (530, 329), height=3.0, layer="CABLE_TEXT", color=7)
    add_text(msp, f"分光器型号：盒式1×{splitter_ratio}", (440, 314), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "GB分配：每箱默认3芯，从第13芯连续分配", (440, 299), height=2.3, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "不绘制至GBXX的下联光缆线", (440, 284), height=2.4, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    legend_v3(msp, 70, 70)
    title_block_v5(msp, splitter_ratio)
    return document


def write_outputs(output_dir: Path, ratios: tuple[int, ...], gb_count: int) -> list[dict[str, object]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, object]] = []
    for ratio in ratios:
        document = build_gpqx_v5_template(ratio, gb_count)
        stem = f"GPQX_72芯分纤箱_盒式1比{ratio}_模板_v5"
        dxf_path = output_dir / f"{stem}.dxf"
        png_path = output_dir / f"{stem}.png"
        document.saveas(dxf_path)
        render_preview(document, png_path)
        results.append(
            {
                "splitter_ratio": f"1×{ratio}",
                "output_ports": ratio,
                "gb_count": gb_count,
                "dxf": dxf_path.name,
                "dwg": f"{stem}.dwg",
                "png": png_path.name,
                "row_notes": row_notes(gb_count),
            }
        )
    (output_dir / "GPQX_V5可变分光器模板清单.json").write_text(
        json.dumps({"supported_ratios": list(SUPPORTED_RATIOS), "templates": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ratios", nargs="+", type=int, default=list(SUPPORTED_RATIOS))
    parser.add_argument("--gb-count", type=int, default=3)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/gpqx_template_v5/交付"))
    args = parser.parse_args()
    print(json.dumps(write_outputs(args.output_dir, tuple(args.ratios), args.gb_count), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
