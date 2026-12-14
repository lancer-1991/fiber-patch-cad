from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
import math
import re
from typing import Iterable

import ezdxf
from ezdxf.enums import TextEntityAlignment

from create_machine_room_full_cabinet_templates import (
    build_full_cabinet_device_block,
    full_device_port_center,
    normalize_blue_to_white,
)
from create_machine_room_templates import (
    DEVICE_INSERT,
    HUAWEI,
    ODF_HEIGHT,
    ODF_INSERT,
    ODF_WIDTH,
    ODU_DETAIL_INSERT,
    PON_DETAIL_INSERT,
    ZTE,
    add_layer,
    add_text,
    build_odf_block,
    build_odu72_block,
    build_pon_detail_block,
    odu_port_center,
    odf_tray_connection,
    pon_detail_port_center,
    rect,
    solid_marker,
)
from create_distribution_box_v2_templates import GPQX_HEIGHT, GPQX_WIDTH, new_document as new_gpqx_document
from create_gpqx_v3_template import add_splitter_tail, add_white_cable, draw_fusion_panel, legend_v3
from create_gpqx_v5_splitter_templates import draw_configurable_box_splitter
from generate_cad import Endpoint, JumpRecord, build_document as build_optical_cabinet, core_center
from generate_v9_schematics import (
    InputRow,
    add_frame,
    add_legend,
    add_route,
    distribution_box_capacity,
    draw_fusion_tray,
    endpoint_label,
    new_document,
    splitter_count,
)


OPTICAL_FACE_ORDER = ("A", "B", "A左", "A右", "B左", "B右")
ACCESS_EQUIPMENT_TYPES = {"8600", "大客户上联设备"}


def grouped_locations(rows: Iterable[InputRow]) -> list[list[InputRow]]:
    """Group contiguous endpoints by location, preserving Excel order."""
    groups: list[list[InputRow]] = []
    for row in rows:
        if not groups or (groups[-1][0].location_type, groups[-1][0].location_name) != (row.location_type, row.location_name):
            groups.append([row])
        else:
            groups[-1].append(row)
    return groups


def _panel_group_for_segment(segment: list[InputRow]) -> str:
    """Return the optional panel-merge code assigned to one jumper segment."""
    values = list(dict.fromkeys(row.panel_group for row in segment if row.panel_group))
    return values[0] if len(values) == 1 else ""


def _local_pairs(
    rows: list[InputRow],
    first_types: set[str] | None = None,
    second_types: set[str] | None = None,
) -> list[tuple[InputRow, InputRow, str]]:
    """Return real, within-segment jumper pairs and never cross a J-number boundary."""
    pairs: list[tuple[InputRow, InputRow, str]] = []
    for first, second in zip(rows, rows[1:]):
        if second.jump_id or not first.connection or "光缆" in first.connection:
            continue
        direct = (first_types is None or first.endpoint_type in first_types) and (
            second_types is None or second.endpoint_type in second_types
        )
        reverse = (first_types is None or second.endpoint_type in first_types) and (
            second_types is None or first.endpoint_type in second_types
        )
        if direct:
            pairs.append((first, second, first.connection))
        elif reverse:
            pairs.append((second, first, first.connection))
    return pairs


def _effective_jump_ids(rows: list[InputRow]) -> list[str]:
    """Carry each A-column jumper id through its following blank-A rows."""
    result: list[str] = []
    current = ""
    for row in rows:
        if row.jump_id:
            current = row.jump_id
        result.append(current)
    return result


def _downstream_label(row: InputRow, jump_id: str = "") -> str:
    destination = row.downstream or "下联地点"
    connection = row.connection or "光缆"
    prefix = f"{jump_id} " if jump_id else ""
    return f"{prefix}{connection}至{destination}"


def _exit_lane_y(index: int, total: int, upper: float = 420.0, lower: float = 205.0) -> float:
    if total <= 1:
        return (upper + lower) / 2
    return upper - index * (upper - lower) / (total - 1)


def _int(value: str, default: int = 1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _core_address(core: int) -> tuple[str, int]:
    core = min(72, max(1, core))
    return chr(ord("A") + (core - 1) // 12), (core - 1) % 12 + 1


def _device_for(row: InputRow):
    return ZTE if row.endpoint_type.upper() == "C600" else HUAWEI


def build_olt_room(rows: list[InputRow]) -> ezdxf.document.Drawing:
    pairs = _local_pairs(rows, {"5800", "C600"}, {"ODF", "综合架"})
    olt = pairs[0][0] if pairs else next(row for row in rows if row.endpoint_type.upper() in {"5800", "C600"})
    termination = pairs[0][1] if pairs else next((row for row in rows if row.endpoint_type in {"ODF", "综合架"}), None)
    device = _device_for(olt)
    slot, port = _int(olt.p2), _int(olt.p3)
    maximum_port = max((_int(item[0].p3) for item in pairs), default=port)
    pon_count = 8 if maximum_port <= 8 and all("16口" not in item[0].notes for item in pairs) else 16

    doc = new_document()
    add_layer(doc, "RESERVED", 8, 18)
    add_layer(doc, "U_GRID", 9, 9)
    build_odu72_block(doc)
    rack_label = f"{'ODF' if termination is None or termination.endpoint_type == 'ODF' else '综合架'}{termination.p1 if termination else '1'}"
    build_odf_block(doc, block_name="V12_TERMINATION_RACK", rack_label=rack_label)
    build_pon_detail_block(doc, pon_count)
    device_block = build_full_cabinet_device_block(doc, device, active_slot=slot, pon_port_count=pon_count)
    msp = doc.modelspace()
    add_frame(
        msp,
        f"{olt.location_name}机房跳纤面板图",
        f"合并绘制{max(1, len(pairs))}条跳纤",
        "V12-MR-OLT-001",
    )
    msp.add_blockref("ODU72_PANEL", ODU_DETAIL_INSERT, dxfattribs={"layer": "DEVICE"})
    msp.add_blockref("V12_TERMINATION_RACK", ODF_INSERT, dxfattribs={"layer": "RACK"})
    msp.add_blockref(f"PON{pon_count}_DETAIL", PON_DETAIL_INSERT, dxfattribs={"layer": "BOARD"})
    msp.add_blockref(device_block, DEVICE_INSERT, dxfattribs={"layer": "RACK"})

    effective_ids = _effective_jump_ids(rows)
    row_jump_ids = {id(row): jump_id for row, jump_id in zip(rows, effective_ids)}
    draw_pairs = pairs or ([(olt, termination, olt.connection)] if termination else [])
    downstream_pairs = [pair for pair in draw_pairs if pair[1].connection]
    downstream_order = {id(pair[1]): index for index, pair in enumerate(downstream_pairs)}
    for index, (pair_olt, pair_termination, jumper_model) in enumerate(draw_pairs):
        pair_slot = _int(pair_olt.p2)
        pair_port = _int(pair_olt.p3)
        used_device = full_device_port_center(device, pair_slot, pair_port, pon_count)
        used_detail = pon_detail_port_center(PON_DETAIL_INSERT, pair_port, pon_count)
        solid_marker(msp, used_device, 1.2)
        solid_marker(msp, used_detail, 2.0)
        device_mapping_y = 474.0 - index * min(3.0, 38.0 / max(1, len(draw_pairs) - 1))
        add_route(
            msp,
            [used_detail, (used_detail[0], device_mapping_y), (used_device[0], device_mapping_y), used_device],
            "" if len(draw_pairs) > 1 else f"槽{pair_slot} / PON{pair_port:02d}",
            (500, device_mapping_y + 5),
            internal=True,
        )

        odu = min(8, max(1, _int(pair_termination.p2)))
        core = min(72, max(1, _int(pair_termination.p3)))
        letter, column = _core_address(core)
        used_core = odu_port_center(ODU_DETAIL_INSERT, letter, column)
        rack_point = odf_tray_connection(odu)
        solid_marker(msp, used_core, 1.5)
        solid_marker(msp, rack_point, 1.7)
        mapping_y = 458.0 - index * min(3.0, 38.0 / max(1, len(draw_pairs) - 1))
        mapping_x = rack_point[0] + 18.0 + index * 3.0
        add_route(
            msp,
            [used_core, (used_core[0], mapping_y), (mapping_x, mapping_y), (mapping_x, rack_point[1]), rack_point],
            "" if len(draw_pairs) > 1 else "端口对应",
            (210, mapping_y + 5),
            internal=True,
        )
        route_y = 245.0 - index * (75.0 / max(1, len(draw_pairs) - 1)) if len(draw_pairs) > 1 else 195.0
        lane_x = 310.0 + index * min(5.0, 65.0 / max(1, len(draw_pairs) - 1))
        rack_stub = (rack_point[0], rack_point[1] + (index - (len(draw_pairs) - 1) / 2) * 0.8)
        add_route(
            msp,
            [rack_point, rack_stub, (lane_x, rack_stub[1]), (lane_x, route_y), (500, route_y), (500, used_device[1]), used_device],
            jumper_model if len(draw_pairs) == 1 else "",
            (405, route_y + 5),
        )
        if pair_termination.connection:
            cable = "光缆" in pair_termination.connection
            exit_index = downstream_order[id(pair_termination)]
            exit_y = _exit_lane_y(exit_index, len(downstream_pairs))
            exit_x = 18.0 + exit_index * min(4.0, 55.0 / max(1, len(downstream_pairs) - 1))
            label = _downstream_label(pair_termination, row_jump_ids.get(id(pair_termination), pair_olt.jump_id))
            add_route(
                msp,
                [(8, exit_y), (exit_x, exit_y), (exit_x, rack_point[1]), rack_point],
                "",
                (0, 0),
                cable=cable,
            )
            add_text(msp, label, (15, exit_y + 5.0), height=2.8, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)

    if len(draw_pairs) > 1:
        add_text(msp, f"面板合并组：{draw_pairs[0][0].panel_group}  共{len(draw_pairs)}条", (275, 325), height=3.0, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
        for index, (pair_olt, pair_termination, jumper_model) in enumerate(draw_pairs):
            column = index // 10
            line = index % 10
            add_text(
                msp,
                f"{pair_olt.jump_id or index + 1}: {endpoint_label(pair_olt)} → {endpoint_label(pair_termination)} / {jumper_model}"
                + (f" / {_downstream_label(pair_termination)}" if pair_termination.connection else ""),
                (275 + column * 265, 310 - line * 9.5),
                height=2.45,
                layer="JUMPER_TEXT",
                align=TextEntityAlignment.MIDDLE_LEFT,
            )
    else:
        add_text(msp, endpoint_label(olt), (PON_DETAIL_INSERT[0], 466), height=3.2, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
        if termination:
            add_text(msp, endpoint_label(termination), (ODU_DETAIL_INSERT[0], ODU_DETAIL_INSERT[1] - 8), height=3.0, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_legend(msp, 55, 82)
    normalize_blue_to_white(doc)
    return doc


def build_access_equipment_room(
    rows: list[InputRow],
    equipment: InputRow | None = None,
) -> ezdxf.document.Drawing:
    """Draw an 8600/big-customer uplink rack beside its ODF/combined rack.

    The layout follows the user's field drawing: one enlarged 72-core ODU at
    the top, the complete 8×72-core termination rack on the left, and a slim
    equipment cabinet on the right with the active device near the bottom.
    """
    equipment = equipment or next(row for row in rows if row.endpoint_type in ACCESS_EQUIPMENT_TYPES)
    access_pairs = [
        pair
        for pair in _local_pairs(rows, ACCESS_EQUIPMENT_TYPES, {"ODF", "综合架"})
        if pair[0].endpoint_type == equipment.endpoint_type
        and pair[0].p1 == equipment.p1
        and pair[0].p2 == equipment.p2
    ]
    effective_ids = _effective_jump_ids(rows)
    row_jump_ids = {id(row): jump_id for row, jump_id in zip(rows, effective_ids)}
    termination = access_pairs[0][1] if access_pairs else next((row for row in rows if row.endpoint_type in {"ODF", "综合架"}), None)
    doc = new_document()
    build_odu72_block(doc)
    rack_label = ""
    if termination:
        rack_label = f"{'ODF' if termination.endpoint_type == 'ODF' else '综合架'}{termination.p1 or '1'}"
        build_odf_block(doc, block_name="ACCESS_TERMINATION_RACK", rack_label=rack_label)

    msp = doc.modelspace()
    equipment_title = "瑞斯康达8600" if equipment.endpoint_type == "8600" else "大客户上联设备"
    room_name = equipment.location_name if equipment.location_name.endswith("机房") else f"{equipment.location_name}机房"
    add_frame(
        msp,
        f"{room_name}设备跳纤面板图",
        f"{equipment_title}与配线架合并显示",
        "V22-MR-ACCESS-001",
    )

    if termination:
        msp.add_blockref("ODU72_PANEL", ODU_DETAIL_INSERT, dxfattribs={"layer": "DEVICE"})
        msp.add_blockref("ACCESS_TERMINATION_RACK", ODF_INSERT, dxfattribs={"layer": "RACK"})

    cabinet_x, cabinet_y = 430.0, 125.0
    cabinet_w, cabinet_h = 190.0, 330.0
    rect(msp, cabinet_x, cabinet_y, cabinet_w, cabinet_h, layer="RACK", lineweight=35)
    rect(msp, cabinet_x + 7, cabinet_y + 7, cabinet_w - 14, cabinet_h - 14, layer="RACK")
    rail_left, rail_right = cabinet_x + 18.0, cabinet_x + cabinet_w - 18.0
    msp.add_line((rail_left, cabinet_y + 12), (rail_left, cabinet_y + cabinet_h - 12), dxfattribs={"layer": "RACK"})
    msp.add_line((rail_right, cabinet_y + 12), (rail_right, cabinet_y + cabinet_h - 12), dxfattribs={"layer": "RACK"})
    for hole_index in range(24):
        hole_y = cabinet_y + 18 + hole_index * 12.5
        for rail_x in (rail_left, rail_right):
            msp.add_circle((rail_x, hole_y), 0.9, dxfattribs={"layer": "PORT"})

    device_y = cabinet_y + 52.0
    rect(msp, cabinet_x + 18, device_y, cabinet_w - 36, 32, layer="DEVICE", lineweight=25)
    add_text(msp, equipment_title, (cabinet_x + cabinet_w / 2, device_y + 17), height=4.0, layer="TITLE")
    add_text(msp, endpoint_label(equipment), (cabinet_x + cabinet_w / 2, device_y - 10), height=3.0, layer="JUMPER_TEXT")
    device_port = (cabinet_x + 18, device_y + 16)
    solid_marker(msp, device_port, 1.8)

    if termination:
        odu = min(8, max(1, _int(termination.p2)))
        core = min(72, max(1, _int(termination.p3)))
        tray, tray_core = _core_address(core)
        detail_point = odu_port_center(ODU_DETAIL_INSERT, tray, tray_core)
        rack_point = odf_tray_connection(odu)
        solid_marker(msp, detail_point, 1.8)
        solid_marker(msp, rack_point, 1.8)
        add_text(
            msp,
            endpoint_label(termination),
            (ODU_DETAIL_INSERT[0], ODU_DETAIL_INSERT[1] - 8),
            height=3.0,
            layer="JUMPER_TEXT",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )
        mapping_y = 462.0
        add_route(
            msp,
            [detail_point, (detail_point[0], mapping_y), (rack_point[0] + 24, mapping_y), (rack_point[0] + 24, rack_point[1]), rack_point],
            f"ODU{odu}端口对应",
            ((detail_point[0] + rack_point[0]) / 2, mapping_y - 7),
            internal=True,
        )

        equipment_index = rows.index(equipment)
        termination_index = rows.index(termination)
        if equipment_index < termination_index:
            jumper_model = equipment.connection
        else:
            jumper_model = termination.connection
        jumper_model = jumper_model or equipment.connection or termination.connection or "FC-SC-3M"
        lane_x = 340.0
        add_route(
            msp,
            [rack_point, (lane_x, rack_point[1]), (lane_x, device_port[1]), device_port],
            jumper_model if len(access_pairs) <= 1 else "",
            (lane_x + 8, (rack_point[1] + device_port[1]) / 2),
        )
        for pair_index, (_, extra_termination, extra_model) in enumerate(access_pairs[1:], start=1):
            extra_core = min(72, max(1, _int(extra_termination.p3)))
            extra_tray, extra_tray_core = _core_address(extra_core)
            extra_detail_point = odu_port_center(ODU_DETAIL_INSERT, extra_tray, extra_tray_core)
            solid_marker(msp, extra_detail_point, 1.8)
            extra_mapping_y = mapping_y - pair_index * min(3.5, 50.0 / max(1, len(access_pairs) - 1))
            extra_mapping_x = rack_point[0] + 24.0 + pair_index * 3.0
            add_route(
                msp,
                [extra_detail_point, (extra_detail_point[0], extra_mapping_y), (extra_mapping_x, extra_mapping_y), (extra_mapping_x, rack_point[1]), rack_point],
                "",
                (0, 0),
                internal=True,
            )
            extra_lane_x = lane_x + pair_index * 5.0
            add_route(
                msp,
                [rack_point, (extra_lane_x, rack_point[1]), (extra_lane_x, device_port[1]), device_port],
                "",
                (0, 0),
            )
        if len(access_pairs) > 1:
            add_text(msp, f"面板合并组：{equipment.panel_group}  共{len(access_pairs)}条", (260, 330), height=3.0, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
            for pair_index, (pair_equipment, pair_termination, pair_model) in enumerate(access_pairs):
                column = pair_index // 10
                line = pair_index % 10
                add_text(
                    msp,
                    f"{pair_equipment.jump_id or pair_index + 1}: {endpoint_label(pair_equipment)} → {endpoint_label(pair_termination)} / {pair_model}",
                    (260 + column * 270, 315 - line * 9.0),
                    height=2.35,
                    layer="JUMPER_TEXT",
                    align=TextEntityAlignment.MIDDLE_LEFT,
                )
        for pair_index, (pair_equipment, pair_termination, _) in enumerate(access_pairs or [(equipment, termination, jumper_model)]):
            if pair_termination is None or not pair_termination.connection:
                continue
            downstream_total = sum(1 for _, item, _ in (access_pairs or [(equipment, termination, jumper_model)]) if item is not None and item.connection)
            downstream_index = sum(
                1
                for _, prior, _ in (access_pairs or [(equipment, termination, jumper_model)])[:pair_index]
                if prior is not None and prior.connection
            )
            exit_y = _exit_lane_y(downstream_index, downstream_total)
            exit_x = 18.0 + downstream_index * min(4.0, 55.0 / max(1, downstream_total - 1))
            add_route(
                msp,
                [(8, exit_y), (exit_x, exit_y), (exit_x, rack_point[1]), rack_point],
                "",
                (0, 0),
                cable="光缆" in pair_termination.connection,
            )
            add_text(
                msp,
                _downstream_label(pair_termination, row_jump_ids.get(id(pair_termination), pair_equipment.jump_id)),
                (15, exit_y + 5.0),
                height=2.8,
                layer="CABLE_TEXT",
                align=TextEntityAlignment.MIDDLE_LEFT,
            )
        if termination.upstream:
            add_text(msp, f"至上联位置：{termination.upstream}", (rack_point[0] + 65, rack_point[1] - 5), height=3.0, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)

    if equipment.upstream:
        add_text(msp, f"设备上联：{equipment.upstream}", (cabinet_x + cabinet_w + 18, device_port[1]), height=3.0, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_legend(msp, 55, 82)
    normalize_blue_to_white(doc)
    return doc


def build_optical_cabinet_page(rows: list[InputRow]) -> ezdxf.document.Drawing:
    if any(row.p1.upper() not in {"A", "B"} for row in rows):
        return build_multi_face_optical_cabinet(rows)
    jump_pairs = [
        (a, b)
        for a, b in zip(rows, rows[1:])
        if not b.jump_id and a.connection and "光缆" not in a.connection
    ]
    records: list[JumpRecord] = []
    for a, b in jump_pairs:
        records.append(JumpRecord(
            enabled=True,
            serial=a.jump_id or f"Excel{a.excel_row}",
            node_name=a.location_name,
            endpoint_a=Endpoint(a.p1.upper(), _int(a.p2), _int(a.p3)),
            jumper_model=a.connection,
            endpoint_b=Endpoint(b.p1.upper(), _int(b.p2), _int(b.p3)),
            cabinet_size="576芯",
            note_a=f" / 来自{a.upstream}" if a.upstream else "",
            note_b=f" / 至{b.downstream}" if b.downstream else "",
        ))
    if not records:
        # A single optical-cabinet endpoint is still shown as a marked self record.
        a = rows[0]
        endpoint = Endpoint(a.p1.upper(), _int(a.p2), _int(a.p3))
        records.append(JumpRecord(True, a.jump_id or f"Excel{a.excel_row}", a.location_name, endpoint, a.connection or "端口", endpoint))
    doc = build_optical_cabinet(records)
    add_layer(doc, "OPTICAL_CABLE", 7, 70)
    add_layer(doc, "CABLE_TEXT", 7, 25)
    msp = doc.modelspace()
    effective_ids = _effective_jump_ids(rows)
    downstream_rows = [
        (row_index, row, effective_ids[row_index])
        for row_index, row in enumerate(rows)
        if row.connection and "光缆" in row.connection and row.downstream
    ]
    for exit_index, (row_index, row, jump_id) in enumerate(downstream_rows):
        point = core_center(Endpoint(row.p1.upper(), _int(row.p2), _int(row.p3)))
        if row.p1.upper() == "A":
            exit_x = 15.0 - exit_index * 4.0
            text_x = 8.0
            align = TextEntityAlignment.MIDDLE_LEFT
        else:
            exit_x = 405.0 + exit_index * 4.0
            text_x = 412.0
            align = TextEntityAlignment.MIDDLE_RIGHT
        exit_y = point[1] + 3.2 + exit_index * 2.8
        add_route(
            msp,
            [point, (point[0], exit_y), (exit_x, exit_y)],
            "",
            (0, 0),
            cable=True,
        )
        add_text(
            msp,
            _downstream_label(row, jump_id),
            (text_x, exit_y + 4.0),
            height=2.8,
            layer="CABLE_TEXT",
            align=align,
        )
    normalize_blue_to_white(doc)
    return doc


def build_multi_face_optical_cabinet(rows: list[InputRow]) -> ezdxf.document.Drawing:
    """Draw extended face names in the same 12-core-tray style as A/B cabinets."""
    doc = new_document()
    msp = doc.modelspace()
    first = rows[0]
    faces = [face for face in OPTICAL_FACE_ORDER if any(row.p1.upper() == face for row in rows)]
    page_width, page_height = 420.0, 297.0
    rect(msp, 5, 5, page_width - 10, page_height - 10, layer="RACK", lineweight=25)
    add_text(msp, first.location_name, (page_width / 2, 285), height=7.0, layer="TITLE")
    add_text(msp, "绿色实心：已使用芯    绿色折线：跳纤", (page_width / 2, 13), height=4.0, layer="TITLE")

    panel_gap = 72.0 if len(faces) <= 2 else 10.0
    panel_width = 128.0 if len(faces) <= 2 else (390.0 - panel_gap * (len(faces) - 1)) / len(faces)
    total_width = len(faces) * panel_width + max(0, len(faces) - 1) * panel_gap
    start_x = (page_width - total_width) / 2
    panel_y, panel_height = 48.0, 228.0
    centers: dict[tuple[str, int, int], tuple[float, float]] = {}
    face_bounds: dict[str, tuple[float, float]] = {}
    for face_index, face in enumerate(faces):
        x = start_x + face_index * (panel_width + panel_gap)
        face_bounds[face] = (x, x + panel_width)
        rect(msp, x, panel_y, panel_width, panel_height, layer="RACK", lineweight=35)
        rect(msp, x + 4, panel_y + 4, panel_width - 8, 18, layer="RACK")
        add_text(msp, f"{face}面", (x + panel_width / 2, panel_y + 10), height=8.5, layer="TITLE")
        add_text(msp, "底    座", (x + panel_width / 2, panel_y + 20), height=4.5, layer="TITLE")
        core_start_x = x + 20
        core_gap = (panel_width - 40) / 11
        for plate in range(1, 29):
            group = (plate - 1) // 4
            py = 263.0 - (plate - 1) * 6.0 - group * 3.5
            add_text(msp, str(plate), (core_start_x - 16, py), height=3.2, layer="LABEL", align=TextEntityAlignment.MIDDLE_RIGHT)
            rect(msp, core_start_x - 6, py - 2.2, panel_width - 28, 4.4, layer="PORT", lineweight=18)
            for core in range(1, 13):
                point = (core_start_x + (core - 1) * core_gap, py)
                centers[(face, plate, core)] = point
                msp.add_circle(point, 1.9, dxfattribs={"layer": "PORT"})
                msp.add_circle(point, 1.15, dxfattribs={"layer": "PORT"})
            add_text(msp, "01", (core_start_x - 7.5, py), height=2.8, layer="LABEL", align=TextEntityAlignment.MIDDLE_RIGHT)
            add_text(msp, "12", (core_start_x + (11 * core_gap) + 7.5, py), height=2.8, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)

    used_points: list[tuple[float, float]] = []
    for row in rows:
        point = centers[(row.p1.upper(), _int(row.p2), _int(row.p3))]
        used_points.append(point)
        solid_marker(msp, point, 1.8)

    corridor_counts: dict[tuple[str, ...], int] = {}
    labelled_rows: set[int] = set()
    for index, (row, next_row) in enumerate(zip(rows, rows[1:])):
        if next_row.jump_id or not row.connection:
            continue
        start, end = used_points[index], used_points[index + 1]
        cable = "光缆" in row.connection
        start_face = row.p1.upper()
        end_face = next_row.p1.upper()
        if start_face == end_face:
            left, right = face_bounds[start_face]
            use_right = page_width - right >= left
            side = "right" if use_right else "left"
            corridor_key = (start_face, side)
            lane_index = corridor_counts.get(corridor_key, 0)
            corridor_counts[corridor_key] = lane_index + 1
            direction = 1.0 if use_right else -1.0
            boundary = right if use_right else left
            route_x = boundary + direction * (10.0 + lane_index * 10.0)
        else:
            start_left, start_right = face_bounds[start_face]
            end_left, end_right = face_bounds[end_face]
            left_face, right_face = (
                (start_face, end_face)
                if start_left <= end_left
                else (end_face, start_face)
            )
            corridor_key = (left_face, right_face, "gap")
            lane_index = corridor_counts.get(corridor_key, 0)
            corridor_counts[corridor_key] = lane_index + 1
            gap_left = face_bounds[left_face][1]
            gap_right = face_bounds[right_face][0]
            route_x = (gap_left + gap_right) / 2 + (lane_index - 0.5) * 8.0
            direction = 1.0
        label = row.connection + (f"至{row.downstream}" if cable and row.downstream else "")
        start_escape_y = start[1] + 3.2
        end_escape_y = end[1] + 3.2
        add_route(
            msp,
            [
                start,
                (start[0], start_escape_y),
                (route_x, start_escape_y),
                (route_x, end_escape_y),
                (end[0], end_escape_y),
                end,
            ],
            "",
            (route_x, 0),
            cable=cable,
        )
        text_x = route_x + direction * 4.0
        text_align = TextEntityAlignment.MIDDLE_LEFT if direction > 0 else TextEntityAlignment.MIDDLE_RIGHT
        middle_y = (start_escape_y + end_escape_y) / 2
        start_outward = 1.0 if start[1] >= middle_y else -1.0
        start_note_y = start_escape_y + start_outward * 4.5
        end_note_y = end_escape_y - start_outward * 4.5
        add_text(
            msp,
            label,
            (text_x, middle_y),
            height=4.0,
            layer="CABLE_TEXT" if cable else "JUMPER_TEXT",
            align=text_align,
        )
        if index not in labelled_rows:
            add_text(msp, endpoint_label(row), (text_x, start_note_y), height=3.2, layer="JUMPER_TEXT", align=text_align)
            labelled_rows.add(index)
        if index + 1 not in labelled_rows:
            add_text(msp, endpoint_label(next_row), (text_x, end_note_y), height=3.2, layer="JUMPER_TEXT", align=text_align)
            labelled_rows.add(index + 1)

    # Unconnected marked endpoints still get an external callout instead of text over the tray grid.
    for index, (row, point) in enumerate(zip(rows, used_points)):
        if index in labelled_rows:
            continue
        left, right = face_bounds[row.p1.upper()]
        use_right = page_width - right >= left
        direction = 1.0 if use_right else -1.0
        callout_x = (right + 10.0) if use_right else (left - 10.0)
        align = TextEntityAlignment.MIDDLE_LEFT if use_right else TextEntityAlignment.MIDDLE_RIGHT
        escape_y = point[1] + 3.2
        msp.add_lwpolyline(
            [point, (point[0], escape_y), (callout_x, escape_y)],
            dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 25},
        )
        add_text(msp, endpoint_label(row), (callout_x + direction * 4.0, escape_y + 4.5), height=3.2, layer="JUMPER_TEXT", align=align)
    effective_ids = _effective_jump_ids(rows)
    downstream_rows = [
        (index, row, effective_ids[index])
        for index, row in enumerate(rows)
        if row.connection and "光缆" in row.connection and row.downstream
    ]
    for exit_index, (row_index, row, jump_id) in enumerate(downstream_rows):
        point = used_points[row_index]
        left, right = face_bounds[row.p1.upper()]
        use_right = page_width - right >= left
        direction = 1.0 if use_right else -1.0
        exit_x = (right + 12.0 + exit_index * 8.0) if use_right else (left - 12.0 - exit_index * 8.0)
        exit_y = point[1] + 3.2 + exit_index * 2.8
        add_route(msp, [point, (point[0], exit_y), (exit_x, exit_y)], "", (0, 0), cable=True)
        add_text(
            msp,
            _downstream_label(row, jump_id),
            (exit_x + direction * 4.0, exit_y + 4.0),
            height=3.2,
            layer="CABLE_TEXT",
            align=TextEntityAlignment.MIDDLE_LEFT if use_right else TextEntityAlignment.MIDDLE_RIGHT,
        )
    normalize_blue_to_white(doc)
    return doc


def _draw_splitter_body(msp, x: float, y: float, model: str) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    count = splitter_count(model)
    rect(msp, x, y, 300, 96, layer="BOARD", lineweight=25)
    add_text(msp, f"{model}（横向端口）", (x + 150, y + 82), height=3.5, layer="TITLE")
    in_point = (x + 20, y + 50)
    msp.add_circle(in_point, 3, dxfattribs={"layer": "PORT"})
    add_text(msp, "IN", (x + 20, y + 34), height=2.5, layer="LABEL")
    start, usable = x + 62, 220
    points = []
    for index in range(count):
        px = start + (usable * index / max(1, count - 1))
        point = (px, y + 24)
        points.append(point)
        msp.add_circle(point, 2.0, dxfattribs={"layer": "PORT"})
        if count <= 16 or index in {0, count - 1}:
            add_text(msp, str(index + 1), (px, y + 10), height=1.7, layer="LABEL")
    return in_point, points


def _draw_splitter(msp, x: float, y: float, model: str, side: str, selected: int) -> tuple[float, float]:
    in_point, points = _draw_splitter_body(msp, x, y, model)
    count = len(points)
    chosen = in_point if side.upper() == "IN" else points[min(max(selected, 1), count) - 1]
    solid_marker(msp, chosen, 1.8)
    return chosen


def build_merged_location_panel(rows: list[InputRow]) -> ezdxf.document.Drawing:
    """Draw 2–20 same-route jumpers on one generic device/location panel."""
    first = rows[0]
    doc = new_document()
    msp = doc.modelspace()
    capacity = distribution_box_capacity(rows, first.location_name) if first.location_type == "分纤箱" else None
    location_label = f"{first.location_name} / {capacity}芯分纤箱" if capacity else f"{first.location_name} / {first.location_type}"
    connections = [
        (index, row, next_row)
        for index, (row, next_row) in enumerate(zip(rows, rows[1:]))
        if not next_row.jump_id and row.connection
    ]
    effective_ids = _effective_jump_ids(rows)
    downstream_rows = [
        (row_index, row, effective_ids[row_index])
        for row_index, row in enumerate(rows)
        if row.connection and row.downstream
    ]
    add_frame(msp, f"{first.location_name}{first.location_type}跳纤面板图", f"合并绘制{len(connections)}条", "V30-MERGED-PANEL-001")
    rect(msp, 55, 115, 731, 385, layer="RACK", lineweight=35)
    add_text(msp, location_label, (420.5, 480), height=5.0, layer="TITLE")

    def physical_key(row: InputRow) -> tuple[str, str, str]:
        if row.endpoint_type == "分光器":
            return row.endpoint_type, row.p1, ""
        if row.endpoint_type == "熔纤盘":
            return row.endpoint_type, row.p2.upper(), ""
        if row.endpoint_type in {"ODF", "综合架"}:
            return row.endpoint_type, row.p1, row.p2
        return row.endpoint_type, row.p1, row.p2

    units: OrderedDict[tuple[str, str, str], list[int]] = OrderedDict()
    for index, row in enumerate(rows):
        units.setdefault(physical_key(row), []).append(index)
    unit_count = len(units)
    points: list[tuple[float, float] | None] = [None] * len(rows)
    for unit_index, member_indexes in enumerate(units.values()):
        center_x = 195 + unit_index * (450 / max(1, unit_count - 1)) if unit_count > 1 else 420
        representative = rows[member_indexes[0]]
        if representative.endpoint_type == "分光器":
            body_x = center_x - 150
            in_point, out_points = _draw_splitter_body(msp, body_x, 270, representative.p1)
            for member_index in member_indexes:
                member = rows[member_index]
                point = in_point if member.p2.upper() == "IN" else out_points[min(max(_int(member.p3), 1), len(out_points)) - 1]
                points[member_index] = point
                solid_marker(msp, point, 1.8)
        elif representative.endpoint_type in {"熔纤盘", "ODF", "综合架"}:
            width = 190.0
            tray_x = center_x - width / 2
            tray_name = representative.p2 or "A"
            draw_fusion_tray(msp, tray_x, 300, tray_name, used_core=(_int(representative.p3) - 1) % 12 + 1, width=width)
            gap = (width - 78) / 11
            for member_index in member_indexes:
                member = rows[member_index]
                local_core = (_int(member.p3) - 1) % 12 + 1
                point = (tray_x + 42 + (local_core - 1) * gap, 328.0)
                points[member_index] = point
                solid_marker(msp, point, 2.0)
        elif representative.endpoint_type == "用户设备":
            rect(msp, center_x - 75, 290, 150, 105, layer="DEVICE", lineweight=25)
            add_text(msp, representative.p1 or "用户设备", (center_x, 355), height=4.0, layer="TITLE")
            point = (center_x - 75, 320)
            for member_index in member_indexes:
                points[member_index] = point
                solid_marker(msp, point, 2.0)
        else:
            rect(msp, center_x - 80, 300, 160, 85, layer="DEVICE", lineweight=25)
            add_text(msp, endpoint_label(representative), (center_x, 343), height=3.0, layer="TITLE")
            point = (center_x, 300)
            for member_index in member_indexes:
                points[member_index] = point
                solid_marker(msp, point, 2.0)

    for route_index, (row_index, row, next_row) in enumerate(connections):
        start, end = points[row_index], points[row_index + 1]
        if start is None or end is None:
            continue
        route_y = 205.0 - route_index * (76.0 / max(1, len(connections) - 1)) if len(connections) > 1 else 155.0
        add_route(
            msp,
            [start, (start[0], route_y), (end[0], route_y), end],
            row.connection if len(connections) <= 3 else "",
            ((start[0] + end[0]) / 2, route_y + 5),
            cable="光缆" in row.connection,
        )

    for exit_index, (row_index, row, jump_id) in enumerate(downstream_rows):
        point = points[row_index]
        if point is None:
            continue
        use_left = point[0] <= 420.5
        direction = -1.0 if use_left else 1.0
        exit_x = 68.0 if use_left else 773.0
        lane_y = 260.0 - exit_index * (125.0 / max(1, len(downstream_rows) - 1)) if len(downstream_rows) > 1 else 235.0
        escape_x = point[0] + direction * (20.0 + exit_index * 4.0)
        add_route(
            msp,
            [point, (escape_x, point[1]), (escape_x, lane_y), (exit_x, lane_y)],
            "",
            (0, 0),
            cable="光缆" in row.connection,
        )
        add_text(
            msp,
            _downstream_label(row, jump_id),
            (exit_x + direction * 4.0, lane_y + 5.0),
            height=2.5,
            layer="CABLE_TEXT",
            align=TextEntityAlignment.MIDDLE_RIGHT if use_left else TextEntityAlignment.MIDDLE_LEFT,
        )

    add_text(msp, f"面板合并组：{first.panel_group}  共{len(connections)}条", (75, 462), height=3.0, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
    for schedule_index, (_, row, next_row) in enumerate(connections):
        column = schedule_index // 10
        line = schedule_index % 10
        add_text(
            msp,
            f"{row.jump_id or schedule_index + 1}: {endpoint_label(row)} → {endpoint_label(next_row)} / {row.connection}"
            + (f" / {_downstream_label(next_row)}" if next_row.connection and next_row.downstream else ""),
            (75 + column * 355, 448 - line * 8.5),
            height=2.35,
            layer="JUMPER_TEXT",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )
    add_legend(msp, 105, 82)
    normalize_blue_to_white(doc)
    return doc


def build_location_panel(rows: list[InputRow]) -> ezdxf.document.Drawing:
    if sum(1 for row in rows if row.jump_id) > 1:
        return build_merged_location_panel(rows)
    first = rows[0]
    capacity = (
        distribution_box_capacity(rows, first.location_name)
        if first.location_type == "分纤箱"
        else None
    )
    location_label = (
        f"{first.location_name} / {capacity}芯分纤箱"
        if capacity
        else f"{first.location_name} / {first.location_type}"
    )
    doc = new_document()
    msp = doc.modelspace()
    add_frame(msp, f"{first.location_name}{first.location_type}跳纤面板图", "完全按输入端点顺序及H列连接关系绘制", "V12-PANEL-001")
    rect(msp, 55, 115, 731, 385, layer="RACK", lineweight=35)
    add_text(msp, location_label, (420.5, 480), height=5.0, layer="TITLE")

    # Consecutive IN/OUT rows with the same splitter model describe one
    # physical splitter. Treat them as one visual unit so two 300-mm bodies
    # cannot overlap, while retaining one connection point for each Excel row.
    visual_groups: list[list[int]] = []
    index = 0
    while index < len(rows):
        row = rows[index]
        if (
            index + 1 < len(rows)
            and row.endpoint_type == "分光器"
            and row.p2.upper() == "IN"
            and rows[index + 1].endpoint_type == "分光器"
            and rows[index + 1].p2.upper() == "OUT"
            and rows[index + 1].p1 == row.p1
        ):
            visual_groups.append([index, index + 1])
            index += 2
        else:
            visual_groups.append([index])
            index += 1

    points: list[tuple[float, float] | None] = [None] * len(rows)
    group_count = len(visual_groups)
    group_centers: dict[int, float] = {}
    for group_index, member_indexes in enumerate(visual_groups):
        x = 180 + group_index * (480 / max(1, group_count - 1)) if group_count > 1 else 420
        for member_index in member_indexes:
            group_centers[member_index] = x
        row = rows[member_indexes[0]]
        if len(member_indexes) == 2:
            out_row = rows[member_indexes[1]]
            in_point, output_points = _draw_splitter_body(msp, x - 150, 255, row.p1)
            out_point = output_points[min(max(_int(out_row.p3), 1), len(output_points)) - 1]
            points[member_indexes[0]] = in_point
            points[member_indexes[1]] = out_point
            solid_marker(msp, in_point, 1.8)
            solid_marker(msp, out_point, 1.8)
            add_text(msp, f"IN端 / OUT{_int(out_row.p3):02d}端（同一台分光器）", (x, 240), height=2.8, layer="JUMPER_TEXT")
        elif row.endpoint_type in {"熔纤盘", "ODF", "综合架"}:
            tray = row.p2 or "A"
            core = _int(row.p3)
            point = draw_fusion_tray(msp, x if group_count == 1 else x - 70, 300, tray, used_core=min(12, core), width=140)
            add_text(msp, endpoint_label(row), (x, 288), height=2.8, layer="JUMPER_TEXT")
            points[member_indexes[0]] = point
        elif row.endpoint_type == "分光器":
            point = _draw_splitter(msp, x if group_count == 1 else x - 150, 255, row.p1, row.p2, _int(row.p3))
            add_text(msp, endpoint_label(row), (x, 240), height=2.8, layer="JUMPER_TEXT")
            points[member_indexes[0]] = point
        elif row.endpoint_type == "用户设备":
            rect(msp, x - 75, 290, 150, 105, layer="DEVICE", lineweight=25)
            add_text(msp, row.p1 or "用户设备", (x, 355), height=4.0, layer="TITLE")
            add_text(msp, f"{row.p2 or 'IN'}口", (x, 330), height=3.0, layer="LABEL")
            point = (x - 75, 320)
            solid_marker(msp, point, 2.0)
            points[member_indexes[0]] = point
        else:
            rect(msp, x - 70, 300, 140, 85, layer="DEVICE", lineweight=25)
            add_text(msp, endpoint_label(row), (x, 343), height=3.0, layer="TITLE")
            point = (x, 300)
            solid_marker(msp, point, 2.0)
            points[member_indexes[0]] = point
        for member_index in member_indexes:
            member = rows[member_index]
            if member.upstream:
                add_text(msp, f"至上联：{member.upstream}", (x, 220), height=2.5, layer="CABLE_TEXT")
            if member.downstream:
                add_text(msp, f"至下联：{member.downstream}", (x, 207), height=2.5, layer="CABLE_TEXT")

    paired_internal = {
        members[0]
        for members in visual_groups
        if len(members) == 2
    }
    external_connections = [
        index
        for index, row in enumerate(rows[:-1])
        if row.connection and index not in paired_internal
    ]
    external_order = {row_index: order for order, row_index in enumerate(external_connections)}
    for index, (row, next_row) in enumerate(zip(rows, rows[1:])):
        start = points[index]
        end = points[index + 1]
        if start is None or end is None:
            continue
        if index in paired_internal:
            bend_x = min(start[0], end[0]) + 24.0
            add_route(
                msp,
                [start, (bend_x, start[1]), (bend_x, end[1]), end],
                "分光器内部光路",
                ((bend_x + end[0]) / 2, end[1] + 8),
                internal=True,
            )
        elif row.connection:
            cable = "光缆" in row.connection
            order = external_order[index]
            if len(external_connections) == 1:
                route_y = 155.0
            else:
                route_y = 180.0 - order * 45.0 / (len(external_connections) - 1)
            add_route(msp, [start, (start[0], route_y), (end[0], route_y), end], row.connection, ((start[0] + end[0]) / 2, route_y + 8), cable=cable)
        elif row.endpoint_type == "分光器" and row.p2.upper() == "IN" and next_row.endpoint_type == "分光器":
            add_route(msp, [start, end], "设备内部 IN→OUT", ((start[0] + end[0]) / 2, 220), internal=True)
    add_legend(msp, 105, 82)
    normalize_blue_to_white(doc)
    return doc


def build_comprehensive_rack(rows: list[InputRow]) -> ezdxf.document.Drawing:
    rack = next(row for row in rows if row.endpoint_type in {"综合架", "ODF"})
    splitter = next((row for row in rows if row.endpoint_type == "分光器"), None)
    rack_kind = "ODF架" if rack.endpoint_type == "ODF" else "综合架"
    rack_label = f"{'ODF' if rack.endpoint_type == 'ODF' else '综合架'}{rack.p1 or '1'}"
    odu = min(8, max(1, _int(rack.p2)))
    core = min(72, max(1, _int(rack.p3)))
    detail_odu = 1 if splitter else odu
    doc = new_document()
    rack_block_name = "V20_TERMINATION_RACK"
    build_odf_block(doc, block_name=rack_block_name, rack_label=rack_label)
    splitter_rack_local: tuple[float, float] | None = None
    if splitter:
        # Show the physical splitter location in the full rack overview too.
        # ODU1 is the uppermost 27 mm module; its last tray (F) is reserved.
        rack_block = doc.blocks[rack_block_name]
        odu1_y = ODF_HEIGHT - 78.0
        rect(rack_block, 27, odu1_y + 2.0, 142, 6.0, layer="BOARD", lineweight=25)
        add_text(rack_block, f"F盘：{splitter.p1}（分光器占用）", (98, odu1_y + 5.0), height=2.2, layer="TITLE")
        in_local = (35.0, odu1_y + 5.0)
        out_local = (160.0, odu1_y + 5.0)
        rack_block.add_circle(in_local, 1.4, dxfattribs={"layer": "PORT"})
        rack_block.add_circle(out_local, 1.4, dxfattribs={"layer": "PORT"})
        add_text(rack_block, "IN", (in_local[0], in_local[1] + 4.2), height=1.2, layer="LABEL")
        out_port = max(1, _int(splitter.p3)) if splitter.p2.upper() == "OUT" else 1
        add_text(rack_block, f"OUT{out_port:02d}", (out_local[0], out_local[1] + 4.2), height=1.2, layer="LABEL")
        splitter_rack_local = in_local if splitter.p2.upper() == "IN" else out_local

    detail_width, detail_height = 225.0, 68.0
    start_x, start_y, x_gap, y_gap = 39.0, 49.0, 14.2, 7.6
    splitter_count_value = splitter_count(splitter.p1) if splitter else 0

    def build_odu_detail(block_name: str, odu_number: int, installed_splitter: InputRow | None) -> None:
        detail = doc.blocks.new(block_name)
        rect(detail, 0, 0, detail_width, detail_height, layer="DEVICE", lineweight=25)
        add_text(detail, f"72芯 ODU{odu_number}端口盘", (detail_width / 2, detail_height - 5), height=3.5, layer="LABEL")
        installed_count = splitter_count(installed_splitter.p1) if installed_splitter else 0
        for tray_index, tray_name in enumerate("ABCDEF"):
            py = start_y - tray_index * y_gap
            add_text(detail, tray_name, (7.0, py), height=2.8, layer="LABEL")
            add_text(detail, f"{tray_index * 12 + 1:02d}", (15.0, py), height=2.2, layer="LABEL")
            if installed_splitter and tray_name == "F":
                rect(detail, 31, py - 3.4, 184, 6.8, layer="BOARD", lineweight=18)
                in_x = 37.0
                detail.add_circle((in_x, py), 1.45, dxfattribs={"layer": "PORT"})
                add_text(detail, "IN", (in_x, py + 4.7), height=1.35, layer="LABEL")
                for port_index in range(installed_count):
                    px = 52 + port_index * 157 / max(1, installed_count - 1)
                    detail.add_circle((px, py), 0.72, dxfattribs={"layer": "PORT"})
                    if installed_count <= 16 or port_index in {0, installed_count - 1}:
                        add_text(detail, str(port_index + 1), (px, py - 4.5), height=1.05, layer="LABEL")
                add_text(detail, f"ODU1-F盘 {installed_splitter.p1}", (151, py + 4.7), height=1.35, layer="TITLE")
            else:
                rect(detail, 31.0, py - 3.35, 174.0, 6.7, layer="PORT", lineweight=18)
                for core_index in range(12):
                    px = start_x + core_index * x_gap
                    detail.add_circle((px, py), 2.15, dxfattribs={"layer": "PORT"})
                    detail.add_circle((px, py), 1.25, dxfattribs={"layer": "PORT"})
                add_text(detail, f"{tray_index * 12 + 12:02d}", (detail_width - 7.0, py), height=2.2, layer="LABEL", align=TextEntityAlignment.MIDDLE_RIGHT)

    # Do not draw a standalone splitter enlargement. When the splitter is in
    # ODU1-F and the actual endpoint is in another ODU, draw both ODU details
    # and show the pigtail directly between the two enlarged ODU panels.
    detail_name = "V20_TERMINATION_ODU_DETAIL"
    build_odu_detail(detail_name, detail_odu, splitter)
    current_detail_name = "V20_CURRENT_ODU_DETAIL" if splitter and odu != 1 else None
    if current_detail_name:
        build_odu_detail(current_detail_name, odu, None)

    msp = doc.modelspace()
    add_frame(msp, f"{rack.location_name}{rack_kind}跳纤面板图", f"{rack_kind}完整画出8个72芯ODU；分光器固定安装在ODU1-F盘（最后一盘）", "V20-MR-RACK-001")
    msp.add_blockref(rack_block_name, ODF_INSERT, dxfattribs={"layer": "RACK"})

    if current_detail_name:
        splitter_detail_insert = (335.0, 475.0)
        current_detail_insert = (590.0, 475.0)
        detail_scale = 1.0
        msp.add_blockref(detail_name, splitter_detail_insert, dxfattribs={"layer": "DEVICE"})
        msp.add_blockref(current_detail_name, current_detail_insert, dxfattribs={"layer": "DEVICE"})
        add_text(msp, "ODU1分光器安装位置缩放图", (splitter_detail_insert[0] + detail_width / 2, 551.0), height=3.0, layer="TITLE")
        add_text(msp, f"ODU{odu}端口缩放图", (current_detail_insert[0] + detail_width / 2, 551.0), height=3.0, layer="TITLE")
    else:
        splitter_detail_insert = (455.0, 365.0)
        current_detail_insert = splitter_detail_insert
        detail_scale = 1.45
        msp.add_blockref(
            detail_name,
            splitter_detail_insert,
            dxfattribs={"layer": "DEVICE", "xscale": detail_scale, "yscale": detail_scale},
        )
        add_text(
            msp,
            f"ODU{odu}端口缩放图",
            (splitter_detail_insert[0] + detail_width * detail_scale / 2, splitter_detail_insert[1] + detail_height * detail_scale + 8),
            height=3.5,
            layer="TITLE",
        )

    tray_index = (core - 1) // 12
    core_index = (core - 1) % 12
    core_point = (
        current_detail_insert[0] + (start_x + core_index * x_gap) * detail_scale,
        current_detail_insert[1] + (start_y - tray_index * y_gap) * detail_scale,
    )
    rack_point = odf_tray_connection(odu)
    solid_marker(msp, core_point, 2.0)
    solid_marker(msp, rack_point, 1.8)
    mapping_lane_y = 450.0
    add_route(
        msp,
        [core_point, (core_point[0], mapping_lane_y), (rack_point[0] + 25, mapping_lane_y), (rack_point[0] + 25, rack_point[1]), rack_point],
        f"ODU{odu}端口对应",
        ((core_point[0] + rack_point[0]) / 2, mapping_lane_y - 7),
        internal=True,
    )
    add_text(
        msp,
        f"实际占用：{endpoint_label(rack)}",
        (current_detail_insert[0] + detail_width * detail_scale / 2, current_detail_insert[1] - 9),
        height=2.8,
        layer="REFERENCE",
    )

    rack_rows = [
        row
        for row in rows
        if row.endpoint_type == rack.endpoint_type and (row.p1 or "1") == (rack.p1 or "1") and row.p2 == rack.p2
    ]
    if not splitter and len(rack_rows) > 1:
        for row_index, extra_rack in enumerate(rack_rows[1:], start=1):
            extra_core = min(72, max(1, _int(extra_rack.p3)))
            extra_tray_index = (extra_core - 1) // 12
            extra_core_index = (extra_core - 1) % 12
            extra_point = (
                current_detail_insert[0] + (start_x + extra_core_index * x_gap) * detail_scale,
                current_detail_insert[1] + (start_y - extra_tray_index * y_gap) * detail_scale,
            )
            solid_marker(msp, extra_point, 2.0)
            extra_mapping_y = mapping_lane_y - row_index * min(4.0, 55.0 / max(1, len(rack_rows) - 1))
            extra_mapping_x = rack_point[0] + 25.0 + row_index * 4.0
            add_route(
                msp,
                [extra_point, (extra_point[0], extra_mapping_y), (extra_mapping_x, extra_mapping_y), (extra_mapping_x, rack_point[1]), rack_point],
                "",
                (0, 0),
                internal=True,
            )
        add_text(msp, f"面板合并组：{rack.panel_group}  共{len(rack_rows)}条", (420, 330), height=3.0, layer="TITLE")
        for row_index, rack_row in enumerate(rack_rows):
            column = row_index // 10
            line = row_index % 10
            add_text(
                msp,
                f"{rack_row.jump_id or row_index + 1}: {endpoint_label(rack_row)}",
                (310 + column * 245, 315 - line * 9.0),
                height=2.4,
                layer="JUMPER_TEXT",
                align=TextEntityAlignment.MIDDLE_LEFT,
            )
    effective_ids = _effective_jump_ids(rows)
    row_jump_ids = {id(row): jump_id for row, jump_id in zip(rows, effective_ids)}
    downstream_rack_rows = [row for row in rack_rows if row.connection and row.downstream]
    for exit_index, exit_row in enumerate(downstream_rack_rows):
        exit_y = _exit_lane_y(exit_index, len(downstream_rack_rows))
        exit_x = 18.0 + exit_index * min(4.0, 55.0 / max(1, len(downstream_rack_rows) - 1))
        add_route(
            msp,
            [(8, exit_y), (exit_x, exit_y), (exit_x, rack_point[1]), rack_point],
            "",
            (0, 0),
            cable="光缆" in exit_row.connection,
        )
        add_text(
            msp,
            _downstream_label(exit_row, row_jump_ids.get(id(exit_row), exit_row.jump_id)),
            (15, exit_y + 5.0),
            height=2.8,
            layer="CABLE_TEXT",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )

    if splitter:
        assert splitter_rack_local is not None
        splitter_rack_point = (
            ODF_INSERT[0] + splitter_rack_local[0],
            ODF_INSERT[1] + splitter_rack_local[1],
        )
        splitter_detail_y = splitter_detail_insert[1] + (start_y - 5 * y_gap) * detail_scale
        if splitter.p2.upper() == "IN":
            splitter_detail_x = splitter_detail_insert[0] + 37.0 * detail_scale
        else:
            splitter_detail_x = splitter_detail_insert[0] + (
                52 + (_int(splitter.p3) - 1) * 157 / max(1, splitter_count_value - 1)
            ) * detail_scale
        splitter_detail_point = (splitter_detail_x, splitter_detail_y)
        solid_marker(msp, splitter_detail_point, 1.8)
        solid_marker(msp, splitter_rack_point, 1.8)
        connection_label = rack.connection or "综合架内连接"

        # Full rack view: directly connect the actual ODU to ODU1-F splitter.
        route_x = ODF_INSERT[0] + ODF_WIDTH + 25.0
        add_route(
            msp,
            [rack_point, (route_x, rack_point[1]), (route_x, splitter_rack_point[1]), splitter_rack_point],
            connection_label,
            (route_x + 8, (rack_point[1] + splitter_rack_point[1]) / 2),
        )

        # Enlarged ODU views: show the same pigtail between occupied ports.
        zoom_lane_y = 462.0 if current_detail_name else 345.0
        add_route(
            msp,
            [core_point, (core_point[0], zoom_lane_y), (splitter_detail_point[0], zoom_lane_y), splitter_detail_point],
            f"缩放图尾纤：{connection_label}",
            ((core_point[0] + splitter_detail_point[0]) / 2, zoom_lane_y - 7),
        )
    if rack.upstream:
        # Keep the destination label beside the actual cable exit of the
        # occupied ODU instead of placing it at a fixed page coordinate.
        add_text(
            msp,
            f"至上联位置：{rack.upstream}",
            (rack_point[0] + 70.0, rack_point[1] - 4.0),
            height=3.0,
            layer="CABLE_TEXT",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )
    add_legend(msp, 105, 82)
    normalize_blue_to_white(doc)
    return doc


def build_merged_internal_termination_jump(
    rows: list[InputRow],
    pairs: list[tuple[InputRow, InputRow, str]],
) -> ezdxf.document.Drawing:
    """Draw several same-route ODF/combined-rack jumpers on one rack panel."""
    first, second, _ = pairs[0]
    same_rack = first.endpoint_type == second.endpoint_type and (first.p1 or "1") == (second.p1 or "1")

    def rack_label(endpoint: InputRow) -> str:
        return f"{'ODF' if endpoint.endpoint_type == 'ODF' else '综合架'}{endpoint.p1 or '1'}"

    doc = new_document()
    build_odu72_block(doc)
    first_block = "V30_MERGED_TERMINATION_RACK_A"
    second_block = "V30_MERGED_TERMINATION_RACK_B"
    build_odf_block(doc, block_name=first_block, rack_label=rack_label(first))
    if not same_rack:
        build_odf_block(doc, block_name=second_block, rack_label=rack_label(second))
    msp = doc.modelspace()
    add_frame(msp, f"{first.location_name}ODF/综合架跳纤面板图", f"合并绘制{len(pairs)}条", "V30-MR-ODF-MERGED-001")
    if same_rack:
        rack_inserts = (ODF_INSERT, ODF_INSERT)
        detail_inserts = ((335.0, 475.0), (590.0, 475.0))
        msp.add_blockref(first_block, ODF_INSERT, dxfattribs={"layer": "RACK"})
    else:
        rack_inserts = ((55.0, 125.0), (450.0, 125.0))
        detail_inserts = ((55.0, 475.0), (450.0, 475.0))
        msp.add_blockref(first_block, rack_inserts[0], dxfattribs={"layer": "RACK"})
        msp.add_blockref(second_block, rack_inserts[1], dxfattribs={"layer": "RACK"})
    for insert in detail_inserts:
        msp.add_blockref("ODU72_PANEL", insert, dxfattribs={"layer": "DEVICE"})

    for pair_index, (left_endpoint, right_endpoint, jumper_model) in enumerate(pairs):
        pair_detail_points: list[tuple[float, float]] = []
        pair_rack_points: list[tuple[float, float]] = []
        for endpoint_index, (endpoint, insert, rack_insert) in enumerate(zip((left_endpoint, right_endpoint), detail_inserts, rack_inserts)):
            odu = min(8, max(1, _int(endpoint.p2)))
            core = min(72, max(1, _int(endpoint.p3)))
            tray, tray_core = _core_address(core)
            detail_point = odu_port_center(insert, tray, tray_core)
            tray_y = ODF_HEIGHT - 78.0 - (odu - 1) * 32.0 + 13.5
            rack_x = rack_insert[0] + ODF_WIDTH if same_rack or endpoint_index == 0 else rack_insert[0]
            rack_point = (rack_x, rack_insert[1] + tray_y)
            pair_detail_points.append(detail_point)
            pair_rack_points.append(rack_point)
            solid_marker(msp, detail_point, 1.9)
            solid_marker(msp, rack_point, 1.8)
            mapping_y = 466.0 - pair_index * min(2.6, 39.0 / max(1, len(pairs) - 1)) - endpoint_index * 1.0
            mapping_x = rack_point[0] + (22.0 + pair_index * 2.5) * (1 if same_rack or endpoint_index == 0 else -1)
            add_route(
                msp,
                [detail_point, (detail_point[0], mapping_y), (mapping_x, mapping_y), (mapping_x, rack_point[1]), rack_point],
                "",
                (mapping_x, mapping_y),
                internal=True,
            )
        rack_lane_x = (
            ODF_INSERT[0] + ODF_WIDTH + 40.0 + pair_index * 5.0
            if same_rack
            else (pair_rack_points[0][0] + pair_rack_points[1][0]) / 2 + (pair_index - (len(pairs) - 1) / 2) * 5.0
        )
        add_route(
            msp,
            [pair_rack_points[0], (rack_lane_x, pair_rack_points[0][1]), (rack_lane_x, pair_rack_points[1][1]), pair_rack_points[1]],
            "",
            (rack_lane_x, 0),
        )
        zoom_y = 462.0 - pair_index * min(3.2, 48.0 / max(1, len(pairs) - 1))
        add_route(
            msp,
            [pair_detail_points[0], (pair_detail_points[0][0], zoom_y), (pair_detail_points[1][0], zoom_y), pair_detail_points[1]],
            "",
            (0, 0),
        )
        if right_endpoint.connection and right_endpoint.downstream:
            downstream_pairs = [pair for pair in pairs if pair[1].connection and pair[1].downstream]
            downstream_index = next(index for index, pair in enumerate(downstream_pairs) if pair[1] is right_endpoint)
            exit_y = _exit_lane_y(downstream_index, len(downstream_pairs))
            exit_x = 780.0 - pair_index * min(4.0, 55.0 / max(1, len(pairs) - 1))
            add_route(
                msp,
                [pair_rack_points[1], (exit_x, pair_rack_points[1][1]), (exit_x, exit_y), (832, exit_y)],
                "",
                (0, 0),
                cable="光缆" in right_endpoint.connection,
            )
            add_text(
                msp,
                _downstream_label(right_endpoint, left_endpoint.jump_id),
                (825, exit_y + 5.0),
                height=2.8,
                layer="CABLE_TEXT",
                align=TextEntityAlignment.MIDDLE_RIGHT,
            )

    add_text(msp, f"{rack_label(first)}-ODU{first.p2}缩放图", (detail_inserts[0][0] + 112.5, 551.0), height=3.0, layer="TITLE")
    add_text(msp, f"{rack_label(second)}-ODU{second.p2}缩放图", (detail_inserts[1][0] + 112.5, 551.0), height=3.0, layer="TITLE")
    add_text(msp, f"面板合并组：{first.panel_group}  共{len(pairs)}条", (285, 340), height=3.0, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
    for index, (left_endpoint, right_endpoint, jumper_model) in enumerate(pairs):
        column = index // 10
        line = index % 10
        add_text(
            msp,
            f"{left_endpoint.jump_id or index + 1}: {endpoint_label(left_endpoint)} → {endpoint_label(right_endpoint)} / {jumper_model}"
            + (f" / {_downstream_label(right_endpoint)}" if right_endpoint.connection and right_endpoint.downstream else ""),
            (285 + column * 270, 325 - line * 9.0),
            height=2.35,
            layer="JUMPER_TEXT",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )
    add_legend(msp, 105, 82)
    normalize_blue_to_white(doc)
    return doc


def build_internal_termination_jump(rows: list[InputRow]) -> ezdxf.document.Drawing:
    """Draw one numbered jumper between two ODF/combined-rack endpoints."""
    pairs = _local_pairs(rows, {"ODF", "综合架"}, {"ODF", "综合架"})
    if len(pairs) > 1:
        return build_merged_internal_termination_jump(rows, pairs)
    endpoints = [row for row in rows if row.endpoint_type in {"ODF", "综合架"}]
    if len(endpoints) < 2:
        return build_comprehensive_rack(rows)
    first, second = endpoints[:2]
    same_rack = first.endpoint_type == second.endpoint_type and (first.p1 or "1") == (second.p1 or "1")

    def endpoint_rack_label(endpoint: InputRow) -> str:
        prefix = "ODF" if endpoint.endpoint_type == "ODF" else "综合架"
        return f"{prefix}{endpoint.p1 or '1'}"

    first_rack_label = endpoint_rack_label(first)
    second_rack_label = endpoint_rack_label(second)
    if first.endpoint_type == second.endpoint_type:
        rack_kind = "ODF架" if first.endpoint_type == "ODF" else "综合架"
    else:
        rack_kind = "ODF/综合架"
    doc = new_document()
    build_odu72_block(doc)
    first_block = "V23_INTERNAL_TERMINATION_RACK_A"
    second_block = "V23_INTERNAL_TERMINATION_RACK_B"
    build_odf_block(doc, block_name=first_block, rack_label=first_rack_label)
    if not same_rack:
        build_odf_block(doc, block_name=second_block, rack_label=second_rack_label)
    msp = doc.modelspace()
    add_frame(
        msp,
        f"{first.location_name}{rack_kind}跳纤面板图",
        f"跳纤编号：{first.jump_id or '未编号'}",
        "V23-MR-ODF-JUMPER-001",
    )
    if same_rack:
        rack_inserts = (ODF_INSERT, ODF_INSERT)
        detail_inserts = ((335.0, 475.0), (590.0, 475.0))
        msp.add_blockref(first_block, ODF_INSERT, dxfattribs={"layer": "RACK"})
    else:
        rack_inserts = ((55.0, 125.0), (450.0, 125.0))
        detail_inserts = ((55.0, 475.0), (450.0, 475.0))
        msp.add_blockref(first_block, rack_inserts[0], dxfattribs={"layer": "RACK"})
        msp.add_blockref(second_block, rack_inserts[1], dxfattribs={"layer": "RACK"})

    detail_points: list[tuple[float, float]] = []
    rack_points: list[tuple[float, float]] = []
    for endpoint_index, (endpoint, insert, rack_insert) in enumerate(zip((first, second), detail_inserts, rack_inserts)):
        odu = min(8, max(1, _int(endpoint.p2)))
        core = min(72, max(1, _int(endpoint.p3)))
        tray, tray_core = _core_address(core)
        detail_point = odu_port_center(insert, tray, tray_core)
        tray_height, tray_gap = 27.0, 5.0
        tray_y = ODF_HEIGHT - 78.0 - (odu - 1) * (tray_height + tray_gap) + tray_height / 2
        rack_x = rack_insert[0] + ODF_WIDTH if same_rack or endpoint_index == 0 else rack_insert[0]
        rack_point = (rack_x, rack_insert[1] + tray_y)
        detail_points.append(detail_point)
        rack_points.append(rack_point)
        msp.add_blockref("ODU72_PANEL", insert, dxfattribs={"layer": "DEVICE"})
        solid_marker(msp, detail_point, 1.9)
        solid_marker(msp, rack_point, 1.8)
        detail_title = f"ODU{odu}端口缩放图" if same_rack else f"{endpoint_rack_label(endpoint)}-ODU{odu}端口缩放图"
        add_text(msp, detail_title, (insert[0] + 112.5, 551.0), height=3.0, layer="TITLE")
        add_text(msp, endpoint_label(endpoint), (insert[0] + 112.5, 466.0), height=2.8, layer="REFERENCE")
        mapping_lane_y = 448.0 - endpoint_index * 11.0
        if same_rack or endpoint_index == 0:
            mapping_x = rack_point[0] + 24.0 + endpoint_index * 13.0
        else:
            mapping_x = rack_point[0] - 24.0
        add_route(
            msp,
            [detail_point, (detail_point[0], mapping_lane_y), (mapping_x, mapping_lane_y), (mapping_x, rack_point[1]), rack_point],
            f"ODU{odu}端口对应",
            ((detail_point[0] + mapping_x) / 2, mapping_lane_y - 5),
            internal=True,
        )

    jumper_model = first.connection or "FC-FC-3M"
    rack_lane_x = ODF_INSERT[0] + ODF_WIDTH + 44.0 if same_rack else (rack_points[0][0] + rack_points[1][0]) / 2
    add_route(
        msp,
        [rack_points[0], (rack_lane_x, rack_points[0][1]), (rack_lane_x, rack_points[1][1]), rack_points[1]],
        jumper_model,
        (rack_lane_x + 8, (rack_points[0][1] + rack_points[1][1]) / 2),
    )
    zoom_lane_y = 462.0
    add_route(
        msp,
        [detail_points[0], (detail_points[0][0], zoom_lane_y), (detail_points[1][0], zoom_lane_y), detail_points[1]],
        f"缩放图尾纤：{jumper_model}",
        ((detail_points[0][0] + detail_points[1][0]) / 2, zoom_lane_y - 7),
    )
    if first.upstream:
        add_text(msp, f"至上联位置：{first.upstream}", (rack_points[0][0] + 70, rack_points[0][1] - 4), height=3.0, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    if second.downstream:
        add_text(msp, f"至下联位置：{second.downstream}", (rack_points[1][0] + 70, rack_points[1][1] - 4), height=3.0, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_legend(msp, 105, 82)
    normalize_blue_to_white(doc)
    return doc


def build_mapping_summary(
    mappings: list[object],
    upstream_destination: str = "",
    in_tray: str = "A",
    in_core: int = 1,
    capacity: int = 72,
) -> ezdxf.document.Drawing:
    """Build one data-driven GPQX panel in the same layout as gpqx_template_v5."""
    first_source = mappings[0].source
    upstream_destination = first_source.upstream_destination or upstream_destination or "________"
    ratio = splitter_count(first_source.splitter_model)
    doc = new_gpqx_document()
    add_layer(doc, "SPLITTER_PORT", 7, 18)
    doc.layers.get("OPTICAL_CABLE").dxf.color = 7
    doc.layers.get("CABLE_TEXT").dxf.color = 7
    msp = doc.modelspace()
    rect(msp, 7, 7, GPQX_WIDTH - 14, GPQX_HEIGHT - 14, layer="BORDER", lineweight=35)
    add_text(msp, f"{first_source.gpqx_box} {capacity}芯分纤箱·分光器下挂OBD面板", (GPQX_WIDTH / 2, 402), height=5.0, layer="TITLE")
    rect(msp, 45, 80, 510, 290, layer="CABINET", lineweight=35)
    rect(msp, 53, 88, 494, 274, layer="CABINET")
    splitter_in, splitter_outputs = draw_configurable_box_splitter(msp, 62, 155, ratio)
    for entity in msp.query("TEXT"):
        if entity.dxf.text == f"盒式1×{ratio}分光器":
            entity.dxf.text = first_source.splitter_id
    core_ports = draw_fusion_panel(msp, 185, 125, 0, capacity)

    # Remove V5's generic per-row "备用" notes, then replace them with the
    # actual OBD allocation from the workbook.
    for entity in list(msp.query('TEXT[layer=="LABEL"]')):
        insert = entity.dxf.insert
        if 370 <= insert.x <= 390 and 145 <= insert.y <= 315:
            msp.delete_entity(entity)
    cores_per_row = 12 if capacity in {96, 144} else 6
    row_count = capacity // cores_per_row
    start_y = 125 + 222 - 42
    for row_index in range(row_count):
        first_core = row_index * cores_per_row + 1
        last_core = first_core + cores_per_row - 1
        if last_core <= 12:
            parts = [f"{first_core:02d}-{last_core:02d}芯至上联去向"]
        else:
            parts = []
            cursor = first_core
            for allocation in sorted(mappings, key=lambda item: item.gpqx_start_core):
                overlap_start = max(first_core, allocation.gpqx_start_core)
                overlap_end = min(last_core, allocation.gpqx_end_core)
                if overlap_start > overlap_end:
                    continue
                if cursor < overlap_start:
                    parts.append(f"{cursor:02d}-{overlap_start - 1:02d}芯备用")
                core_text = (
                    f"{overlap_start:02d}"
                    if overlap_start == overlap_end
                    else f"{overlap_start:02d}-{overlap_end:02d}"
                )
                usage = (
                    f"{allocation.gpqx_used_core:02d}芯使用"
                    if overlap_start <= allocation.gpqx_used_core <= overlap_end
                    else "备用"
                )
                parts.append(f"{core_text}芯至{allocation.source.obd_box}（{usage}）")
                cursor = overlap_end + 1
            if cursor <= last_core:
                parts.append(f"{cursor:02d}-{last_core:02d}芯备用")
        # A 96/144-core row can contain three OBD allocation groups. Split the
        # note into two short lines so it stays clear of the right-side data.
        note_lines = [parts]
        if len(parts) > 2:
            note_lines = [parts[:2], parts[2:]]
        note_y = start_y - row_index * 14
        for line_index, line_parts in enumerate(note_lines):
            y_offset = 2.5 if len(note_lines) == 2 and line_index == 0 else (-2.5 if len(note_lines) == 2 else 0.0)
            add_text(
                msp,
                "；".join(line_parts),
                (375, note_y + y_offset),
                height=1.75,
                layer="LABEL",
                align=TextEntityAlignment.MIDDLE_LEFT,
            )

    allowed_trays = "".join(
        chr(ord("A") + index)
        for index in range(capacity // 12)
    )
    in_tray = in_tray.upper() if in_tray.upper() in allowed_trays else "A"
    in_core = min(12, max(1, int(in_core)))
    input_core_number = (ord(in_tray) - ord("A")) * 12 + in_core
    input_core_point = core_ports[input_core_number - 1]
    solid_marker(msp, input_core_point, 1.8)
    solid_marker(msp, splitter_in, 1.8)
    add_white_cable(
        msp,
        [(45, 112), (175, 112), (175, input_core_point[1]), input_core_point],
        f"上联光缆/来自{upstream_destination}",
        (108, 120),
    )
    add_route(
        msp,
        [input_core_point, (input_core_point[0], 350), (55, 350), (55, splitter_in[1]), splitter_in],
        f"{in_tray}{in_core}芯→{first_source.splitter_id} IN",
        (140, 357),
    )
    lane_span = 14.0
    lane_step = lane_span / max(1, len(mappings) - 1)
    for lane, allocation in enumerate(mappings):
        source = allocation.source
        output = splitter_outputs[source.out_port - 1]
        target = core_ports[allocation.gpqx_used_core - 1]
        solid_marker(msp, output, 1.5)
        solid_marker(msp, target, 1.8)
        # Keep every OUT route in its own lane inside the gap between the
        # splitter and the fusion panel.  The previous increasing X values
        # entered the core panel and caused several routes to overlap.
        lane_x = 181.0 - lane * lane_step
        departure_y = output[1] + (2.8 if lane % 2 == 0 else -2.8)
        approach_y = target[1] + 3.2 + lane * 0.65
        label = "FC-SC-3M" if lane == 0 and "盒式" not in source.splitter_model else ""
        add_splitter_tail(
            msp,
            [output, (output[0], departure_y), (lane_x, departure_y), (lane_x, approach_y), (target[0], approach_y), target],
            label,
            (150, 191),
        )

    rect(msp, 515, 100, 30, 55, layer="DEVICE")
    for row in range(3):
        for column in range(2):
            msp.add_circle((524 + column * 12, 114 + row * 15), 3.0, dxfattribs={"layer": "PORT"})
    add_text(msp, "接地", (530, 93), height=2.4, layer="LABEL")
    add_text(msp, f"箱号：{first_source.gpqx_box}", (300, 356), height=3.3, layer="TITLE")
    add_text(msp, f"上联去向：{upstream_destination}", (440, 359), height=2.5, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT, color=7)
    add_text(msp, f"分光器：{first_source.splitter_id} / {first_source.splitter_model}", (440, 344), height=2.4, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    if "盒式" not in first_source.splitter_model:
        add_text(msp, "OUT尾纤型号：FC-SC-3M", (440, 337), height=2.2, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, f"下挂OBD箱数量：{len(mappings)}", (440, 329), height=2.5, layer="CABLE_TEXT", align=TextEntityAlignment.MIDDLE_LEFT, color=7)
    add_text(msp, "下联去向仅文字备注，不绘制至OBD箱的光缆线", (440, 314), height=2.15, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, f"IN来源：{first_source.gpqx_box}{in_tray}{in_core}芯", (440, 301), height=2.25, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    legend_v3(msp, 70, 70)
    normalize_blue_to_white(doc)
    return doc


def build_obd_mapping_panel(mappings: list[object]) -> ezdxf.document.Drawing:
    """Draw the second-stage splitters associated with one primary splitter."""
    source = mappings[0].source
    primary_splitter_id = source.splitter_id
    downstream_splitter_model = source.obd_splitter_model or "插片式1×4"
    downstream_ratio = splitter_count(downstream_splitter_model)
    doc = new_document()
    msp = doc.modelspace()
    add_frame(
        msp,
        f"{primary_splitter_id}下挂2槽位OBD箱二级分光器面板",
        f"一级分光器{primary_splitter_id}共关联{len(mappings)}个二级分光器",
        "V22-OBD-001",
    )
    box_x, box_y, box_w, box_h = 80.0, 125.0, 500.0, 360.0
    rect(msp, box_x, box_y, box_w, box_h, layer="RACK", lineweight=35)
    rect(msp, box_x + 10, box_y + 10, box_w - 20, box_h - 20, layer="RACK")
    msp.add_line((box_x + box_w - 95, box_y + 10), (box_x + box_w - 95, box_y + box_h - 10), dxfattribs={"layer": "RACK"})
    add_text(msp, f"上挂：{source.gpqx_box}/{primary_splitter_id}", (245, 450), height=3.6, layer="TITLE")

    port_y = 420.0
    rect(msp, 145, port_y - 8, 270, 16, layer="PORT", lineweight=18)
    add_text(msp, "01", (132, port_y), height=3.0, layer="LABEL")
    add_text(msp, "12", (428, port_y), height=3.0, layer="LABEL")
    port_points: list[tuple[float, float]] = []
    for core in range(1, 13):
        point = (160 + (core - 1) * 21.4, port_y)
        port_points.append(point)
        rect(msp, point[0] - 5.5, point[1] - 5.5, 11, 11, layer="PORT")
    solid_marker(msp, port_points[min(max(source.obd_core, 1), 12) - 1], 2.1)

    tray_point = draw_fusion_tray(msp, 135, 255, source.obd_tray.upper(), used_core=source.obd_core, width=155)
    add_text(msp, "熔纤盘", (212.5, 238), height=3.6, layer="TITLE")
    add_route(msp, [(88, tray_point[1]), tray_point], "上联光缆", (132, tray_point[1] + 8), cable=True)
    add_text(msp, f"默认使用{source.obd_tray.upper()}{source.obd_core}", (212.5, 205), height=3.0, layer="LABEL")

    # Downstream splitter follows the user's two-slot-box reference: one IN
    # route from the fusion tray and a compact horizontal OUT-port panel.
    splitter_x, splitter_y, splitter_w, splitter_h = 310.0, 260.0, 160.0, 105.0
    rect(msp, splitter_x, splitter_y, splitter_w, splitter_h, layer="BOARD", lineweight=25)
    add_text(msp, f"下联{downstream_splitter_model}", (splitter_x + splitter_w / 2, splitter_y + splitter_h - 13), height=3.0, layer="TITLE")
    splitter_in = (splitter_x + 12, splitter_y + 58)
    msp.add_circle(splitter_in, 2.5, dxfattribs={"layer": "PORT"})
    add_text(msp, "IN", (splitter_x + 12, splitter_y + 44), height=2.2, layer="LABEL")
    columns = min(downstream_ratio, 16)
    port_rows = math.ceil(downstream_ratio / columns)
    output_points: list[tuple[float, float]] = []
    for port_index in range(downstream_ratio):
        row_index, column_index = divmod(port_index, columns)
        px = splitter_x + 40 + column_index * (110.0 / max(1, columns - 1))
        py = splitter_y + 29 - row_index * 14
        output_points.append((px, py))
        msp.add_circle((px, py), 1.8 if downstream_ratio <= 16 else 1.35, dxfattribs={"layer": "PORT"})
        if downstream_ratio <= 8:
            add_text(msp, str(port_index + 1), (px, py - 7), height=1.5, layer="LABEL")
    add_text(msp, f"OUT01-{downstream_ratio:02d}", (splitter_x + splitter_w / 2, splitter_y + 9), height=1.9, layer="LABEL")
    solid_marker(msp, splitter_in, 1.8)
    add_route(
        msp,
        [tray_point, (295, tray_point[1]), (295, splitter_in[1]), splitter_in],
        "FC-SC-3M",
        (303, (tray_point[1] + splitter_in[1]) / 2),
    )
    add_text(msp, "OUT端口仅作面板示意，不绘制下联线", (390, 230), height=2.3, layer="REFERENCE")

    add_text(msp, f"下挂二级分光器（{len(mappings)}个）", (690, 465), height=4.0, layer="TITLE")
    line_height = min(28.0, 300.0 / max(1, len(mappings)))
    for index, allocation in enumerate(mappings):
        item = allocation.source
        text = f"OUT{item.out_port:02d} → {item.obd_box} / {downstream_splitter_model}  熔接{item.fusion_cores}芯/用第{item.used_sequence}芯"
        add_text(msp, text, (600, 435 - index * line_height), height=2.6, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    normalize_blue_to_white(doc)
    return doc


def build_site_documents(rows: list[InputRow], mappings: list[object]) -> OrderedDict[str, ezdxf.document.Drawing]:
    documents: OrderedDict[str, ezdxf.document.Drawing] = OrderedDict()
    jumper_segments: list[list[InputRow]] = []
    for row in rows:
        if row.jump_id or not jumper_segments:
            jumper_segments.append([row])
        else:
            jumper_segments[-1].append(row)

    def add_panel(stem: str, document: ezdxf.document.Drawing) -> None:
        documents[f"{len(documents) + 2:02d}_{stem}"] = document

    # Segments without M-column data retain the original one-jumper/one-panel
    # behaviour. Segments that share an M-column code are collected into one
    # panel batch; within that batch, each physical location is still drawn on
    # its own sheet. This lets the same route use different cores without
    # duplicating a 5800, ODF, optical cabinet, GPQX or OBD panel.
    panel_batches: OrderedDict[tuple[str, str], list[list[InputRow]]] = OrderedDict()
    for segment_index, segment in enumerate(jumper_segments, start=1):
        merge_code = _panel_group_for_segment(segment)
        batch_key = ("merge", merge_code) if merge_code else ("single", str(segment_index))
        panel_batches.setdefault(batch_key, []).append(segment)

    for (batch_kind, batch_value), segments in panel_batches.items():
        batch_label = batch_value if batch_kind == "merge" else (segments[0][0].jump_id or f"未编号{batch_value}")
        safe_batch_label = re.sub(r'[\\/:*?"<>|]', "-", batch_label)
        locations: OrderedDict[tuple[str, str], list[InputRow]] = OrderedDict()
        for segment in segments:
            for contiguous_group in grouped_locations(segment):
                location_key = (contiguous_group[0].location_type, contiguous_group[0].location_name)
                local_rows = list(contiguous_group)
                local_rows[0] = replace(
                    local_rows[0],
                    jump_id=local_rows[0].jump_id or segment[0].jump_id or batch_label,
                    panel_group=batch_value if batch_kind == "merge" else local_rows[0].panel_group,
                )
                locations.setdefault(location_key, []).extend(local_rows)

        for group in locations.values():
            first = group[0]
            stem = f"{first.location_name}_{safe_batch_label}_{first.location_type}面板"
            if first.location_type == "机房":
                olt_rows = [row for row in group if row.endpoint_type.upper() in {"5800", "C600"}]
                access_rows = [row for row in group if row.endpoint_type in ACCESS_EQUIPMENT_TYPES]
                termination_rows = [row for row in group if row.endpoint_type in {"ODF", "综合架"}]
                splitter_rows = [row for row in group if row.endpoint_type == "分光器"]
                termination_pairs = _local_pairs(group, {"ODF", "综合架"}, {"ODF", "综合架"})
                built = False
                if olt_rows:
                    add_panel(f"{stem}_OLT", build_olt_room(group))
                    built = True
                unique_access: OrderedDict[tuple[str, str, str], InputRow] = OrderedDict()
                for access_equipment in access_rows:
                    unique_access.setdefault(
                        (access_equipment.endpoint_type, access_equipment.p1, access_equipment.p2),
                        access_equipment,
                    )
                for device_index, access_equipment in enumerate(unique_access.values(), start=1):
                    add_panel(f"{stem}_{access_equipment.endpoint_type}{device_index}", build_access_equipment_room(group, access_equipment))
                    built = True
                if termination_pairs and not splitter_rows and not (olt_rows or access_rows):
                    add_panel(f"{stem}_ODF内部跳纤", build_internal_termination_jump(group))
                    built = True
                elif termination_rows and (splitter_rows or not (olt_rows or access_rows)):
                    add_panel(f"{stem}_配线架", build_comprehensive_rack(group))
                    built = True
                if not built:
                    add_panel(stem, build_location_panel(group))
            elif first.location_type == "光交" and all(row.endpoint_type == "光交" for row in group):
                add_panel(stem, build_optical_cabinet_page(group))
            else:
                add_panel(stem, build_location_panel(group))
    if mappings:
        mapping_groups: OrderedDict[tuple[str, str], list[object]] = OrderedDict()
        for mapping in mappings:
            key = (mapping.source.gpqx_box, mapping.source.splitter_id)
            mapping_groups.setdefault(key, []).append(mapping)
        for (gpqx_box, splitter_id), group in mapping_groups.items():
            matching_rows = [row for row in rows if row.location_name == gpqx_box]
            upstream = next((row.upstream for row in matching_rows if row.upstream), "")
            in_tray, in_core = "A", 1
            splitter_suffix = re.search(r"[-－](\d+)\s*$", splitter_id)
            for row_index, row in enumerate(rows):
                row_suffix = re.search(r"[-－](\d+)\s*$", row.p1)
                same_instance = row.p1 == splitter_id or (
                    splitter_suffix is not None
                    and row_suffix is not None
                    and splitter_suffix.group(1) == row_suffix.group(1)
                )
                if row.location_name == gpqx_box and row.endpoint_type == "分光器" and row.p2.upper() == "IN" and same_instance:
                    if row_index > 0:
                        tray_row = rows[row_index - 1]
                        if tray_row.location_name == gpqx_box and tray_row.endpoint_type == "熔纤盘":
                            in_tray = tray_row.p2 or "A"
                            in_core = _int(tray_row.p3)
                    break
            capacity = distribution_box_capacity(rows, gpqx_box)
            documents[f"{len(documents) + 2:02d}_{gpqx_box}_{splitter_id}_下挂OBD关系"] = build_mapping_summary(
                group,
                upstream,
                in_tray,
                in_core,
                capacity,
            )
            model_groups: OrderedDict[str, list[object]] = OrderedDict()
            for mapping in group:
                model = mapping.source.obd_splitter_model or "插片式1×4"
                model_groups.setdefault(model, []).append(mapping)
            for model, model_group in model_groups.items():
                safe_model = re.sub(r'[\\/:*?"<>|]', "-", model)
                documents[
                    f"{len(documents) + 2:02d}_{splitter_id}_2槽位OBD二级分光器_{safe_model}"
                ] = build_obd_mapping_panel(model_group)
    return documents
