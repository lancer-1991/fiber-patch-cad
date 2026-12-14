from __future__ import annotations

import argparse
import csv
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import ezdxf
from ezdxf.enums import TextEntityAlignment


ADDRESS_PATTERN = re.compile(r"^\s*([ABab])\s*[-－]\s*(\d{1,2})\s*[-－]\s*(\d{1,2})\s*$")
YES_VALUES = {"1", "true", "yes", "y", "是", "启用"}

PAGE_WIDTH = 420.0
PAGE_HEIGHT = 297.0
# Leave a wider annotation corridor to the left of the A face.  This keeps
# 1.5× endpoint descriptions inside the page while preserving the requested
# external callout style.
FACE_LEFT = {"A": 70.0, "B": 240.0}
FACE_WIDTH = 128.0
TRAY_X_OFFSET = 20.0
CORE_SPACING = 8.0
CORE_COUNT = 12
PLATE_COUNT = 28
CORE_OUTER_RADIUS = 1.9
CORE_INNER_RADIUS = 1.15
TRAY_HALF_HEIGHT = 2.2
TOP_PLATE_Y = 263.0
PLATE_SPACING = 6.0
GROUP_GAP = 3.5
ANNOTATION_MIN_GAP = 9.0


@dataclass(frozen=True)
class Endpoint:
    face: str
    plate: int
    core: int

    @property
    def address(self) -> str:
        return f"{self.face}-{self.plate}-{self.core}"


@dataclass(frozen=True)
class JumpRecord:
    enabled: bool
    serial: str
    node_name: str
    endpoint_a: Endpoint
    jumper_model: str
    endpoint_b: Endpoint
    cabinet_size: str = ""
    note_a: str = ""
    note_b: str = ""


def parse_endpoint(value: object) -> Endpoint:
    raw = "" if value is None else str(value).strip()
    match = ADDRESS_PATTERN.fullmatch(raw)
    if not match:
        raise ValueError(f"端口地址“{raw}”格式无效，应为 A-盘-芯 或 B-盘-芯，例如 A-6-8。")
    face = match.group(1).upper()
    plate = int(match.group(2))
    core = int(match.group(3))
    if not 1 <= plate <= PLATE_COUNT:
        raise ValueError(f"端口地址“{raw}”盘号超出范围 1–{PLATE_COUNT}。")
    if not 1 <= core <= CORE_COUNT:
        raise ValueError(f"端口地址“{raw}”芯号超出范围 1–{CORE_COUNT}。")
    return Endpoint(face, plate, core)


def _enabled(value: object) -> bool:
    if value is None or str(value).strip() == "":
        return True
    return str(value).strip().lower() in YES_VALUES


def _clean(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _mapping_value(mapping: dict[str, object], *names: str) -> object:
    normalized = {str(key).strip(): value for key, value in mapping.items() if key is not None}
    for name in names:
        if name in normalized:
            return normalized[name]
    return None


def _record_from_mapping(mapping: dict[str, object], row_label: str) -> JumpRecord:
    serial = _clean(_mapping_value(mapping, "序号", "跳纤编号")) or row_label
    node_name = _clean(_mapping_value(mapping, "节点名称", "光交名称")) or "未命名光交"
    endpoint_a = parse_endpoint(_mapping_value(mapping, "跳纤A端", "A端"))
    endpoint_b = parse_endpoint(_mapping_value(mapping, "跳纤B端", "B端"))
    jumper_model = _clean(_mapping_value(mapping, "跳纤型号", "型号"))
    if not jumper_model:
        raise ValueError(f"{row_label} 缺少跳纤型号。")
    return JumpRecord(
        enabled=_enabled(_mapping_value(mapping, "启用")),
        serial=serial,
        node_name=node_name,
        endpoint_a=endpoint_a,
        jumper_model=jumper_model,
        endpoint_b=endpoint_b,
        cabinet_size=_clean(_mapping_value(mapping, "光交大小")),
        note_a=_clean(_mapping_value(mapping, "A端说明", "跳纤A端说明")),
        note_b=_clean(_mapping_value(mapping, "B端说明", "跳纤B端说明")),
    )


def _load_csv(path: Path) -> list[JumpRecord]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV 没有表头。")
        return [
            _record_from_mapping(dict(row), f"CSV 第 {index} 行")
            for index, row in enumerate(reader, start=2)
            if any(_clean(value) for value in row.values())
            and _enabled(_mapping_value(dict(row), "启用"))
        ]


def _find_flat_header(rows: list[tuple[object, ...]]) -> tuple[int, list[str]] | None:
    required = {"跳纤A端", "跳纤B端", "跳纤型号"}
    for index, row in enumerate(rows[:20]):
        headers = [_clean(value) for value in row]
        if required.issubset(set(headers)):
            return index, headers
    return None


def _load_flat_rows(rows: list[tuple[object, ...]], header_index: int, headers: list[str]) -> list[JumpRecord]:
    records: list[JumpRecord] = []
    for row_number, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        mapping = {
            header: row[column] if column < len(row) else None
            for column, header in enumerate(headers)
            if header
        }
        if not any(_clean(value) for value in mapping.values()):
            continue
        if not _enabled(_mapping_value(mapping, "启用")):
            continue
        records.append(_record_from_mapping(mapping, f"Excel 第 {row_number} 行"))
    return records


def _load_legacy_rows(rows: list[tuple[object, ...]]) -> list[JumpRecord]:
    groups: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for row in rows[1:]:
        values = list(row) + [None] * (6 - len(row))
        serial, node_name, role, value, other, cabinet_size = values[:6]
        if _clean(serial):
            current = {
                "序号": serial,
                "节点名称": node_name,
                "光交大小": cabinet_size,
                "启用": "是",
            }
            groups.append(current)
        if current is None:
            continue
        role_text = _clean(role)
        if role_text == "跳纤A端":
            current["跳纤A端"] = value
            current["A端说明"] = other
        elif role_text == "跳纤型号":
            current["跳纤型号"] = value
        elif role_text == "跳纤B端":
            current["跳纤B端"] = value
            current["B端说明"] = other

    records: list[JumpRecord] = []
    for index, group in enumerate(groups):
        if not all(_clean(group.get(key)) for key in ("跳纤A端", "跳纤型号", "跳纤B端")):
            continue
        if _clean(group.get("A端说明")) in {"", "A面"} and index > 0:
            previous_node = _clean(groups[index - 1].get("节点名称"))
            if previous_node:
                group["A端说明"] = f"至{previous_node}"
        if _clean(group.get("B端说明")) in {"", "B面"} and index + 1 < len(groups):
            next_node = _clean(groups[index + 1].get("节点名称"))
            if next_node:
                group["B端说明"] = f"至{next_node}"
        try:
            records.append(_record_from_mapping(group, _clean(group.get("序号"))))
        except ValueError:
            # The legacy workbook also contains room, splitter-box and user-device
            # address formats. They are deliberately left for future adapters.
            continue
    return records


def _load_xlsx(path: Path) -> list[JumpRecord]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("读取 Excel 需要 openpyxl，请先运行 pip install -r requirements.txt。") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    worksheet = workbook["跳纤数据"] if "跳纤数据" in workbook.sheetnames else workbook.active
    rows = list(worksheet.iter_rows(values_only=True))
    if not rows:
        return []
    flat_header = _find_flat_header(rows)
    if flat_header:
        return _load_flat_rows(rows, flat_header[0], flat_header[1])
    return _load_legacy_rows(rows)


def load_records(path: Path, record_id: str | None = None) -> list[JumpRecord]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        records = _load_csv(path)
    elif suffix == ".xlsx":
        records = _load_xlsx(path)
    else:
        raise ValueError("仅支持 .xlsx 或 UTF-8 .csv 输入。")

    records = [record for record in records if record.enabled]
    if record_id:
        records = [record for record in records if record.serial == record_id]
        if not records:
            raise ValueError(f"没有找到启用的记录“{record_id}”。")
    if not records:
        raise ValueError("没有找到可生成的光交跳纤记录。")

    used: set[str] = set()
    for record in records:
        for endpoint in (record.endpoint_a, record.endpoint_b):
            if endpoint.address in used:
                raise ValueError(f"端口 {endpoint.address} 被多条跳纤重复占用。")
            used.add(endpoint.address)
    return records


def plate_y(plate: int) -> float:
    return TOP_PLATE_Y - (plate - 1) * PLATE_SPACING - ((plate - 1) // 4) * GROUP_GAP


def core_center(endpoint: Endpoint) -> tuple[float, float]:
    tray_x = FACE_LEFT[endpoint.face] + TRAY_X_OFFSET
    return tray_x + (endpoint.core - 1) * CORE_SPACING, plate_y(endpoint.plate)


def _add_layer(doc: ezdxf.document.Drawing, name: str, color: int, lineweight: int = -3) -> None:
    if name not in doc.layers:
        doc.layers.add(name, color=color, lineweight=lineweight)


def _add_text(
    layout: object,
    value: str,
    position: tuple[float, float],
    *,
    height: float,
    layer: str,
    color: int = 256,
    rotation: float = 0.0,
    align: TextEntityAlignment = TextEntityAlignment.MIDDLE_CENTER,
) -> object:
    entity = layout.add_text(
        value,
        dxfattribs={
            "height": height,
            "style": "CHINESE",
            "layer": layer,
            "color": color,
            "rotation": rotation,
        },
    )
    entity.set_placement(position, align=align)
    return entity


def _build_blocks(doc: ezdxf.document.Drawing) -> None:
    if "CORE_DOUBLE_RING" not in doc.blocks:
        core = doc.blocks.new("CORE_DOUBLE_RING")
        core.add_circle((0, 0), CORE_OUTER_RADIUS, dxfattribs={"layer": "0", "color": 256})
        core.add_circle((0, 0), CORE_INNER_RADIUS, dxfattribs={"layer": "0", "color": 256})

    if "TRAY_12" not in doc.blocks:
        tray = doc.blocks.new("TRAY_12")
        last_x = (CORE_COUNT - 1) * CORE_SPACING
        tray.add_lwpolyline(
            [
                (-6.0, -TRAY_HALF_HEIGHT),
                (last_x + 6.0, -TRAY_HALF_HEIGHT),
                (last_x + 6.0, TRAY_HALF_HEIGHT),
                (-6.0, TRAY_HALF_HEIGHT),
            ],
            close=True,
            dxfattribs={"layer": "0", "color": 256},
        )
        for core_number in range(1, CORE_COUNT + 1):
            tray.add_blockref(
                "CORE_DOUBLE_RING",
                ((core_number - 1) * CORE_SPACING, 0),
                dxfattribs={"layer": "0", "color": 256},
            )
        _add_text(
            tray,
            "01",
            (-7.5, 0),
            height=2.2,
            layer="0",
            align=TextEntityAlignment.MIDDLE_RIGHT,
        )
        _add_text(
            tray,
            "12",
            (last_x + 7.5, 0),
            height=2.2,
            layer="0",
            align=TextEntityAlignment.MIDDLE_LEFT,
        )


def _add_cabinet(msp: object, face: str) -> None:
    left = FACE_LEFT[face]
    right = left + FACE_WIDTH
    bottom = 48.0
    top = 276.0
    msp.add_lwpolyline(
        [(left, bottom), (right, bottom), (right, top), (left, top)],
        close=True,
        dxfattribs={"layer": "CABINET", "lineweight": 25},
    )
    msp.add_lwpolyline(
        [(left + 4, 52), (right - 4, 52), (right - 4, 70), (left + 4, 70)],
        close=True,
        dxfattribs={"layer": "CABINET"},
    )
    _add_text(msp, f"{face}面", ((left + right) / 2, 58), height=7.0, layer="TITLE")
    _add_text(msp, "底    座", ((left + right) / 2, 68), height=3.5, layer="TITLE")

    tray_x = left + TRAY_X_OFFSET
    for plate in range(1, PLATE_COUNT + 1):
        y = plate_y(plate)
        msp.add_blockref("TRAY_12", (tray_x, y), dxfattribs={"layer": "FIBER"})
        _add_text(
            msp,
            str(plate),
            (tray_x - 16.0, y),
            height=2.7,
            layer="PORT_LABEL",
            align=TextEntityAlignment.MIDDLE_RIGHT,
        )


def _add_solid_marker(msp: object, endpoint: Endpoint) -> None:
    center = core_center(endpoint)
    radius = CORE_INNER_RADIUS * 0.88
    points = [
        (
            center[0] + radius * math.cos(2 * math.pi * index / 32),
            center[1] + radius * math.sin(2 * math.pi * index / 32),
        )
        for index in range(32)
    ]
    hatch = msp.add_hatch(dxfattribs={"layer": "USED_CORE", "color": 256})
    hatch.set_solid_fill(color=3)
    hatch.paths.add_polyline_path(points, is_closed=True)


def _route_group(record: JumpRecord) -> str:
    if record.endpoint_a.face != record.endpoint_b.face:
        return "CROSS_FACE"
    return f"{record.endpoint_a.face}_OUTSIDE"


def _route_points(record: JumpRecord, lane_index: int) -> list[tuple[float, float]]:
    start = core_center(record.endpoint_a)
    end = core_center(record.endpoint_b)
    if record.endpoint_a.face != record.endpoint_b.face:
        lane_x = (FACE_LEFT["A"] + FACE_WIDTH + FACE_LEFT["B"]) / 2 + lane_index * 4.0
    elif record.endpoint_a.face == "A":
        lane_x = FACE_LEFT["A"] - 10.0 - lane_index * 4.0
    else:
        lane_x = FACE_LEFT["B"] + FACE_WIDTH + 10.0 + lane_index * 4.0
    # Leave each 12-core row through the clear gap above it, so the enlarged
    # jumper line does not run through the 01/12 labels or unused core symbols.
    start_escape_y = start[1] + 3.2
    end_escape_y = end[1] + 3.2
    return [
        start,
        (start[0], start_escape_y),
        (lane_x, start_escape_y),
        (lane_x, end_escape_y),
        (end[0], end_escape_y),
        end,
    ]


def _annotation_y_positions(records: list[JumpRecord]) -> dict[tuple[int, int], float]:
    """Place endpoint labels top-to-bottom with enough room to stay readable."""
    positions: dict[tuple[int, int], float] = {}
    for face in FACE_LEFT:
        items: list[tuple[float, int, int]] = []
        for record_index, record in enumerate(records):
            for endpoint_index, endpoint in enumerate((record.endpoint_a, record.endpoint_b)):
                if endpoint.face == face:
                    items.append((plate_y(endpoint.plate), record_index, endpoint_index))
        items.sort(key=lambda item: (-item[0], item[1], item[2]))
        previous_y: float | None = None
        for desired_y, record_index, endpoint_index in items:
            label_y = desired_y if previous_y is None else min(desired_y, previous_y - ANNOTATION_MIN_GAP)
            positions[(record_index, endpoint_index)] = label_y
            previous_y = label_y
    return positions


def _endpoint_annotation(
    msp: object,
    endpoint: Endpoint,
    note: str,
    label_y: float,
) -> None:
    tray_x = FACE_LEFT[endpoint.face] + TRAY_X_OFFSET
    tray_right = tray_x + (CORE_COUNT - 1) * CORE_SPACING + 6.0
    cabinet_left = FACE_LEFT[endpoint.face]
    cabinet_right = cabinet_left + FACE_WIDTH
    note_value = note.strip().lstrip("/").strip()
    if endpoint.face == "A":
        position = (cabinet_left - 4.0, label_y)
        align = TextEntityAlignment.MIDDLE_RIGHT
        leader_start = (tray_x - 8.0, plate_y(endpoint.plate))
        leader_end = (position[0] + 0.7, label_y)
    else:
        position = (cabinet_right + 4.0, label_y)
        align = TextEntityAlignment.MIDDLE_LEFT
        leader_start = (tray_right, plate_y(endpoint.plate))
        leader_end = (position[0] - 0.7, label_y)
    if label_y != plate_y(endpoint.plate):
        msp.add_line(
            leader_start,
            leader_end,
            dxfattribs={"layer": "JUMPER_TEXT", "color": 256, "lineweight": 13},
        )
    _add_text(
        msp,
        endpoint.address,
        position,
        height=2.6,
        layer="JUMPER_TEXT",
        align=align,
    )
    if note_value:
        _add_text(
            msp,
            note_value,
            (position[0], label_y - 4.4),
            height=2.6,
            layer="JUMPER_TEXT",
            align=align,
        )


def _add_jumper(
    msp: object,
    record: JumpRecord,
    lane_index: int,
    annotation_y_a: float,
    annotation_y_b: float,
) -> None:
    _add_solid_marker(msp, record.endpoint_a)
    _add_solid_marker(msp, record.endpoint_b)
    points = _route_points(record, lane_index)
    msp.add_lwpolyline(
        points,
        dxfattribs={"layer": "JUMPER", "color": 256, "lineweight": 50},
    )

    lane_x = points[2][0]
    mid_y = (points[2][1] + points[3][1]) / 2
    if abs(points[2][1] - points[3][1]) > 4.0:
        label_position = (lane_x + 3.5, mid_y)
        rotation = 90.0
    else:
        label_position = ((points[2][0] + points[4][0]) / 2, points[2][1] + 4.0)
        rotation = 0.0
    _add_text(
        msp,
        record.jumper_model,
        label_position,
        height=3.2,
        layer="JUMPER_TEXT",
        rotation=rotation,
    )

    _endpoint_annotation(msp, record.endpoint_a, record.note_a, annotation_y_a)
    _endpoint_annotation(msp, record.endpoint_b, record.note_b, annotation_y_b)


def build_document(records: Iterable[JumpRecord]) -> ezdxf.document.Drawing:
    records = list(records)
    doc = ezdxf.new("R2007", setup=True)
    doc.header["$INSUNITS"] = 4  # millimetres
    doc.styles.get("Standard").dxf.font = "simfang.ttf"
    if "CHINESE" not in doc.styles:
        doc.styles.add("CHINESE", font="simfang.ttf")

    _add_layer(doc, "CABINET", 7, 25)
    _add_layer(doc, "FIBER", 8, 13)
    _add_layer(doc, "PORT_LABEL", 7, 13)
    _add_layer(doc, "USED_CORE", 3, 30)
    _add_layer(doc, "JUMPER", 3, 50)
    _add_layer(doc, "JUMPER_TEXT", 3, 25)
    _add_layer(doc, "TITLE", 7, 25)

    _build_blocks(doc)
    msp = doc.modelspace()
    msp.add_lwpolyline(
        [(5, 5), (PAGE_WIDTH - 5, 5), (PAGE_WIDTH - 5, PAGE_HEIGHT - 5), (5, PAGE_HEIGHT - 5)],
        close=True,
        dxfattribs={"layer": "CABINET", "lineweight": 25},
    )
    _add_cabinet(msp, "A")
    _add_cabinet(msp, "B")

    node_names = " / ".join(dict.fromkeys(record.node_name for record in records))
    _add_text(msp, node_names, (PAGE_WIDTH / 2, 285), height=5.0, layer="TITLE")
    _add_text(
        msp,
        "绿色实心：已使用芯    绿色折线：跳纤",
        (PAGE_WIDTH / 2, 13),
        height=3.0,
        layer="TITLE",
    )
    annotation_positions = _annotation_y_positions(records)
    next_lane: dict[str, int] = {}
    for index, record in enumerate(records):
        route_group = _route_group(record)
        lane_index = next_lane.get(route_group, 0)
        next_lane[route_group] = lane_index + 1
        _add_jumper(
            msp,
            record,
            lane_index,
            annotation_positions[(index, 0)],
            annotation_positions[(index, 1)],
        )
    return doc


def generate(input_path: Path, output_path: Path, record_id: str | None = None, preview_path: Path | None = None) -> list[JumpRecord]:
    records = load_records(input_path, record_id)
    document = build_document(records)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    document.saveas(output_path)
    if preview_path:
        render_preview(document, preview_path)
    return records


def render_preview(document: ezdxf.document.Drawing, output_path: Path) -> None:
    try:
        from ezdxf.addons.drawing.matplotlib import qsave
    except ImportError as exc:
        raise RuntimeError("生成 PNG 预览需要 matplotlib。") from exc
    output_path.parent.mkdir(parents=True, exist_ok=True)
    qsave(document.modelspace(), str(output_path), bg="#FFFFFF", dpi=180)


def main() -> None:
    parser = argparse.ArgumentParser(description="从跳纤 Excel/CSV 自动生成光交 CAD DXF 示意图。")
    parser.add_argument("--input", required=True, type=Path, help="输入 .xlsx 或 .csv")
    parser.add_argument("--output", required=True, type=Path, help="输出 .dxf")
    parser.add_argument("--record", help="只生成指定序号，例如 跳纤2")
    parser.add_argument("--preview", type=Path, help="可选：同时输出 PNG 预览")
    args = parser.parse_args()
    records = generate(args.input, args.output, args.record, args.preview)
    print(f"已生成 {args.output}，包含 {len(records)} 条跳纤。")
    for record in records:
        print(f"- {record.serial}: {record.endpoint_a.address} -> {record.endpoint_b.address} ({record.jumper_model})")


if __name__ == "__main__":
    main()
