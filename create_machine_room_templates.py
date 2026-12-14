from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment


PAGE_WIDTH = 841.0
PAGE_HEIGHT = 594.0
ODF_INSERT = (55.0, 125.0)
DEVICE_INSERT = (516.0, 125.0)
ODU_DETAIL_INSERT = (55.0, 475.0)
PON_DETAIL_INSERT = (397.0, 205.0)
ODF_WIDTH = 225.0
ODF_HEIGHT = 330.0
DEVICE_WIDTH = 270.0
DEVICE_HEIGHT = 330.0
ODU_WIDTH = 225.0
ODU_HEIGHT = 68.0
PON_DETAIL_WIDTH = 95.0
PON_DETAIL_HEIGHT = 250.0


@dataclass(frozen=True)
class DeviceTemplate:
    key: str
    display_name: str
    block_name: str
    address_prefix: str
    service_slots_left: tuple[int, ...]
    service_slots_right: tuple[int, ...]
    control_labels: tuple[str, str]
    dimensions: str


HUAWEI = DeviceTemplate(
    key="huawei",
    display_name="华为 MA5800-X15（现场称 MA5800H）",
    block_name="HW_MA5800_X15",
    address_prefix="华为5800",
    service_slots_left=tuple(range(1, 8)),
    service_slots_right=tuple(range(10, 18)),
    control_labels=("08 主控", "09 主控"),
    dimensions="19英寸 / 11U / 15个业务槽位",
)

ZTE = DeviceTemplate(
    key="zte",
    display_name="中兴 ZXA10 C600（19英寸）",
    block_name="ZTE_ZXA10_C600_19",
    address_prefix="中兴C600",
    service_slots_left=tuple(range(1, 8)),
    service_slots_right=tuple(range(8, 16)),
    control_labels=("主控A", "主控B"),
    dimensions="19英寸 / 11U / 15个业务槽位",
)


def add_layer(doc: ezdxf.document.Drawing, name: str, color: int, lineweight: int = -3) -> None:
    if color in (4, 5):
        color = 7
    if name not in doc.layers:
        doc.layers.add(name, color=color, lineweight=lineweight)


def add_text(
    layout: object,
    value: str,
    position: tuple[float, float],
    *,
    height: float,
    layer: str,
    rotation: float = 0.0,
    align: TextEntityAlignment = TextEntityAlignment.MIDDLE_CENTER,
    color: int = 256,
) -> object:
    if color in (4, 5):
        color = 7
    entity = layout.add_text(
        value,
        dxfattribs={
            "height": height,
            "style": "CHINESE",
            "layer": layer,
            "rotation": rotation,
            "color": color,
        },
    )
    entity.set_placement(position, align=align)
    return entity


def rect(layout: object, x: float, y: float, width: float, height: float, *, layer: str, color: int = 256, lineweight: int = -1) -> object:
    if color in (4, 5):
        color = 7
    return layout.add_lwpolyline(
        [(x, y), (x + width, y), (x + width, y + height), (x, y + height)],
        close=True,
        dxfattribs={"layer": layer, "color": color, "lineweight": lineweight},
    )


def solid_marker(layout: object, center: tuple[float, float], radius: float = 2.2) -> None:
    points = [
        (
            center[0] + radius * math.cos(2 * math.pi * index / 32),
            center[1] + radius * math.sin(2 * math.pi * index / 32),
        )
        for index in range(32)
    ]
    hatch = layout.add_hatch(dxfattribs={"layer": "USED_PORT", "color": 3})
    hatch.set_solid_fill(color=3)
    hatch.paths.add_polyline_path(points, is_closed=True)


def build_odu72_block(doc: ezdxf.document.Drawing) -> None:
    block = doc.blocks.new("ODU72_PANEL")
    rect(block, 0, 0, ODU_WIDTH, ODU_HEIGHT, layer="DEVICE", lineweight=25)
    add_text(block, "72芯 ODU端口盘", (ODU_WIDTH / 2, ODU_HEIGHT - 5), height=3.5, layer="LABEL")
    start_x = 39.0
    start_y = 49.0
    x_gap = 14.2
    y_gap = 7.6
    for row in range(6):
        letter = chr(ord("A") + row)
        first = row * 12 + 1
        last = first + 11
        y = start_y - row * y_gap
        rect(block, 31.0, y - 3.35, 174.0, 6.7, layer="PORT", lineweight=18)
        add_text(block, letter, (7.0, y), height=2.8, layer="LABEL")
        add_text(block, f"{first:02d}", (15.0, y), height=2.4, layer="LABEL")
        add_text(block, f"{last:02d}", (ODU_WIDTH - 7.0, y), height=2.4, layer="LABEL", align=TextEntityAlignment.MIDDLE_RIGHT)
        for column in range(12):
            x = start_x + column * x_gap
            block.add_circle((x, y), 2.15, dxfattribs={"layer": "PORT"})
            block.add_circle((x, y), 1.25, dxfattribs={"layer": "PORT"})


def odu_port_center(insert: tuple[float, float], row_letter: str, column: int) -> tuple[float, float]:
    row = ord(row_letter.upper()) - ord("A")
    return insert[0] + 39.0 + (column - 1) * 14.2, insert[1] + 49.0 - row * 7.6


def build_odf_block(
    doc: ezdxf.document.Drawing,
    *,
    block_name: str = "ODF_8X72_RACK",
    rack_label: str = "ODF1",
) -> None:
    block = doc.blocks.new(block_name)
    rect(block, 0, 0, ODF_WIDTH, ODF_HEIGHT, layer="RACK", lineweight=35)
    rect(block, 7, 7, ODF_WIDTH - 14, ODF_HEIGHT - 14, layer="RACK")
    rect(block, 18, ODF_HEIGHT - 42, ODF_WIDTH - 36, 27, layer="DEVICE")
    add_text(block, "接地排", (ODF_WIDTH / 2, ODF_HEIGHT - 28.5), height=3.5, layer="LABEL")
    rect(block, 18, 17, ODF_WIDTH - 36, 29, layer="DEVICE")
    add_text(block, "盘纤盘", (ODF_WIDTH / 2, 31.5), height=3.5, layer="LABEL")
    rect(block, ODF_WIDTH - 22, 54, 10, ODF_HEIGHT - 105, layer="GUIDE", color=4)
    add_text(block, "垂直走纤区", (ODF_WIDTH - 17, ODF_HEIGHT / 2), height=3.0, layer="GUIDE", rotation=90)
    tray_height = 27.0
    tray_gap = 5.0
    first_y = ODF_HEIGHT - 78.0
    for index in range(8):
        y = first_y - index * (tray_height + tray_gap)
        rect(block, 20, y, ODF_WIDTH - 50, tray_height, layer="DEVICE")
        add_text(block, f"ODU{index + 1}", (ODF_WIDTH / 2 - 5, y + tray_height / 2), height=4.0, layer="LABEL")
        for core_group in range(6):
            block.add_circle((ODF_WIDTH - 36 + (core_group % 2) * 6, y + 6 + (core_group // 2) * 7), 1.5, dxfattribs={"layer": "PORT"})
    add_text(block, f"{rack_label}（8×72芯＝576芯）", (ODF_WIDTH / 2, -9), height=4.2, layer="TITLE")


def odf_tray_connection(odu_number: int) -> tuple[float, float]:
    tray_height = 27.0
    tray_gap = 5.0
    first_y = ODF_HEIGHT - 78.0
    y = first_y - (odu_number - 1) * (tray_height + tray_gap)
    return ODF_INSERT[0] + ODF_WIDTH, ODF_INSERT[1] + y + tray_height / 2


def build_pon_detail_block(doc: ezdxf.document.Drawing, port_count: int) -> None:
    if port_count not in (8, 16):
        raise ValueError("PON板端口数仅支持8口或16口")
    block = doc.blocks.new(f"PON{port_count}_DETAIL")
    rect(block, 0, 0, PON_DETAIL_WIDTH, PON_DETAIL_HEIGHT, layer="BOARD", lineweight=25)
    add_text(block, f"槽位03  PON板（{port_count}口单列）", (PON_DETAIL_WIDTH / 2, PON_DETAIL_HEIGHT - 10), height=3.2, layer="LABEL")
    start_y = 218.0 if port_count == 16 else 205.0
    end_y = 28.0 if port_count == 16 else 45.0
    spacing = (start_y - end_y) / (port_count - 1)
    x = 32.0
    for index in range(port_count):
        y = start_y - index * spacing
        rect(block, x - 5, y - 4, 10, 8, layer="PORT")
        add_text(block, f"{index + 1:02d}", (x + 11, y), height=2.3, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)


def pon_detail_port_center(insert: tuple[float, float], port: int, port_count: int = 16) -> tuple[float, float]:
    if port_count not in (8, 16) or not 1 <= port <= port_count:
        raise ValueError("PON板端口必须在所选8口或16口板卡范围内")
    start_y = 218.0 if port_count == 16 else 205.0
    end_y = 28.0 if port_count == 16 else 45.0
    spacing = (start_y - end_y) / (port_count - 1)
    return insert[0] + 32.0, insert[1] + start_y - (port - 1) * spacing


def build_device_block(doc: ezdxf.document.Drawing, device: DeviceTemplate) -> None:
    block = doc.blocks.new(device.block_name)
    rect(block, 0, 0, DEVICE_WIDTH, DEVICE_HEIGHT, layer="RACK", lineweight=35)
    rect(block, 8, 8, DEVICE_WIDTH - 16, DEVICE_HEIGHT - 16, layer="RACK")
    rect(block, 17, DEVICE_HEIGHT - 66, DEVICE_WIDTH - 34, 48, layer="DEVICE")
    add_text(block, device.display_name, (DEVICE_WIDTH / 2, DEVICE_HEIGHT - 41), height=4.2, layer="TITLE")
    add_text(block, device.dimensions, (DEVICE_WIDTH / 2, DEVICE_HEIGHT - 53), height=2.7, layer="LABEL")
    rect(block, 17, 47, DEVICE_WIDTH - 34, 204, layer="DEVICE")
    rect(block, 17, 17, DEVICE_WIDTH - 34, 22, layer="GUIDE", color=4)
    add_text(block, "水平理线架", (DEVICE_WIDTH / 2, 28), height=3.5, layer="GUIDE")

    if device is HUAWEI:
        physical_labels: list[tuple[str, str]] = [("00", "接口")]
        physical_labels += [(f"{slot:02d}", "业务") for slot in device.service_slots_left]
        physical_labels += [("08", "主控"), ("09", "主控")]
        physical_labels += [(f"{slot:02d}", "业务") for slot in device.service_slots_right]
        physical_labels += [("18", "电源"), ("19", "电源")]
    else:
        physical_labels = [(f"{slot:02d}", "业务") for slot in device.service_slots_left]
        physical_labels += [("CA", "主控"), ("CB", "主控")]
        physical_labels += [(f"{slot:02d}", "业务") for slot in device.service_slots_right]

    slot_left = 23.0
    slot_bottom = 55.0
    slot_height = 188.0
    gap = 1.15
    slot_width = (DEVICE_WIDTH - 46.0 - gap * (len(physical_labels) - 1)) / len(physical_labels)
    for index, (slot_label, role) in enumerate(physical_labels):
        x = slot_left + index * (slot_width + gap)
        rect(block, x, slot_bottom, slot_width, slot_height, layer="BOARD")
        add_text(block, slot_label, (x + slot_width / 2, slot_bottom + 7), height=2.1, layer="LABEL", rotation=90)
        if role == "主控":
            for port_index in range(4):
                py = slot_bottom + 78 + port_index * 15
                rect(block, x + slot_width * 0.2, py, slot_width * 0.6, 8, layer="PORT")
        elif role == "电源":
            add_text(block, "PWR", (x + slot_width / 2, slot_bottom + slot_height / 2), height=2.0, layer="LABEL", rotation=90)
        elif slot_label == "03":
            add_text(block, "PON16", (x + slot_width / 2, slot_bottom + slot_height - 17), height=1.8, layer="LABEL", rotation=90)
            for port_index in range(16):
                px = x + slot_width / 2
                py = slot_bottom + slot_height - 28 - port_index * 9.3
                block.add_circle((px, py), min(1.35, slot_width * 0.12), dxfattribs={"layer": "PORT"})
        elif role == "业务":
            add_text(block, "空", (x + slot_width / 2, slot_bottom + slot_height / 2), height=2.0, layer="REFERENCE", rotation=90)
    add_text(block, f"{device.address_prefix}-1", (DEVICE_WIDTH / 2, -9), height=4.2, layer="TITLE")


def device_port_center(device: DeviceTemplate, slot: int, port: int) -> tuple[float, float]:
    if device is HUAWEI:
        labels = ["00"] + [f"{value:02d}" for value in device.service_slots_left] + ["08", "09"] + [f"{value:02d}" for value in device.service_slots_right] + ["18", "19"]
    else:
        labels = [f"{value:02d}" for value in device.service_slots_left] + ["CA", "CB"] + [f"{value:02d}" for value in device.service_slots_right]
    slot_left = 23.0
    gap = 1.15
    slot_width = (DEVICE_WIDTH - 46.0 - gap * (len(labels) - 1)) / len(labels)
    slot_index = labels.index(f"{slot:02d}")
    x = slot_left + slot_index * (slot_width + gap)
    port_index = port - 1
    px = x + slot_width / 2
    py = 55.0 + 188.0 - 28 - port_index * 9.3
    return DEVICE_INSERT[0] + px, DEVICE_INSERT[1] + py


def build_title_block(msp: object, device: DeviceTemplate) -> None:
    rect(msp, 15, 15, PAGE_WIDTH - 30, 72, layer="BORDER", lineweight=35)
    x_positions = [15, 330, 500, 625, 715, 826]
    for x in x_positions[1:-1]:
        msp.add_line((x, 15), (x, 87), dxfattribs={"layer": "BORDER"})
    msp.add_line((15, 48), (826, 48), dxfattribs={"layer": "BORDER"})
    add_text(msp, "机房OLT跳纤CAD模板（第一版）", (172.5, 67.5), height=6.0, layer="TITLE")
    add_text(msp, device.display_name, (172.5, 31.5), height=4.0, layer="TITLE")
    add_text(msp, "图号", (365, 67), height=3.0, layer="LABEL")
    add_text(msp, f"MR-{device.key.upper()}-001", (415, 31.5), height=3.3, layer="LABEL")
    add_text(msp, "版本", (540, 67), height=3.0, layer="LABEL")
    add_text(msp, "V1.0", (565, 31.5), height=3.3, layer="LABEL")
    add_text(msp, "比例", (655, 67), height=3.0, layer="LABEL")
    add_text(msp, "示意", (670, 31.5), height=3.3, layer="LABEL")
    add_text(msp, "日期", (745, 67), height=3.0, layer="LABEL")
    add_text(msp, "2026-07-18", (770.5, 31.5), height=3.0, layer="LABEL")


def build_document(device: DeviceTemplate) -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2007", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.styles.get("Standard").dxf.font = "simfang.ttf"
    if "CHINESE" not in doc.styles:
        doc.styles.add("CHINESE", font="simfang.ttf")

    add_layer(doc, "BORDER", 7, 35)
    add_layer(doc, "RACK", 7, 35)
    add_layer(doc, "DEVICE", 8, 25)
    add_layer(doc, "BOARD", 8, 18)
    add_layer(doc, "PORT", 7, 13)
    add_layer(doc, "USED_PORT", 3, 30)
    add_layer(doc, "JUMPER_OPTICAL", 3, 50)
    add_layer(doc, "JUMPER_TEXT", 3, 25)
    add_layer(doc, "GUIDE", 4, 20)
    add_layer(doc, "LABEL", 7, 18)
    add_layer(doc, "TITLE", 7, 25)
    add_layer(doc, "REFERENCE", 9, 13)

    build_odu72_block(doc)
    build_odf_block(doc)
    build_pon_detail_block(doc, 8)
    build_pon_detail_block(doc, 16)
    build_device_block(doc, device)

    msp = doc.modelspace()
    rect(msp, 8, 8, PAGE_WIDTH - 16, PAGE_HEIGHT - 16, layer="BORDER", lineweight=35)
    add_text(msp, "机房OLT跳纤图", (PAGE_WIDTH / 2, 575), height=7.0, layer="TITLE")
    add_text(msp, "ODF端口—OLT槽位—PON板—端口对应关系", (PAGE_WIDTH / 2, 562), height=3.8, layer="LABEL")
    msp.add_blockref("ODU72_PANEL", ODU_DETAIL_INSERT, dxfattribs={"layer": "DEVICE"})
    msp.add_blockref("ODF_8X72_RACK", ODF_INSERT, dxfattribs={"layer": "RACK"})
    msp.add_blockref("PON16_DETAIL", PON_DETAIL_INSERT, dxfattribs={"layer": "BOARD"})
    msp.add_blockref(device.block_name, DEVICE_INSERT, dxfattribs={"layer": "DEVICE"})

    used_odu = odu_port_center(ODU_DETAIL_INSERT, "F", 8)
    used_pon_detail = pon_detail_port_center(PON_DETAIL_INSERT, 5)
    used_device_port = device_port_center(device, 3, 5)
    solid_marker(msp, used_odu, 1.45)
    solid_marker(msp, used_pon_detail, 2.2)
    solid_marker(msp, used_device_port, 1.25)

    add_text(msp, "ODF1-ODU6-F8（第68芯）", (ODU_DETAIL_INSERT[0], ODU_DETAIL_INSERT[1] - 8), height=3.2, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    device_address = f"{device.address_prefix}-1-3-5"
    add_text(msp, device_address, (PON_DETAIL_INSERT[0], PON_DETAIL_INSERT[1] + PON_DETAIL_HEIGHT + 11), height=3.2, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "板卡可选：8口单列 / 16口单列", (PON_DETAIL_INSERT[0], PON_DETAIL_INSERT[1] + PON_DETAIL_HEIGHT + 20), height=2.7, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)

    start = odf_tray_connection(6)
    end = used_device_port
    lane_x1 = ODF_INSERT[0] + ODF_WIDTH + 52
    lane_x2 = DEVICE_INSERT[0] - 12
    route_y = 198.0
    points = [start, (lane_x1, start[1]), (lane_x1, route_y), (lane_x2, route_y), (lane_x2, end[1]), end]
    msp.add_lwpolyline(points, dxfattribs={"layer": "JUMPER_OPTICAL", "color": 3, "lineweight": 50})
    add_text(msp, "FC-SC-15M（示例）", ((lane_x1 + lane_x2) / 2, route_y + 6), height=3.5, layer="JUMPER_TEXT")
    add_text(msp, "ODF1-ODU6-F8", (lane_x1 - 4, start[1] + 18), height=3.0, layer="JUMPER_TEXT", rotation=90)
    add_text(msp, device_address, (lane_x2 + 4, end[1] + 35), height=3.0, layer="JUMPER_TEXT", rotation=90)

    rect(msp, 298, 105, 205, 83, layer="REFERENCE")
    add_text(msp, "地址说明", (400.5, 178), height=4.0, layer="TITLE")
    add_text(msp, f"{device.address_prefix}-1-3-5", (308, 163), height=3.4, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "设备1 → 槽位03 → PON板端口05", (308, 150), height=3.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "ODF1-ODU6-F8", (308, 135), height=3.4, layer="JUMPER_TEXT", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "ODF1 → ODU6 → F排第8口（连续编号68）", (308, 122), height=3.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)

    add_text(msp, "图例：", (55, 103), height=3.5, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((84, 103), (118, 103), dxfattribs={"layer": "JUMPER_OPTICAL", "color": 3, "lineweight": 50})
    add_text(msp, "光跳纤", (125, 103), height=3.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    solid_marker(msp, (194, 103), 2.0)
    add_text(msp, "已使用端口", (202, 103), height=3.0, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    add_text(msp, "注：设备正面和端口图用于跳纤定位，不作为设备安装尺寸图。", (516, 103), height=3.0, layer="REFERENCE", align=TextEntityAlignment.MIDDLE_LEFT)
    build_title_block(msp, device)
    return doc


def render_preview(document: ezdxf.document.Drawing, output_path: Path) -> None:
    from ezdxf.addons.drawing.matplotlib import qsave

    qsave(document.modelspace(), str(output_path), bg="#FFFFFF", dpi=180)


def main() -> None:
    output_dir = Path(__file__).resolve().parent / "output" / "机房跳纤模板_v1"
    output_dir.mkdir(parents=True, exist_ok=True)
    for device, stem in (
        (HUAWEI, "机房OLT跳纤模板_v1_华为MA5800-X15"),
        (ZTE, "机房OLT跳纤模板_v1_中兴C600-19"),
    ):
        document = build_document(device)
        dxf_path = output_dir / f"{stem}.dxf"
        png_path = output_dir / f"{stem}.png"
        document.saveas(dxf_path)
        render_preview(document, png_path)
        print(f"generated: {dxf_path}")
        print(f"preview:   {png_path}")


if __name__ == "__main__":
    main()
