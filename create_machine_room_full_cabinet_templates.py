from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from create_machine_room_templates import (
    DEVICE_HEIGHT,
    DEVICE_INSERT,
    DEVICE_WIDTH,
    HUAWEI,
    ODF_HEIGHT,
    ODF_INSERT,
    ODF_WIDTH,
    ODU_DETAIL_INSERT,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    PON_DETAIL_HEIGHT,
    PON_DETAIL_INSERT,
    DeviceTemplate,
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
    render_preview,
    solid_marker,
)


FULL_RACK_BLOCK_SUFFIX = "_FULL_CABINET_V2"
CHASSIS_BOTTOM = 48.0
CHASSIS_HEIGHT = 126.0
SLOT_BOTTOM = 58.0
SLOT_HEIGHT = 104.0


def physical_labels(device: DeviceTemplate) -> list[tuple[str, str]]:
    if device is HUAWEI:
        labels: list[tuple[str, str]] = [("00", "接口")]
        labels += [(f"{slot:02d}", "业务") for slot in device.service_slots_left]
        labels += [("08", "主控"), ("09", "主控")]
        labels += [(f"{slot:02d}", "业务") for slot in device.service_slots_right]
        labels += [("18", "电源"), ("19", "电源")]
        return labels
    labels = [(f"{slot:02d}", "业务") for slot in device.service_slots_left]
    labels += [("CA", "主控"), ("CB", "主控")]
    labels += [(f"{slot:02d}", "业务") for slot in device.service_slots_right]
    return labels


def build_full_cabinet_device_block(
    doc: ezdxf.document.Drawing,
    device: DeviceTemplate,
    *,
    active_slot: int = 3,
    pon_port_count: int = 16,
) -> str:
    block_name = f"{device.block_name}{FULL_RACK_BLOCK_SUFFIX}_S{active_slot}_P{pon_port_count}"
    block = doc.blocks.new(block_name)
    rect(block, 0, 0, DEVICE_WIDTH, DEVICE_HEIGHT, layer="RACK", lineweight=35)
    rect(block, 8, 8, DEVICE_WIDTH - 16, DEVICE_HEIGHT - 16, layer="RACK")

    # The upper half of the physical cabinet is intentionally shown instead of
    # cropping the view to the active chassis.
    reserve_bottom = CHASSIS_BOTTOM + CHASSIS_HEIGHT + 8
    reserve_top = DEVICE_HEIGHT - 17
    rect(block, 17, reserve_bottom, DEVICE_WIDTH - 34, reserve_top - reserve_bottom, layer="RESERVED")
    for index in range(1, 13):
        y = reserve_bottom + index * (reserve_top - reserve_bottom) / 13
        block.add_line((17, y), (DEVICE_WIDTH - 17, y), dxfattribs={"layer": "U_GRID"})
    add_text(block, "设备上方半柜／预留安装区", (DEVICE_WIDTH / 2, (reserve_bottom + reserve_top) / 2 + 8), height=4.0, layer="TITLE")
    add_text(block, "可配置理线架、配线单元或其他设备", (DEVICE_WIDTH / 2, (reserve_bottom + reserve_top) / 2 - 4), height=2.5, layer="REFERENCE")
    add_text(block, "U42", (12, reserve_top - 4), height=2.0, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(block, "U24", (12, reserve_bottom + 4), height=2.0, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)

    rect(block, 17, CHASSIS_BOTTOM, DEVICE_WIDTH - 34, CHASSIS_HEIGHT, layer="DEVICE", lineweight=25)
    add_text(block, device.display_name, (DEVICE_WIDTH / 2, CHASSIS_BOTTOM + CHASSIS_HEIGHT - 7), height=3.0, layer="TITLE")

    labels = physical_labels(device)
    gap = 1.0
    slot_left = 23.0
    slot_width = (DEVICE_WIDTH - 46.0 - gap * (len(labels) - 1)) / len(labels)
    for index, (slot_label, role) in enumerate(labels):
        x = slot_left + index * (slot_width + gap)
        rect(block, x, SLOT_BOTTOM, slot_width, SLOT_HEIGHT, layer="BOARD")
        add_text(block, slot_label, (x + slot_width / 2, SLOT_BOTTOM + 5), height=1.8, layer="LABEL", rotation=90)
        if role == "主控":
            for port_index in range(4):
                py = SLOT_BOTTOM + 34 + port_index * 13
                rect(block, x + slot_width * 0.2, py, slot_width * 0.6, 6, layer="PORT")
        elif role == "电源":
            add_text(block, "PWR", (x + slot_width / 2, SLOT_BOTTOM + SLOT_HEIGHT / 2), height=1.7, layer="LABEL", rotation=90)
        elif slot_label == f"{active_slot:02d}":
            add_text(block, f"PON{pon_port_count}", (x + slot_width / 2, SLOT_BOTTOM + SLOT_HEIGHT - 10), height=1.45, layer="LABEL", rotation=90)
            for port_index in range(pon_port_count):
                spacing = 5.15 if pon_port_count == 16 else 10.3
                py = SLOT_BOTTOM + SLOT_HEIGHT - 17 - port_index * spacing
                block.add_circle((x + slot_width / 2, py), min(1.05, slot_width * 0.11), dxfattribs={"layer": "PORT"})
        elif role == "业务":
            add_text(block, "空", (x + slot_width / 2, SLOT_BOTTOM + SLOT_HEIGHT / 2), height=1.7, layer="REFERENCE", rotation=90)

    rect(block, 17, 17, DEVICE_WIDTH - 34, 22, layer="GUIDE", color=4)
    add_text(block, "水平理线架", (DEVICE_WIDTH / 2, 28), height=3.2, layer="GUIDE")
    add_text(block, f"{device.address_prefix}-1／完整机柜正面", (DEVICE_WIDTH / 2, -9), height=4.0, layer="TITLE")
    return block_name


def full_device_port_center(device: DeviceTemplate, slot: int, port: int, pon_port_count: int = 16) -> tuple[float, float]:
    labels = [label for label, _ in physical_labels(device)]
    gap = 1.0
    slot_left = 23.0
    slot_width = (DEVICE_WIDTH - 46.0 - gap * (len(labels) - 1)) / len(labels)
    slot_index = labels.index(f"{slot:02d}")
    x = slot_left + slot_index * (slot_width + gap) + slot_width / 2
    spacing = 5.15 if pon_port_count == 16 else 10.3
    y = SLOT_BOTTOM + SLOT_HEIGHT - 17 - (port - 1) * spacing
    return DEVICE_INSERT[0] + x, DEVICE_INSERT[1] + y


def new_document() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2007", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.styles.get("Standard").dxf.font = "simfang.ttf"
    if "CHINESE" not in doc.styles:
        doc.styles.add("CHINESE", font="simfang.ttf")
    for name, color, lineweight in (
        ("BORDER", 7, 35), ("RACK", 7, 35), ("DEVICE", 8, 25),
        ("BOARD", 8, 18), ("PORT", 7, 13), ("USED_PORT", 3, 30),
        ("JUMPER_OPTICAL", 3, 50), ("JUMPER_TEXT", 3, 25),
        ("GUIDE", 4, 20), ("LABEL", 7, 18), ("TITLE", 7, 25),
        ("REFERENCE", 9, 13), ("RESERVED", 8, 18), ("U_GRID", 9, 9),
    ):
        add_layer(doc, name, color, lineweight)
    return doc


def normalize_blue_to_white(doc: ezdxf.document.Drawing) -> None:
    """Apply the project-wide rule: blue/cyan CAD graphics use ACI 7."""
    for layer in doc.layers:
        if layer.dxf.color in (4, 5):
            layer.dxf.color = 7
    for layout in (doc.modelspace(), *doc.blocks):
        for entity in layout:
            if entity.dxf.is_supported("color") and entity.dxf.color in (4, 5):
                entity.dxf.color = 7


def build_document(device: DeviceTemplate) -> ezdxf.document.Drawing:
    doc = new_document()
    build_odu72_block(doc)
    build_odf_block(doc)
    build_pon_detail_block(doc, 8)
    build_pon_detail_block(doc, 16)
    device_block = build_full_cabinet_device_block(doc, device)
    msp = doc.modelspace()

    rect(msp, 8, 8, PAGE_WIDTH - 16, PAGE_HEIGHT - 16, layer="BORDER", lineweight=35)
    add_text(msp, "机房OLT跳纤图／完整机柜版", (PAGE_WIDTH / 2, 575), height=7.0, layer="TITLE")
    add_text(msp, "设备上方半柜、OLT槽位、PON端口与ODF连接关系", (PAGE_WIDTH / 2, 562), height=3.8, layer="LABEL")
    msp.add_blockref("ODU72_PANEL", ODU_DETAIL_INSERT, dxfattribs={"layer": "DEVICE"})
    msp.add_blockref("ODF_8X72_RACK", ODF_INSERT, dxfattribs={"layer": "RACK"})
    msp.add_blockref("PON16_DETAIL", PON_DETAIL_INSERT, dxfattribs={"layer": "BOARD"})
    msp.add_blockref(device_block, DEVICE_INSERT, dxfattribs={"layer": "RACK"})

    used_odu = odu_port_center(ODU_DETAIL_INSERT, "F", 8)
    used_pon_detail = pon_detail_port_center(PON_DETAIL_INSERT, 5)
    used_device = full_device_port_center(device, 3, 5)
    for point, radius in ((used_odu, 1.45), (used_pon_detail, 2.2), (used_device, 1.05)):
        solid_marker(msp, point, radius)

    address = f"{device.address_prefix}-1-3-5"
    add_text(msp, "ODF1-ODU6-F8（第68芯）", (ODU_DETAIL_INSERT[0], ODU_DETAIL_INSERT[1] - 8), height=3.2, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, address, (PON_DETAIL_INSERT[0], PON_DETAIL_INSERT[1] + PON_DETAIL_HEIGHT + 11), height=3.2, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "板卡可选：8口单列／16口单列", (PON_DETAIL_INSERT[0], PON_DETAIL_INSERT[1] + PON_DETAIL_HEIGHT + 20), height=2.7, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)

    start = odf_tray_connection(6)
    lane_x1 = ODF_INSERT[0] + ODF_WIDTH + 52
    lane_x2 = DEVICE_INSERT[0] - 12
    route_y = 198.0
    points = [start, (lane_x1, start[1]), (lane_x1, route_y), (lane_x2, route_y), (lane_x2, used_device[1]), used_device]
    msp.add_lwpolyline(points, dxfattribs={"layer": "JUMPER_OPTICAL", "color": 3, "lineweight": 50})
    add_text(msp, "FC-SC-15M（示例）", ((lane_x1 + lane_x2) / 2, route_y + 6), height=3.5, layer="JUMPER_TEXT")

    rect(msp, 298, 105, 205, 83, layer="REFERENCE")
    add_text(msp, "地址说明", (400.5, 178), height=4.0, layer="TITLE")
    add_text(msp, address, (308, 160), height=3.4, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "设备1 → 槽位03 → PON板端口05", (308, 145), height=3.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "设备上方半柜保留并显示U位", (308, 127), height=3.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)

    rect(msp, 15, 15, PAGE_WIDTH - 30, 72, layer="BORDER", lineweight=35)
    for x in (330, 500, 625, 715):
        msp.add_line((x, 15), (x, 87), dxfattribs={"layer": "BORDER"})
    msp.add_line((15, 48), (826, 48), dxfattribs={"layer": "BORDER"})
    add_text(msp, "机房OLT跳纤CAD模板（完整机柜版）", (172.5, 67.5), height=5.5, layer="TITLE")
    add_text(msp, device.display_name, (172.5, 31.5), height=3.8, layer="TITLE")
    add_text(msp, f"MR-{device.key.upper()}-FULL-001", (415, 31.5), height=3.0, layer="LABEL")
    add_text(msp, "V3.0", (565, 31.5), height=3.2, layer="LABEL")
    add_text(msp, "示意", (670, 31.5), height=3.2, layer="LABEL")
    add_text(msp, "2026-07-19", (770.5, 31.5), height=3.0, layer="LABEL")
    normalize_blue_to_white(doc)
    return doc


def write_outputs(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for device, stem in (
        (HUAWEI, "机房OLT完整机柜模板_v3_华为MA5800H_蓝色改白色"),
        (ZTE, "机房OLT完整机柜模板_v3_中兴C600_蓝色改白色"),
    ):
        document = build_document(device)
        dxf_path = output_dir / f"{stem}.dxf"
        png_path = output_dir / f"{stem}.png"
        document.saveas(dxf_path)
        render_preview(document, png_path)
        paths.extend((dxf_path, png_path))
    return paths


if __name__ == "__main__":
    for result in write_outputs(Path("outputs/cad_templates_v4/交付")):
        print(result)
