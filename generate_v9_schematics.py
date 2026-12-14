from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import ezdxf
from ezdxf.enums import TextEntityAlignment

from create_machine_room_templates import (
    DEVICE_INSERT,
    HUAWEI,
    ODF_HEIGHT,
    ODF_INSERT,
    ODF_WIDTH,
    ODU_DETAIL_INSERT,
    PON_DETAIL_INSERT,
    add_layer,
    add_text,
    build_device_block,
    build_odf_block,
    build_odu72_block,
    build_pon_detail_block,
    device_port_center,
    odu_port_center,
    pon_detail_port_center,
    rect,
    render_preview,
    solid_marker,
)
from generate_cad import (
    PAGE_WIDTH as CABINET_PAGE_WIDTH,
    Endpoint,
    JumpRecord,
    build_document as build_optical_cabinet,
    core_center,
)


PAGE_WIDTH = 841.0
PAGE_HEIGHT = 594.0
CHAIN_WIDTH = 1189.0
CHAIN_HEIGHT = 841.0
SUPPORTED_DISTRIBUTION_BOX_CAPACITIES = {48, 72, 96, 144}


@dataclass(frozen=True)
class InputRow:
    excel_row: int
    jump_id: str
    location_type: str
    location_name: str
    endpoint_type: str
    p1: str
    p2: str
    p3: str
    connection: str
    upstream: str
    downstream: str
    notes: str
    capacity: str = ""
    panel_group: str = ""

    @classmethod
    def from_mapping(cls, value: dict[str, object]) -> "InputRow":
        def clean(key: str) -> str:
            raw = value.get(key, "")
            if isinstance(raw, float) and raw.is_integer():
                return str(int(raw))
            return str(raw or "").strip()

        return cls(
            excel_row=int(value["excel_row"]),
            jump_id=clean("jump_id"),
            location_type=clean("location_type"),
            location_name=clean("location_name"),
            endpoint_type=clean("endpoint_type"),
            p1=clean("p1"),
            p2=clean("p2"),
            p3=clean("p3"),
            connection=clean("connection"),
            upstream=clean("upstream"),
            downstream=clean("downstream"),
            notes=clean("notes"),
            capacity=clean("capacity"),
            panel_group=clean("panel_group"),
        )


def parse_distribution_box_capacity(value: object, default: int = 72) -> int:
    text = str(value or "").strip().removesuffix("芯").strip()
    if not text:
        return default
    try:
        capacity = int(text)
    except ValueError as exc:
        raise ValueError(f"分纤箱容量“{value}”无效，应选择48、72、96或144芯。") from exc
    if capacity not in SUPPORTED_DISTRIBUTION_BOX_CAPACITIES:
        raise ValueError(f"分纤箱容量“{value}”无效，应选择48、72、96或144芯。")
    return capacity


def distribution_box_capacity(
    rows: Iterable[InputRow],
    location_name: str | None = None,
) -> int:
    values = {
        parse_distribution_box_capacity(row.capacity)
        for row in rows
        if row.location_type == "分纤箱"
        and (location_name is None or row.location_name == location_name)
        and row.capacity
    }
    if len(values) > 1:
        name = location_name or "同一分纤箱"
        raise ValueError(f"{name}填写了多个不同容量：{sorted(values)}。")
    return next(iter(values), 72)


def core_face(core: str) -> str:
    try:
        number = int(core)
    except ValueError:
        return core
    if not 1 <= number <= 72:
        return core
    return f"{chr(ord('A') + (number - 1) // 12)}{(number - 1) % 12 + 1}"


def endpoint_label(row: InputRow) -> str:
    if row.endpoint_type == "5800":
        return f"5800-{row.p1}-{row.p2}-{row.p3}"
    if row.endpoint_type == "C600":
        return f"C600-{row.p1}-{row.p2}-{row.p3}"
    if row.endpoint_type == "8600":
        suffix = "-".join(value for value in (row.p1, row.p2, row.p3) if value)
        return f"8600-{suffix}" if suffix else "8600"
    if row.endpoint_type == "大客户上联设备":
        suffix = "-".join(value for value in (row.p1, row.p2, row.p3) if value)
        return f"大客户上联设备-{suffix}" if suffix else "大客户上联设备"
    if row.endpoint_type == "ODF":
        return f"ODF{row.p1}-ODU{row.p2}-{row.p3}（{core_face(row.p3)}）"
    if row.endpoint_type == "综合架":
        return f"综合架{row.p1}-ODU{row.p2}-{row.p3}（{core_face(row.p3)}）"
    if row.endpoint_type == "光交":
        return f"{row.p1}面{row.p2}盘{row.p3}芯"
    if row.endpoint_type == "熔纤盘":
        return f"熔纤盘{row.p2}盘{row.p3}芯"
    if row.endpoint_type == "分光器":
        suffix = f"{row.p2}{row.p3}" if row.p3 else row.p2
        return f"{row.p1} {suffix}口"
    if row.endpoint_type == "用户设备":
        return f"{row.p1} {row.p2}口"
    return "-".join(value for value in (row.endpoint_type, row.p1, row.p2, row.p3) if value)


def new_document() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2007", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.styles.get("Standard").dxf.font = "simfang.ttf"
    if "CHINESE" not in doc.styles:
        doc.styles.add("CHINESE", font="simfang.ttf")
    for name, color, lineweight in (
        ("BORDER", 7, 35),
        ("RACK", 7, 35),
        ("DEVICE", 8, 25),
        ("BOARD", 8, 18),
        ("PORT", 7, 13),
        ("USED_PORT", 3, 30),
        ("JUMPER", 3, 50),
        ("JUMPER_TEXT", 3, 25),
        ("OPTICAL_CABLE", 5, 70),
        ("CABLE_TEXT", 5, 25),
        ("INTERNAL", 8, 25),
        ("GUIDE", 4, 20),
        ("LABEL", 7, 18),
        ("TITLE", 7, 25),
        ("REFERENCE", 9, 13),
    ):
        add_layer(doc, name, color, lineweight)
    return doc


def add_frame(
    msp: object,
    title: str,
    subtitle: str,
    drawing_no: str,
    *,
    width: float = PAGE_WIDTH,
    height: float = PAGE_HEIGHT,
) -> None:
    # The final drawing is placed inside the user's formal sheet frame.  Keep
    # only one panel title here; the former internal drawing-number/version/
    # date fields duplicated the formal title block and made the sheet busy.
    _ = subtitle, drawing_no
    rect(msp, 8, 8, width - 16, height - 16, layer="BORDER", lineweight=35)
    add_text(msp, title, (width / 2, height - 23), height=7.0, layer="TITLE")


def add_legend(msp: object, x: float, y: float) -> None:
    add_text(msp, "图例", (x, y), height=3.2, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 30, y), (x + 70, y), dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 50})
    add_text(msp, "尾纤/跳纤", (x + 76, y), height=2.8, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 150, y), (x + 190, y), dxfattribs={"layer": "OPTICAL_CABLE", "color": 5, "lineweight": 70})
    add_text(msp, "光缆", (x + 196, y), height=2.8, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((x + 245, y), (x + 285, y), dxfattribs={"layer": "INTERNAL", "color": 8, "linetype": "DASHED"})
    add_text(msp, "设备内部", (x + 291, y), height=2.8, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    solid_marker(msp, (x + 385, y), 2.0)
    add_text(msp, "使用端口", (x + 394, y), height=2.8, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)


def add_route(
    msp: object,
    points: Iterable[tuple[float, float]],
    label: str,
    label_position: tuple[float, float],
    *,
    cable: bool = False,
    internal: bool = False,
) -> None:
    if internal:
        layer, color, lineweight = "INTERNAL", 8, 25
        dxfattribs = {"layer": layer, "color": color, "lineweight": lineweight, "linetype": "DASHED"}
    elif cable:
        layer, color, lineweight = "OPTICAL_CABLE", 5, 70
        dxfattribs = {"layer": layer, "color": color, "lineweight": lineweight}
    else:
        layer, color, lineweight = "JUMPER", 3, 50
        dxfattribs = {"layer": layer, "color": color, "lineweight": lineweight}
    msp.add_lwpolyline(list(points), dxfattribs=dxfattribs)
    if label:
        add_text(msp, label, label_position, height=3.0, layer="CABLE_TEXT" if cable else "JUMPER_TEXT")


def draw_fusion_tray(
    msp: object,
    x: float,
    y: float,
    tray: str,
    *,
    used_core: int = 1,
    width: float = 330.0,
) -> tuple[float, float]:
    rect(msp, x, y, width, 72, layer="DEVICE", lineweight=25)
    add_text(msp, f"熔纤盘{tray}盘（12芯）", (x + width / 2, y + 60), height=3.5, layer="TITLE")
    start_x = x + 42
    gap = (width - 78) / 11
    centers: list[tuple[float, float]] = []
    for index in range(12):
        center = (start_x + index * gap, y + 28)
        centers.append(center)
        msp.add_circle(center, 3.0, dxfattribs={"layer": "PORT"})
        msp.add_circle(center, 1.6, dxfattribs={"layer": "PORT"})
        add_text(msp, f"{index + 1:02d}", (center[0], y + 12), height=2.2, layer="LABEL")
    selected = centers[used_core - 1]
    solid_marker(msp, selected, 2.0)
    return selected


def splitter_count(model: str) -> int:
    normalized = model.replace("*", "×").lower()
    try:
        return int(normalized.split("×", 1)[1])
    except (IndexError, ValueError):
        return 8


def card_colors(location_type: str) -> tuple[int, int]:
    return {
        "机房": (2, 2),
        "光交": (4, 4),
        "分纤箱": (6, 6),
        "用户端": (3, 3),
    }.get(location_type, (7, 7))


def draw_endpoint_card(msp: object, row: InputRow, center: tuple[float, float], width: float = 150, height: float = 82) -> None:
    x, y = center[0] - width / 2, center[1] - height / 2
    border_color, _ = card_colors(row.location_type)
    rect(msp, x, y, width, height, layer="DEVICE", color=border_color, lineweight=35)
    msp.add_line((x, y + height - 24), (x + width, y + height - 24), dxfattribs={"layer": "DEVICE", "color": border_color})
    add_text(msp, row.location_name, (center[0], y + height - 12), height=3.5, layer="TITLE")
    add_text(msp, endpoint_label(row), (center[0], y + 35), height=3.2, layer="LABEL")
    if row.jump_id:
        add_text(msp, row.jump_id, (x + 6, y + 8), height=2.4, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, f"Excel第{row.excel_row}行", (x + width - 6, y + 8), height=2.2, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_RIGHT)


def card_connection_points(start: tuple[float, float], end: tuple[float, float], width: float = 150, height: float = 82) -> tuple[tuple[float, float], tuple[float, float]]:
    if start[1] == end[1]:
        if end[0] > start[0]:
            return (start[0] + width / 2, start[1]), (end[0] - width / 2, end[1])
        return (start[0] - width / 2, start[1]), (end[0] + width / 2, end[1])
    return (start[0], start[1] - height / 2), (end[0], end[1] + height / 2)
