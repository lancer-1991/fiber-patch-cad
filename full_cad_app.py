from __future__ import annotations

import math
import json
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

import ezdxf
from ezdxf import bbox
from ezdxf.addons import Importer
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Matrix44
from openpyxl import load_workbook

from create_machine_room_full_cabinet_templates import normalize_blue_to_white
from create_machine_room_templates import add_layer, add_text, rect, solid_marker
from generate_v9_schematics import (
    InputRow,
    add_frame,
    add_legend,
    add_route,
    card_connection_points,
    distribution_box_capacity,
    draw_endpoint_card,
    endpoint_label,
    new_document,
    parse_distribution_box_capacity,
)
from generate_v12_panels import build_site_documents
from demo import create_template, default_frame
from merge_machine_room_cad import build_merged_document
from splitter_obd_mapping import SplitterObdInput, allocate_obd_mappings


APP_NAME = "全端跳纤CAD生成器"
APP_VERSION = "4.8"
MAX_CHAIN_COLUMNS = 6
ALLOWED_LOCATION_TYPES = {"机房", "光交", "分纤箱", "2槽位分纤箱（OBD箱）", "用户端"}
ALLOWED_ENDPOINT_TYPES = {"5800", "C600", "8600", "大客户上联设备", "ODF", "综合架", "光交", "熔纤盘", "分光器", "用户设备", "其他"}


def resource_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def clean_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def split_input_groups(rows: list[InputRow]) -> list[list[InputRow]]:
    """Split several independent links entered consecutively in one sheet.

    A new group starts when the previous endpoint has no outgoing connection
    and the current row starts a new numbered jumper. Adjacent IN/OUT rows of
    the same splitter remain one group because they are one physical device.
    """
    groups: list[list[InputRow]] = []
    for row in rows:
        if not groups:
            groups.append([row])
            continue
        previous = groups[-1][-1]
        same_splitter_pair = (
            previous.endpoint_type == "分光器"
            and previous.p2.upper() == "IN"
            and row.endpoint_type == "分光器"
            and row.p2.upper() == "OUT"
            and row.p1 == previous.p1
        )
        if not previous.connection and row.jump_id and not same_splitter_pair:
            groups.append([row])
        else:
            groups[-1].append(row)
    return groups


def split_jump_segments(rows: list[InputRow]) -> list[list[InputRow]]:
    """Group semantic rows by the non-empty jumper id in column A.

    A non-empty A cell starts a new local jumper segment. Following rows with
    an empty A cell inherit that id until the next non-empty A cell. Physical
    blank worksheet rows are already skipped by ``read_v12_rows`` and have no
    grouping meaning.
    """
    segments: list[list[InputRow]] = []
    for row in rows:
        if row.jump_id or not segments:
            segments.append([row])
        else:
            segments[-1].append(row)
    return segments


def read_v12_rows(path: Path) -> list[InputRow]:
    workbook = load_workbook(path, data_only=True, read_only=True)
    if "简易输入" not in workbook.sheetnames:
        raise ValueError("输入文件中缺少“简易输入”工作表。")
    sheet = workbook["简易输入"]
    rows: list[InputRow] = []
    max_row = sheet.max_row or 205
    for excel_row in range(6, max_row + 1):
        values = [clean_cell(sheet.cell(excel_row, column).value) for column in range(1, 14)]
        if not any(values[1:]):
            continue
        if not values[2] or not values[3]:
            raise ValueError(f"第{excel_row}行需要填写地点名称和设备/端点类型。")
        rows.append(InputRow(excel_row, *values))
    if not rows:
        raise ValueError("“简易输入”工作表没有有效端点。")
    for group in split_input_groups(rows):
        if group[-1].connection:
            raise ValueError(f"第{group[-1].excel_row}行填写了连接方式，但本组后面没有端点。")
    workbook.close()
    return rows


def read_obd_mappings(
    path: Path,
    input_rows: list[InputRow] | None = None,
) -> list[object]:
    workbook = load_workbook(path, data_only=True, read_only=True)
    if "分光器下挂关系" not in workbook.sheetnames:
        workbook.close()
        return []
    sheet = workbook["分光器下挂关系"]
    formula_workbook = load_workbook(path, data_only=False, read_only=True)
    formula_sheet = formula_workbook["分光器下挂关系"]
    default_obd_splitter_model = clean_cell(sheet.cell(4, 2).value) or "插片式1×4"
    headers = {
        clean_cell(sheet.cell(5, column).value): column
        # Artifact-tool workbooks may omit the cached worksheet dimension in
        # read-only mode, so always scan through the V20 row-level model column.
        for column in range(1, max(15, sheet.max_column or 0) + 1)
        if clean_cell(sheet.cell(5, column).value)
    }

    def value(excel_row: int, header: str, fallback_column: int | None = None) -> object:
        column = headers.get(header, fallback_column)
        return sheet.cell(excel_row, column).value if column else None

    inputs: list[SplitterObdInput] = []
    start_core_column = headers.get("GPQX分配起始芯", 12)
    max_row = sheet.max_row or 205
    for row in range(6, max_row + 1):
        gpqx = clean_cell(value(row, "GPQX箱号", 2))
        if not gpqx:
            continue
        start_core_value = clean_cell(sheet.cell(row, start_core_column).value)
        start_core_formula_cell = formula_sheet.cell(row, start_core_column)
        start_core_is_formula = (
            start_core_formula_cell.data_type == "f"
            or str(start_core_formula_cell.value or "").startswith("=")
        )
        inputs.append(
            SplitterObdInput(
                gpqx_box=gpqx,
                splitter_id=clean_cell(value(row, "分光器编号", 3)),
                splitter_model=clean_cell(value(row, "分光器型号", 4)),
                out_port=int(value(row, "OUT口", 5)),
                obd_box=clean_cell(value(row, "OBD箱号", 6)),
                fusion_cores=int(value(row, "熔接芯数", 7)),
                used_sequence=int(value(row, "使用芯序", 8) or 1),
                obd_tray=clean_cell(value(row, "OBD熔纤盘", 9) or "A"),
                obd_core=int(value(row, "OBD芯位", 10) or 1),
                upstream_destination=clean_cell(value(row, "上联去向")),
                obd_splitter_model=(
                    clean_cell(value(row, "下联分光器型号"))
                    or default_obd_splitter_model
                ),
                requested_start_core=(
                    int(start_core_value)
                    if start_core_value and not start_core_is_formula
                    else None
                ),
            )
        )
    capacity_by_box: dict[str, int] = {}
    if input_rows is not None:
        box_names = {
            row.location_name
            for row in input_rows
            if row.location_type == "分纤箱"
        }
        capacity_by_box = {
            box_name: distribution_box_capacity(input_rows, box_name)
            for box_name in box_names
        }
    elif "简易输入" in workbook.sheetnames:
        input_sheet = workbook["简易输入"]
        for excel_row in range(6, (input_sheet.max_row or 205) + 1):
            if clean_cell(input_sheet.cell(excel_row, 2).value) != "分纤箱":
                continue
            box_name = clean_cell(input_sheet.cell(excel_row, 3).value)
            capacity_value = clean_cell(input_sheet.cell(excel_row, 12).value)
            if not box_name or not capacity_value:
                continue
            capacity = parse_distribution_box_capacity(capacity_value)
            previous = capacity_by_box.get(box_name)
            if previous is not None and previous != capacity:
                raise ValueError(f"同一分纤箱“{box_name}”填写了多个不同容量。")
            capacity_by_box[box_name] = capacity
    formula_workbook.close()
    workbook.close()
    return allocate_obd_mappings(inputs, maximum_core=capacity_by_box)


@dataclass(frozen=True)
class ValidationIssue:
    level: str
    message: str
    excel_row: int | None = None

    @property
    def display(self) -> str:
        prefix = f"Excel第{self.excel_row}行：" if self.excel_row else ""
        return f"{prefix}{self.message}"


@dataclass(frozen=True)
class TemplateInspection:
    path: Path
    rows: list[InputRow]
    mappings: list[object]
    issues: list[ValidationIssue]
    sheet_names: tuple[str, ...]

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.level == "错误"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.level == "警告"]

    @property
    def location_count(self) -> int:
        return len({(row.location_type, row.location_name) for row in self.rows})

    @property
    def input_group_count(self) -> int:
        return len(split_input_groups(self.rows))

    @property
    def valid(self) -> bool:
        return bool(self.rows) and not self.errors


def _positive_int(value: str) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _segment_panel_group(segment: list[InputRow]) -> str:
    values = list(dict.fromkeys(row.panel_group for row in segment if row.panel_group))
    return values[0] if len(values) == 1 else ""


def _panel_structure_signature(rows: list[InputRow]) -> tuple[tuple[str, ...], ...]:
    """Describe the physical panels while ignoring the changing port/core."""
    signature: list[tuple[str, ...]] = []
    for row in rows:
        endpoint_type = row.endpoint_type.upper()
        if endpoint_type in {"5800", "C600"}:
            key = (endpoint_type, row.p1, row.p2)
        elif row.endpoint_type in {"ODF", "综合架"}:
            key = (row.endpoint_type, row.p1, row.p2)
        elif row.endpoint_type == "光交":
            key = (row.endpoint_type, row.p1.upper())
        elif row.endpoint_type == "熔纤盘":
            key = (row.endpoint_type, row.p2.upper())
        elif row.endpoint_type == "分光器":
            key = (row.endpoint_type, row.p1, row.p2.upper())
        elif row.endpoint_type == "用户设备":
            key = (row.endpoint_type, row.p1, row.p2.upper())
        else:
            key = (row.endpoint_type, row.p1, row.p2)
        signature.append(key)
    return tuple(signature)


def validate_v12_rows(rows: list[InputRow]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    input_groups = split_input_groups(rows)
    group_end_indexes: set[int] = set()
    cursor = 0
    for group in input_groups:
        cursor += len(group)
        group_end_indexes.add(cursor - 1)

    def error(row: InputRow, message: str) -> None:
        issues.append(ValidationIssue("错误", message, row.excel_row))

    def warning(row: InputRow, message: str) -> None:
        issues.append(ValidationIssue("警告", message, row.excel_row))

    capacities_by_location: dict[str, int] = {}
    for row in rows:
        if not row.capacity:
            continue
        if row.location_type != "分纤箱":
            error(row, "L列分纤箱容量仅在地点类型为“分纤箱”时填写。")
            continue
        try:
            capacity = parse_distribution_box_capacity(row.capacity)
        except ValueError as exc:
            error(row, str(exc))
            continue
        previous_capacity = capacities_by_location.get(row.location_name)
        if previous_capacity is not None and previous_capacity != capacity:
            error(row, f"同一分纤箱“{row.location_name}”不能同时填写{previous_capacity}芯和{capacity}芯。")
        else:
            capacities_by_location[row.location_name] = capacity

    # M-column panel groups merge local jumper segments only.  The same group
    # can be reused at several locations along parallel routes; each location
    # is checked independently and must contain 2-20 compatible segments.
    grouped_panels: dict[tuple[str, str, str], list[tuple[InputRow, tuple[tuple[str, ...], ...]]]] = {}
    for segment in split_jump_segments(rows):
        group_values = list(dict.fromkeys(row.panel_group for row in segment if row.panel_group))
        if len(group_values) > 1:
            error(segment[0], "同一跳纤编号内M列只能填写一个面板合并组。")
            continue
        if not group_values:
            continue
        group_name = group_values[0]
        rows_by_location: dict[tuple[str, str], list[InputRow]] = {}
        for row in segment:
            rows_by_location.setdefault((row.location_type, row.location_name), []).append(row)
        for (location_type, location_name), location_rows in rows_by_location.items():
            key = (group_name, location_type, location_name)
            grouped_panels.setdefault(key, []).append(
                (location_rows[0], _panel_structure_signature(location_rows))
            )
    for (group_name, _location_type, location_name), members in grouped_panels.items():
        if len(members) < 2:
            error(members[0][0], f"面板合并组“{group_name}”在地点“{location_name}”只有1条跳纤；合并组须包含2至20条。")
        elif len(members) > 20:
            error(members[20][0], f"面板合并组“{group_name}”在地点“{location_name}”共有{len(members)}条跳纤，超过20条，请拆分新组。")
        first_signature = members[0][1]
        for member_row, signature in members[1:]:
            if signature != first_signature:
                error(member_row, f"面板合并组“{group_name}”在地点“{location_name}”的设备/盘位结构不同，不能共用同一面板。")
                break

    for index, row in enumerate(rows):
        if row.location_type not in ALLOWED_LOCATION_TYPES:
            error(row, f"地点类型“{row.location_type}”不在输入模板选项中。")
        if row.endpoint_type not in ALLOWED_ENDPOINT_TYPES:
            error(row, f"设备/端点类型“{row.endpoint_type}”不在输入模板选项中。")

        if row.endpoint_type in {"5800", "C600"}:
            device_no, slot, port = map(_positive_int, (row.p1, row.p2, row.p3))
            if not device_no:
                error(row, "E列设备号应填写正整数。")
            if not slot:
                error(row, "F列槽位应填写正整数。")
            if not port or port > 16:
                error(row, "G列端口应填写1至16。")
            if row.endpoint_type == "5800" and slot and slot not in {*range(1, 8), *range(10, 18)}:
                error(row, "华为5800业务槽位应为1-7或10-17，8/9为主控槽。")
            if row.endpoint_type == "C600" and slot and slot > 15:
                error(row, "中兴C600业务槽位应为1至15。")
        elif row.endpoint_type in {"8600", "大客户上联设备"}:
            device_no, slot, port = map(_positive_int, (row.p1, row.p2, row.p3))
            if row.p1 and not device_no:
                error(row, "E列设备号留空或填写正整数。")
            if row.p2 and not slot:
                error(row, "F列槽位留空或填写正整数。")
            if row.p3 and (not port or port > 16):
                error(row, "G列端口留空或填写1至16。")
        elif row.endpoint_type in {"ODF", "综合架"}:
            rack_no, odu, core = map(_positive_int, (row.p1, row.p2, row.p3))
            if not rack_no:
                error(row, "E列架号应填写正整数。")
            if not odu or odu > 8:
                error(row, "F列ODU号应填写1至8。")
            if not core or core > 72:
                error(row, "G列芯位应填写1至72。")
        elif row.endpoint_type == "光交":
            if row.p1.upper() not in {"A", "B", "A左", "A右", "B左", "B右"}:
                error(row, "E列光交面应填写A、B、A左、A右、B左或B右。")
            plate, core = _positive_int(row.p2), _positive_int(row.p3)
            if not plate or plate > 28:
                error(row, "F列盘号应填写1至28。")
            if not core or core > 12:
                error(row, "G列芯号应填写1至12。")
        elif row.endpoint_type == "熔纤盘":
            maximum_tray_count = (
                capacities_by_location.get(row.location_name, 72) // 12
                if row.location_type == "分纤箱"
                else 6
            )
            last_tray = chr(ord("A") + maximum_tray_count - 1)
            if row.p2.upper() not in {
                chr(ord("A") + index)
                for index in range(maximum_tray_count)
            }:
                error(row, f"F列熔纤盘应填写A至{last_tray}（当前分纤箱容量{maximum_tray_count * 12}芯）。")
            core = _positive_int(row.p3)
            if not core or core > 12:
                error(row, "G列熔纤盘芯位应填写1至12。")
            if row.p1:
                error(row, "熔纤盘E列必须保持为空。")
        elif row.endpoint_type == "分光器":
            try:
                ratio = int(splitter_count_from_model(row.p1))
            except ValueError:
                ratio = 0
                error(row, f"无法识别分光器型号“{row.p1}”，应包含1×4/8/16/32/64。")
            side = row.p2.upper()
            if side not in {"IN", "OUT"}:
                error(row, "F列分光器端口应填写IN或OUT。")
            if side == "IN" and row.p3:
                error(row, "分光器IN行的G列应为空。")
            if side == "OUT":
                out_port = _positive_int(row.p3)
                if not out_port or (ratio and out_port > ratio):
                    error(row, f"分光器OUT口应填写1至{ratio or 64}。")
        elif row.endpoint_type == "用户设备":
            if not row.p1:
                error(row, "E列应填写ONU设备或专线设备名称。")
            if row.p2 and row.p2.upper() != "IN":
                warning(row, "用户设备通常连接IN口。")
            if row.p3:
                error(row, "用户设备G列必须保持为空。")

        if row.connection and index in group_end_indexes:
            error(row, "H列填写了连接方式，但本组后面没有下一有效端点。")
        if index < len(rows) - 1 and index not in group_end_indexes:
            next_row = rows[index + 1]
            same_splitter_pair = (
                row.endpoint_type == "分光器"
                and row.p2.upper() == "IN"
                and next_row.endpoint_type == "分光器"
                and next_row.p2.upper() == "OUT"
                and next_row.p1 == row.p1
            )
            if same_splitter_pair and row.connection:
                warning(row, "相邻IN/OUT属于同一台分光器，H列不会另画外部跳纤；上联尾纤填在IN上一行，下联尾纤填在OUT行。")
            if row.connection:
                is_cable = "光缆" in row.connection
                if is_cable and row.downstream and row.downstream != next_row.location_name:
                    error(row, f"J列下联地点“{row.downstream}”与下一行地点“{next_row.location_name}”不一致。")
                if not is_cable and row.location_name != next_row.location_name:
                    warning(row, "跳纤连接的下一行位于不同地点，请确认是否应填写“光缆”。")
            elif index not in group_end_indexes and not (row.endpoint_type == "分光器" and row.p2.upper() == "IN"):
                warning(row, "H列为空，当前行不会连接到下一行。")

        if index > 0:
            previous = rows[index - 1]
            same_splitter_pair = (
                previous.endpoint_type == "分光器"
                and previous.p2.upper() == "IN"
                and row.endpoint_type == "分光器"
                and row.p2.upper() == "OUT"
                and row.p1 == previous.p1
            )
            if "光缆" in previous.connection and not row.jump_id:
                error(row, "上一行通过光缆连接到本行，本行A列应填写新的跳纤编号。")
            elif not previous.connection and not row.jump_id and not same_splitter_pair:
                error(row, "上一行已经结束连接，本行A列应填写新的跳纤编号。")
            if row.jump_id and previous.connection and "光缆" not in previous.connection:
                error(row, f"A列开始了新跳纤“{row.jump_id}”，但上一行H列仍是跳纤连接；请补齐上一组B端或清空H列。")

    if rows and not rows[0].jump_id:
        warning(rows[0], "第一条有效数据的A列为空；建议填写跳纤编号作为分组起点。")

    for index, row in enumerate(rows[1:], start=1):
        if index - 1 in group_end_indexes:
            continue
        previous = rows[index - 1]
        if previous.connection and "光缆" in previous.connection and row.upstream and row.upstream != previous.location_name:
            error(row, f"I列上联地点“{row.upstream}”与上一段地点“{previous.location_name}”不一致。")
    return issues


def splitter_count_from_model(model: str) -> int:
    import re

    match = re.search(r"1\s*[×xX:比*]\s*(4|8|16|32|64)", model or "")
    if not match:
        raise ValueError(model)
    return int(match.group(1))


def inspect_v12_template(path: Path) -> TemplateInspection:
    path = Path(path)
    issues: list[ValidationIssue] = []
    if not path.exists():
        return TemplateInspection(path, [], [], [ValidationIssue("错误", "文件不存在。")], ())
    if path.suffix.lower() != ".xlsx":
        return TemplateInspection(path, [], [], [ValidationIssue("错误", "请选择.xlsx格式的V12模板。")], ())
    sheet_names: tuple[str, ...] = ()
    rows: list[InputRow] = []
    try:
        workbook = load_workbook(path, data_only=True, read_only=True)
        sheet_names = tuple(workbook.sheetnames)
        if "简易输入" not in sheet_names:
            issues.append(ValidationIssue("错误", "缺少“简易输入”工作表。"))
        else:
            sheet = workbook["简易输入"]
            for excel_row in range(6, (sheet.max_row or 205) + 1):
                values = [clean_cell(sheet.cell(excel_row, column).value) for column in range(1, 14)]
                if not any(values[1:]):
                    continue
                if not values[2]:
                    issues.append(ValidationIssue("错误", "C列地点名称不能为空。", excel_row))
                if not values[3]:
                    issues.append(ValidationIssue("错误", "D列设备/端点类型不能为空。", excel_row))
                if values[2] and values[3]:
                    rows.append(InputRow(excel_row, *values))
        if "选项" not in sheet_names:
            issues.append(ValidationIssue("警告", "缺少“选项”工作表，下拉选项可能失效。"))
        if "分光器下挂关系" not in sheet_names:
            issues.append(ValidationIssue("警告", "缺少“分光器下挂关系”工作表，将不生成OBD映射页。"))
        workbook.close()
    except Exception as exc:
        issues.append(ValidationIssue("错误", f"Excel文件无法读取：{exc}"))
    if not rows and not any(issue.message == "缺少“简易输入”工作表。" for issue in issues):
        issues.append(ValidationIssue("错误", "“简易输入”工作表没有有效端点。"))
    issues.extend(validate_v12_rows(rows))
    mappings: list[object] = []
    if "分光器下挂关系" in sheet_names:
        try:
            mappings = read_obd_mappings(path, rows)
        except Exception as exc:
            issues.append(ValidationIssue("错误", f"“分光器下挂关系”填写错误：{exc}"))
    return TemplateInspection(path, rows, mappings, issues, sheet_names)


def _chain_visual_nodes(rows: list[InputRow]) -> list[tuple[InputRow, ...]]:
    nodes: list[tuple[InputRow, ...]] = []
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
            nodes.append((row, rows[index + 1]))
            index += 2
        else:
            nodes.append((row,))
            index += 1
    return nodes


def _chain_node_labels(node: tuple[InputRow, ...]) -> tuple[str, str]:
    row = node[0]
    if len(node) == 2:
        return f"{row.p1}分光器", f"IN → OUT{node[1].p3.zfill(2)}"
    endpoint_type = row.endpoint_type.upper()
    if endpoint_type == "5800":
        return "MA5800", f"5800-{row.p1}-{row.p2}-{row.p3}"
    if endpoint_type == "C600":
        return "中兴C600", f"C600-{row.p1}-{row.p2}-{row.p3}"
    if endpoint_type == "8600":
        return "瑞斯康达ITN8600", endpoint_label(row)
    if row.endpoint_type == "大客户上联设备":
        return "大客户上联设备", endpoint_label(row)
    if row.endpoint_type in {"ODF", "综合架"}:
        core = _positive_int(row.p3) or 1
        face = f"{chr(ord('A') + (core - 1) // 12)}{(core - 1) % 12 + 1}"
        return f"{row.endpoint_type}{row.p1}-ODU{row.p2}-{core:02d}c", face
    if row.endpoint_type == "光交":
        return f"{row.p1}-{row.p2}-{row.p3}c", ""
    if row.endpoint_type == "熔纤盘":
        return f"熔纤盘{row.p2}-{str(row.p3).zfill(2)}c", ""
    if row.endpoint_type == "用户设备":
        return row.p1 or "用户设备", f"{row.p2 or 'IN'}口"
    return endpoint_label(row), ""


def _chain_connection_label(value: str) -> tuple[str, str]:
    if "光缆" in value:
        return "光缆", ""
    parts = value.upper().split("-")
    if len(parts) >= 3 and parts[-1].endswith("M"):
        return f"{'/'.join(parts[:-1])} {parts[-1]}/1条", "光跳纤"
    return value, "光跳纤" if value else ""


def _add_chain_connector(msp: object, center: tuple[float, float], *, jumper: bool) -> None:
    color = 3 if jumper else 7
    msp.add_circle(center, 3.2, dxfattribs={"layer": "JUMPER" if jumper else "OPTICAL_CABLE", "color": color, "lineweight": 25})
    for offset in (-1.0, 1.0):
        msp.add_line(
            (center[0] - 1.8 + offset, center[1] - 2.0),
            (center[0] + 1.8 + offset, center[1] + 2.0),
            dxfattribs={"layer": "JUMPER" if jumper else "OPTICAL_CABLE", "color": color, "lineweight": 18},
        )


def build_generic_chain(rows: list[InputRow], mappings: list[object] | None = None) -> ezdxf.document.Drawing:
    """Build the portrait full-link overview in the user's reference style."""
    mappings = mappings or []
    nodes = _chain_visual_nodes(rows)
    mapping_by_splitter: dict[tuple[str, str], list[object]] = {}
    for mapping in mappings:
        key = (mapping.source.gpqx_box, mapping.source.splitter_id)
        mapping_by_splitter.setdefault(key, []).append(mapping)
    node_mappings = [
        mapping_by_splitter.get((node[0].location_name, node[0].p1), [])
        if node[0].endpoint_type == "分光器"
        else []
        for node in nodes
    ]
    maximum_branch_count = max((len(group) for group in node_mappings), default=0)
    branch_columns = min(8, maximum_branch_count)
    branch_rows = math.ceil(maximum_branch_count / 8) if maximum_branch_count else 0
    branch_extra = 70.0 + branch_rows * 32.0 if maximum_branch_count else 0.0
    node_step = 38.0
    width = max(210.0, 30.0 + branch_columns * 43.0)
    height = max(500.0, 150.0 + node_step * len(nodes) + branch_extra)
    doc = new_document()
    add_layer(doc, "CHAIN_GROUP", 7, 25)
    add_layer(doc, "CHAIN_NODE", 7, 18)
    msp = doc.modelspace()

    center_x = width / 2
    x_shift = center_x - 112.0
    cloud_y = height - 27.0
    cloud_points = [
        (88 + x_shift, cloud_y - 2, 0, 0, 0.45), (84 + x_shift, cloud_y + 5, 0, 0, 0.45),
        (90 + x_shift, cloud_y + 12, 0, 0, 0.45), (99 + x_shift, cloud_y + 13, 0, 0, 0.45),
        (106 + x_shift, cloud_y + 18, 0, 0, 0.45), (116 + x_shift, cloud_y + 16, 0, 0, 0.45),
        (123 + x_shift, cloud_y + 12, 0, 0, 0.45), (134 + x_shift, cloud_y + 9, 0, 0, 0.45),
        (139 + x_shift, cloud_y + 1, 0, 0, 0.45), (134 + x_shift, cloud_y - 7, 0, 0, 0.45),
        (124 + x_shift, cloud_y - 9, 0, 0, 0.45), (116 + x_shift, cloud_y - 12, 0, 0, 0.45),
        (106 + x_shift, cloud_y - 10, 0, 0, 0.45), (97 + x_shift, cloud_y - 12, 0, 0, 0.45),
    ]
    msp.add_lwpolyline(cloud_points, format="xyseb", close=True, dxfattribs={"layer": "CHAIN_NODE", "lineweight": 25})
    add_text(msp, "IP城域网", (center_x, cloud_y + 3), height=4.0, layer="TITLE")

    rack_x, rack_y, rack_w, rack_h = center_x - 16.0, height - 87.0, 32.0, 25.0
    rect(msp, rack_x, rack_y, rack_w, rack_h, layer="CHAIN_NODE", lineweight=25)
    for row_index in range(3):
        for column_index in range(2):
            rect(msp, rack_x + 4 + column_index * 13, rack_y + 4 + row_index * 6.5, 10, 4.5, layer="CHAIN_NODE")
    add_text(msp, "汇聚层节点", (center_x + 25, rack_y + rack_h / 2), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_line((center_x, cloud_y - 12), (center_x, rack_y + rack_h), dxfattribs={"layer": "OPTICAL_CABLE", "color": 7, "lineweight": 35})

    first_y = height - 125.0
    positions = [(center_x, first_y - index * node_step) for index in range(len(nodes))]
    card_width, card_height = 104.0, 14.0

    # Draw one location frame for each contiguous set of visual nodes.
    location_runs: list[tuple[int, int, str]] = []
    run_start = 0
    for index in range(1, len(nodes) + 1):
        if index == len(nodes) or nodes[index][0].location_name != nodes[run_start][0].location_name:
            location_runs.append((run_start, index - 1, nodes[run_start][0].location_name))
            run_start = index
    for start_index, end_index, location_name in location_runs:
        top = positions[start_index][1] + 21.0
        bottom = positions[end_index][1] - 12.0
        rect(msp, center_x - 87.0, bottom, 160.0, top - bottom, layer="CHAIN_GROUP", lineweight=25)
        add_text(msp, location_name, (center_x - 81.0, top - 6.0), height=2.7, layer="TITLE", align=TextEntityAlignment.MIDDLE_LEFT)

    for node, (x, y) in zip(nodes, positions):
        is_user = node[0].location_type == "用户端"
        color = 3 if is_user else 7
        rect(msp, x - card_width / 2, y - card_height / 2, card_width, card_height, layer="CHAIN_NODE", color=color, lineweight=25)
        main_label, sub_label = _chain_node_labels(node)
        add_text(msp, main_label, (x, y + (2.0 if sub_label else 0.0)), height=2.9, layer="TITLE", color=color)
        if sub_label:
            add_text(msp, sub_label, (x, y - 3.5), height=1.8, layer="LABEL", color=color)

    # Aggregation uplink to the first endpoint.
    first_top = positions[0][1] + card_height / 2
    aggregation_bottom = rack_y
    midpoint = (aggregation_bottom + first_top) / 2
    msp.add_line((center_x, aggregation_bottom), (center_x, first_top), dxfattribs={"layer": "OPTICAL_CABLE", "color": 7, "lineweight": 35})
    _add_chain_connector(msp, (center_x, midpoint), jumper=False)
    add_text(msp, "1000Base LX", (center_x + 7, midpoint), height=2.5, layer="LABEL", align=TextEntityAlignment.MIDDLE_LEFT)

    for index, (node, next_node) in enumerate(zip(nodes, nodes[1:])):
        connection = node[-1].connection
        start_y = positions[index][1] - card_height / 2
        end_y = positions[index + 1][1] + card_height / 2
        midpoint = (start_y + end_y) / 2
        is_jumper = bool(connection) and "光缆" not in connection
        layer = "JUMPER" if is_jumper else "OPTICAL_CABLE"
        color = 3 if is_jumper else 7
        msp.add_line((center_x, start_y), (center_x, end_y), dxfattribs={"layer": layer, "color": color, "lineweight": 50 if is_jumper else 35})
        _add_chain_connector(msp, (center_x, midpoint), jumper=is_jumper)
        label, sub_label = _chain_connection_label(connection or "内部连接")
        add_text(msp, label, (center_x + 7, midpoint + 2.2), height=2.35, layer="JUMPER_TEXT" if is_jumper else "CABLE_TEXT", color=color, align=TextEntityAlignment.MIDDLE_LEFT)
        if sub_label:
            add_text(msp, sub_label, (center_x + 7, midpoint - 2.2), height=1.9, layer="JUMPER_TEXT", color=color, align=TextEntityAlignment.MIDDLE_LEFT)

    # Draw the primary-splitter fan-out directly in the full-link overview.
    # Matching is exact: 简易输入 E列分光器名称 == 下挂关系 C列分光器编号,
    # and the OBD card label comes from 下挂关系 F列.
    for node_index, related in enumerate(node_mappings):
        if not related:
            continue
        source = related[0].source
        node_y = positions[node_index][1]
        root_y = node_y - card_height / 2 - 30.0
        strip_w, strip_h = 86.0, 15.0
        rect(msp, center_x - strip_w / 2, root_y + 10.0, strip_w, strip_h, layer="CHAIN_NODE", lineweight=25)
        add_text(msp, f"OUT01-{len(related):02d}口", (center_x, root_y + 17.5), height=2.3, layer="LABEL")
        root = (center_x, root_y)
        solid_marker(msp, root, 1.8)
        msp.add_line((center_x, node_y - card_height / 2), root, dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 35})
        add_text(msp, f"FC/SC 3M × {len(related)}条", (center_x + 7, root_y + 1.5), height=2.4, layer="JUMPER_TEXT", color=3, align=TextEntityAlignment.MIDDLE_LEFT)

        columns = min(8, len(related))
        rows_of_boxes = math.ceil(len(related) / 8)
        gap_x, box_h = 5.0, 23.0
        box_w = min(40.0, (width - 30.0 - gap_x * (columns - 1)) / columns)
        total_w = columns * box_w + (columns - 1) * gap_x
        left = (width - total_w) / 2
        for relation_index, allocation in enumerate(related):
            grid_row, grid_column = divmod(relation_index, 8)
            columns_this_row = min(8, len(related) - grid_row * 8)
            row_w = columns_this_row * box_w + (columns_this_row - 1) * gap_x
            row_left = (width - row_w) / 2
            box_x = row_left + grid_column * (box_w + gap_x)
            box_y = root_y - 45.0 - grid_row * 31.0
            target = (box_x + box_w / 2, box_y + box_h)
            msp.add_line(root, target, dxfattribs={"layer": "JUMPER", "color": 3, "lineweight": 25})
            rect(msp, box_x, box_y, box_w, box_h, layer="CHAIN_NODE", color=3, lineweight=25)
            add_text(msp, allocation.source.obd_box, (box_x + box_w / 2, box_y + 15.5), height=1.8, layer="TITLE", color=3)
            add_text(msp, allocation.source.obd_splitter_model, (box_x + box_w / 2, box_y + 8.0), height=1.45, layer="LABEL", color=3)
            add_text(msp, "二级分光器", (box_x + box_w / 2, box_y + 3.0), height=1.25, layer="LABEL", color=3)

    add_text(msp, "全端跳纤链路总图", (width / 2, 18.0), height=5.0, layer="TITLE")
    add_text(msp, "黑/白：光缆　绿色：光跳纤", (width / 2, 10.0), height=2.4, layer="LABEL")
    normalize_blue_to_white(doc)
    return doc


def import_document(source: ezdxf.document.Drawing, target: ezdxf.document.Drawing, offset_x: float) -> float:
    source_box = bbox.extents(source.modelspace(), fast=True)
    width = max(1.0, source_box.extmax.x - source_box.extmin.x)
    target_msp = target.modelspace()
    existing_ids = {id(entity) for entity in target_msp}
    importer = Importer(source, target)
    importer.import_modelspace()
    importer.finalize()
    matrix = Matrix44.translate(offset_x - source_box.extmin.x, -source_box.extmin.y, 0.0)
    for entity in target_msp:
        if id(entity) not in existing_ids:
            entity.transform(matrix)
    return width


def import_document_into_box(
    source: ezdxf.document.Drawing,
    target: ezdxf.document.Drawing,
    box_x: float,
    box_y: float,
    box_width: float,
    box_height: float,
) -> float:
    """Import one drawing, preserving aspect ratio and fitting it inside a box."""
    source_box = bbox.extents(source.modelspace(), fast=True)
    source_width = max(1.0, source_box.extmax.x - source_box.extmin.x)
    source_height = max(1.0, source_box.extmax.y - source_box.extmin.y)
    scale = min(1.0, box_width / source_width, box_height / source_height)
    placed_width = source_width * scale
    placed_height = source_height * scale
    target_x = box_x + (box_width - placed_width) / 2
    target_y = box_y + (box_height - placed_height) / 2

    target_msp = target.modelspace()
    existing_ids = {id(entity) for entity in target_msp}
    importer = Importer(source, target)
    importer.import_modelspace()
    importer.finalize()
    matrices = (
        Matrix44.translate(-source_box.extmin.x, -source_box.extmin.y, 0.0),
        Matrix44.scale(scale, scale, scale),
        Matrix44.translate(target_x, target_y, 0.0),
    )
    for entity in target_msp:
        if id(entity) in existing_ids:
            continue
        for matrix in matrices:
            entity.transform(matrix)
    return scale


def import_frame(source: ezdxf.document.Drawing, target: ezdxf.document.Drawing, page_x: float) -> tuple[float, float]:
    frame_box = bbox.extents(source.modelspace(), fast=True)
    frame_width = max(1.0, frame_box.extmax.x - frame_box.extmin.x)
    frame_height = max(1.0, frame_box.extmax.y - frame_box.extmin.y)
    target_msp = target.modelspace()
    existing_ids = {id(entity) for entity in target_msp}
    importer = Importer(source, target)
    importer.import_modelspace()
    importer.finalize()
    matrix = Matrix44.translate(page_x - frame_box.extmin.x, -frame_box.extmin.y, 0.0)
    for entity in target_msp:
        if id(entity) not in existing_ids:
            entity.dxf.layer = "SHEET_FRAME"
            entity.transform(matrix)
    return frame_width, frame_height


def load_frame_document(frame_path: Path, work_dir: Path) -> ezdxf.document.Drawing:
    """Load a DXF frame directly or convert a selected DWG through AutoCAD."""
    frame_path = frame_path.resolve()
    if not frame_path.exists():
        raise ValueError(f"图框模板不存在：{frame_path}")
    if frame_path.suffix.lower() == ".dxf":
        return ezdxf.readfile(frame_path)
    if frame_path.suffix.lower() != ".dwg":
        raise ValueError("图框模板仅支持DWG或DXF格式。")
    console = find_core_console()
    if console is None:
        raise ValueError("选择了DWG图框，但本机未找到AutoCAD，无法读取图框；可改选DXF图框。")
    work_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    temp_dwg = (work_dir / f"_frame_input_{token}.dwg").resolve()
    temp_dxf = temp_dwg.with_suffix(".dxf")
    shutil.copy2(frame_path, temp_dwg)
    subprocess.run(
        [str(console), "/i", str(temp_dwg), "/s", str(resource_path("export_current_dwg_to_dxf.scr")), "/l", "en-US"],
        cwd=str(work_dir.resolve()),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=120,
        check=False,
    )
    for _ in range(20):
        if temp_dxf.exists() and temp_dxf.stat().st_size > 0:
            document = ezdxf.readfile(temp_dxf)
            temp_dwg.unlink(missing_ok=True)
            temp_dxf.unlink(missing_ok=True)
            return document
        time.sleep(0.2)
    temp_dwg.unlink(missing_ok=True)
    temp_dxf.unlink(missing_ok=True)
    raise ValueError("DWG图框转换失败，请检查图框文件是否可正常打开。")


def merge_documents(documents: list[ezdxf.document.Drawing]) -> ezdxf.document.Drawing:
    target = ezdxf.new("R2007", setup=True)
    target.header["$INSUNITS"] = 4
    target.styles.get("Standard").dxf.font = "simfang.ttf"
    offset_x = 0.0
    for document in documents:
        offset_x += import_document(document, target, offset_x) + 25.0
    normalize_blue_to_white(target)
    return target


MACHINE_ROOM_LEGEND_X_OFFSETS = {
    "图例": 0.0,
    "尾纤/跳纤": 85.0,
    "跳纤/尾纤": 85.0,
    "光缆": 215.0,
    "设备内部": 325.0,
    "使用端口": 445.0,
}


def _text_anchor(entity: object):
    if entity.dxf.hasattr("align_point"):
        return entity.dxf.align_point
    return entity.dxf.insert


def _set_text_anchor(entity: object, x: float, y: float) -> None:
    point = _text_anchor(entity)
    entity.dxf.insert = (x, y, point.z)
    if entity.dxf.hasattr("align_point"):
        entity.dxf.align_point = (x, y, point.z)


def enlarge_diagram_text(
    document: ezdxf.document.Drawing,
    factor: float = 1.5,
) -> None:
    """Scale all diagram text and spread the standard legend labels."""
    for entity in document.entitydb.values():
        if not entity.is_alive:
            continue
        if entity.dxftype() == "TEXT":
            entity.dxf.height *= factor
        elif entity.dxftype() == "MTEXT":
            entity.dxf.char_height *= factor

    legend_entities = {
        entity.dxf.text.strip(): entity
        for entity in document.modelspace().query("TEXT")
        if entity.dxf.text.strip() in MACHINE_ROOM_LEGEND_X_OFFSETS
    }
    title = legend_entities.get("图例")
    if title is None:
        return
    title_point = _text_anchor(title)
    for value, entity in legend_entities.items():
        point = _text_anchor(entity)
        _set_text_anchor(
            entity,
            title_point.x + MACHINE_ROOM_LEGEND_X_OFFSETS[value],
            point.y,
        )


def enlarge_machine_room_panel_text(
    document: ezdxf.document.Drawing,
    factor: float = 1.5,
) -> None:
    """Backward-compatible name for the all-diagram text enlargement."""
    enlarge_diagram_text(document, factor)


def _place_document_group_in_frames(
    target: ezdxf.document.Drawing,
    documents: list[ezdxf.document.Drawing],
    frame_document: ezdxf.document.Drawing,
    start_page: int,
    documents_per_frame: int,
) -> int:
    """Place one homogeneous document group in 1-up, 2-up, 3-up, or 4-up frames."""
    if documents_per_frame not in {1, 2, 3, 4}:
        raise ValueError("每个图框仅支持放置1张、2张、3张或4张图。")
    if not documents:
        return start_page
    if documents_per_frame == 1:
        columns, rows = 1, 1
    elif documents_per_frame == 2:
        columns, rows = 2, 1
    elif documents_per_frame == 3:
        columns, rows = 3, 1
    else:
        columns, rows = 2, 2
    frame_box = bbox.extents(frame_document.modelspace(), fast=True)
    frame_width = max(1.0, frame_box.extmax.x - frame_box.extmin.x)
    frame_height = max(1.0, frame_box.extmax.y - frame_box.extmin.y)
    page_gap = 30.0
    if documents_per_frame == 3:
        left_margin, right_margin = 20.0, 10.0
        horizontal_gap = 8.0
    else:
        left_margin, right_margin = 30.0, 10.0
        horizontal_gap = 10.0
    bottom_margin, top_margin = 60.0, 10.0
    vertical_gap = 10.0
    slot_width = (
        frame_width
        - left_margin
        - right_margin
        - horizontal_gap * (columns - 1)
    ) / columns
    slot_height = (frame_height - bottom_margin - top_margin - vertical_gap * (rows - 1)) / rows

    page_count = math.ceil(len(documents) / documents_per_frame)
    for local_page in range(page_count):
        page_index = start_page + local_page
        page_x = page_index * (frame_width + page_gap)
        import_frame(frame_document, target, page_x)
        for slot_index in range(documents_per_frame):
            document_index = local_page * documents_per_frame + slot_index
            if document_index >= len(documents):
                break
            column_index = slot_index % columns
            row_index = slot_index // columns
            slot_x = page_x + left_margin + column_index * (slot_width + horizontal_gap)
            # Fill the top row first when using the 2×2 panel layout.
            slot_y = bottom_margin + (rows - 1 - row_index) * (slot_height + vertical_gap)
            import_document_into_box(
                documents[document_index],
                target,
                slot_x,
                slot_y,
                slot_width,
                slot_height,
            )
    return start_page + page_count


def merge_documents_with_frames(
    documents: list[ezdxf.document.Drawing],
    frame_document: ezdxf.document.Drawing,
    documents_per_frame: int = 2,
) -> ezdxf.document.Drawing:
    """Lay out one document group in identical sheet frames."""
    target = ezdxf.new("R2007", setup=True)
    target.header["$INSUNITS"] = 4
    target.styles.get("Standard").dxf.font = "simfang.ttf"
    add_layer(target, "SHEET_FRAME", 7)
    _place_document_group_in_frames(target, documents, frame_document, 0, documents_per_frame)
    normalize_blue_to_white(target)
    return target


def merge_chain_and_panel_documents_with_frames(
    chain_documents: list[ezdxf.document.Drawing],
    panel_documents: list[ezdxf.document.Drawing],
    frame_document: ezdxf.document.Drawing,
    panels_per_frame: int = 4,
) -> ezdxf.document.Drawing:
    """Use one frame per full-link diagram and the selected layout for panels."""
    target = ezdxf.new("R2007", setup=True)
    target.header["$INSUNITS"] = 4
    target.styles.get("Standard").dxf.font = "simfang.ttf"
    add_layer(target, "SHEET_FRAME", 7)
    next_page = _place_document_group_in_frames(target, chain_documents, frame_document, 0, 1)
    _place_document_group_in_frames(
        target,
        panel_documents,
        frame_document,
        next_page,
        panels_per_frame,
    )
    normalize_blue_to_white(target)
    return target


def find_core_console() -> Path | None:
    candidates = sorted(Path("C:/Program Files/Autodesk").glob("AutoCAD */accoreconsole.exe"), reverse=True)
    return candidates[0] if candidates else None


def convert_to_dwg(dxf_path: Path) -> Path | None:
    dxf_path = dxf_path.resolve()
    console = find_core_console()
    if console is None:
        return None
    script = resource_path("convert_to_dwg2007.scr")
    dwg_path = dxf_path.with_suffix(".dwg")
    # AutoCAD Core Console may mis-handle a Chinese input filename when invoked
    # from a frozen Python process. Convert an ASCII-named temporary copy and
    # then restore the requested Chinese output name.
    token = uuid.uuid4().hex[:10]
    temp_dxf = dxf_path.parent / f"_cad_convert_{token}.dxf"
    temp_dwg = temp_dxf.with_suffix(".dwg")
    shutil.copy2(dxf_path, temp_dxf)
    for _ in range(2):
        completed = subprocess.run(
            [str(console), "/i", str(temp_dxf), "/s", str(script), "/l", "en-US"],
            cwd=str(dxf_path.parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=120,
            check=False,
        )
        for _ in range(10):
            if temp_dwg.exists() and temp_dwg.stat().st_size > 0:
                if dwg_path.exists():
                    dwg_path.unlink()
                temp_dwg.replace(dwg_path)
                temp_dxf.unlink(missing_ok=True)
                return dwg_path
            time.sleep(0.2)
        if completed.returncode == 0:
            break
    temp_dxf.unlink(missing_ok=True)
    temp_dwg.unlink(missing_ok=True)
    return None


@dataclass(frozen=True)
class GenerationResult:
    dxf: Path
    dwg: Path | None
    png: Path | None
    endpoint_count: int
    mapping_count: int
    warning: str = ""


def generate_v12_cad(
    input_path: Path,
    output_dir: Path,
    make_preview: bool = True,
    frame_path: Path | None = None,
    use_frame: bool = True,
    panels_per_frame: int = 4,
) -> GenerationResult:
    if panels_per_frame not in {1, 2, 3, 4}:
        raise ValueError("每个图框的面板图数量必须是1、2、3或4。")
    inspection = inspect_v12_template(input_path)
    if inspection.errors:
        details = "\n".join(f"- {issue.display}" for issue in inspection.errors[:12])
        raise ValueError(f"输入模板检查未通过：\n{details}")
    rows = inspection.rows
    mappings = inspection.mappings
    chain_documents = [build_generic_chain(group, mappings) for group in split_input_groups(rows)]
    detailed = build_site_documents(rows, mappings)
    for document in [*chain_documents, *detailed.values()]:
        enlarge_diagram_text(document)
    documents: list[ezdxf.document.Drawing] = [*chain_documents, *detailed.values()]
    warning = ""

    output_dir.mkdir(parents=True, exist_ok=True)
    # Use the imported workbook name so project outputs can be matched back to
    # their source template without opening either file.
    safe_name = "".join(character for character in input_path.stem if character not in '\\/:*?"<>|').strip(" .")
    if not safe_name:
        safe_name = "".join(character for character in rows[0].location_name if character not in '\\/:*?"<>|') or "全端"
    safe_name = safe_name[:120].rstrip(" .")
    dxf_path = output_dir / f"{safe_name}_全端跳纤合并图.dxf"
    if use_frame:
        frame_document = load_frame_document(frame_path, output_dir) if frame_path else default_frame()
        merged = merge_chain_and_panel_documents_with_frames(
            chain_documents,
            list(detailed.values()),
            frame_document,
            panels_per_frame,
        )
    else:
        merged = merge_documents(documents)
    merged.saveas(dxf_path)
    png_path = dxf_path.with_suffix(".png") if make_preview else None
    if png_path:
        from ezdxf.addons.drawing.matplotlib import qsave

        qsave(merged.modelspace(), str(png_path), bg="#FFFFFF", dpi=150)
    dwg_path = convert_to_dwg(dxf_path)
    return GenerationResult(dxf_path, dwg_path, png_path, len(rows), len(mappings), warning)


def generate_standard_machine_room(output_dir: Path, make_preview: bool = True) -> GenerationResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    document = build_merged_document()
    dxf_path = output_dir / "机房OLT完整机柜合并图_华为MA5800H_中兴C600.dxf"
    document.saveas(dxf_path)
    png_path = dxf_path.with_suffix(".png") if make_preview else None
    if png_path:
        from ezdxf.addons.drawing.matplotlib import qsave

        qsave(document.modelspace(), str(png_path), bg="#FFFFFF", dpi=150)
    return GenerationResult(dxf_path, convert_to_dwg(dxf_path), png_path, 0, 0)


class FullCadApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME} V{APP_VERSION}")
        self.geometry("900x600")
        self.minsize(800, 540)
        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar(value=str(Path.home() / "Documents" / "跳纤CAD输出"))
        self.preview_var = tk.BooleanVar(value=True)
        self.use_frame_var = tk.BooleanVar(value=True)
        self.frame_var = tk.StringVar(value="内置图框模板")
        self.panel_frame_count_var = tk.StringVar(value="4")
        self.status_var = tk.StringVar(value="请选择V12至V30输入模板；V30支持2–20条同路由跳纤共用面板。")
        self.last_inspection: TemplateInspection | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"), foreground="#1F4E78")
        root = ttk.Frame(self, padding=22)
        root.pack(fill="both", expand=True)
        root.columnconfigure(1, weight=1)
        ttk.Label(root, text=APP_NAME, style="Title.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 20))

        ttk.Label(root, text="V12至V30输入表（V30新增面板合并组，同组2–20条）").grid(row=1, column=0, sticky="w", pady=8)
        ttk.Entry(root, textvariable=self.input_var).grid(row=1, column=1, sticky="ew", padx=10)
        ttk.Button(root, text="选择…", command=self.choose_input).grid(row=1, column=2)

        ttk.Label(root, text="输出文件夹").grid(row=2, column=0, sticky="w", pady=8)
        ttk.Entry(root, textvariable=self.output_var).grid(row=2, column=1, sticky="ew", padx=10)
        ttk.Button(root, text="选择…", command=self.choose_output).grid(row=2, column=2)

        ttk.Label(root, text="图框模板").grid(row=3, column=0, sticky="w", pady=8)
        ttk.Entry(root, textvariable=self.frame_var, state="readonly").grid(row=3, column=1, sticky="ew", padx=10)
        frame_buttons = ttk.Frame(root)
        frame_buttons.grid(row=3, column=2, sticky="w")
        ttk.Button(frame_buttons, text="选择…", command=self.choose_frame).pack(side="left")
        ttk.Button(frame_buttons, text="内置", command=self.reset_frame).pack(side="left", padx=(5, 0))

        options = ttk.Frame(root)
        options.grid(row=4, column=1, sticky="w", padx=10, pady=8)
        ttk.Checkbutton(options, text="使用图框", variable=self.use_frame_var).pack(side="left")
        ttk.Label(options, text="面板每框").pack(side="left", padx=(18, 5))
        self.panel_frame_count_box = ttk.Combobox(
            options,
            textvariable=self.panel_frame_count_var,
            values=("1", "2", "3", "4"),
            state="readonly",
            width=4,
        )
        self.panel_frame_count_box.pack(side="left")
        ttk.Label(options, text="张").pack(side="left", padx=(4, 0))
        ttk.Checkbutton(options, text="同时生成PNG预览", variable=self.preview_var).pack(side="left", padx=(18, 0))
        ttk.Label(root, text="全部图纸文字放大1.5倍；全程链路图固定每框1张，其他面板可选择每框1、2、3或4张。", foreground="#5B6573").grid(row=5, column=1, sticky="w", padx=10)

        ttk.Separator(root).grid(row=6, column=0, columnspan=3, sticky="ew", pady=18)
        button_frame = ttk.Frame(root)
        button_frame.grid(row=7, column=0, columnspan=3, sticky="w")
        self.generate_button = ttk.Button(button_frame, text="根据输入表生成合并CAD", command=self.start_v12)
        self.generate_button.pack(side="left", padx=(0, 10))
        self.inspect_button = ttk.Button(button_frame, text="导入并检查模板", command=self.preview_template)
        self.inspect_button.pack(side="left", padx=(0, 10))
        ttk.Button(button_frame, text="导出内置V30模板", command=self.export_template).pack(side="left")

        ttk.Label(root, textvariable=self.status_var, foreground="#166534", wraplength=790).grid(row=8, column=0, columnspan=3, sticky="w", pady=(22, 8))
        self.log = tk.Text(root, height=8, wrap="word", font=("Consolas", 9), bg="#F7FAFC")
        self.log.grid(row=9, column=0, columnspan=3, sticky="nsew")
        root.rowconfigure(9, weight=1)

    def choose_input(self) -> None:
        selected = filedialog.askopenfilename(title="选择V12至V30输入模板", filetypes=[("Excel文件", "*.xlsx"), ("所有文件", "*.*")])
        if selected:
            self.input_var.set(selected)
            self.last_inspection = None
            self.status_var.set("已选择Excel，请先点击“导入并检查模板”。")

    def choose_output(self) -> None:
        selected = filedialog.askdirectory(title="选择输出文件夹")
        if selected:
            self.output_var.set(selected)

    def choose_frame(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择图框模板",
            filetypes=[("CAD图框", ("*.dwg", "*.dxf")), ("DWG文件", "*.dwg"), ("DXF文件", "*.dxf")],
        )
        if selected:
            self.frame_var.set(selected)
            self.use_frame_var.set(True)

    def reset_frame(self) -> None:
        self.frame_var.set("内置图框模板")
        self.use_frame_var.set(True)

    def export_template(self) -> None:
        destination = filedialog.asksaveasfilename(title="保存V30面板合并输入模板", defaultextension=".xlsx", initialfile="通用跳纤CAD简易输入模板_v30.xlsx", filetypes=[("Excel文件", "*.xlsx")])
        if not destination:
            return
        create_template(Path(destination))
        messagebox.showinfo("完成", f"模板已保存：\n{destination}")

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.generate_button.configure(state=state)
        self.inspect_button.configure(state=state)

    def preview_template(self) -> None:
        if not self.input_var.get():
            messagebox.showwarning("缺少输入", "请先选择V12输入模板。")
            return
        inspection = inspect_v12_template(Path(self.input_var.get()))
        self.last_inspection = inspection
        self._show_inspection(inspection)

    def _show_inspection(self, inspection: TemplateInspection) -> None:
        window = tk.Toplevel(self)
        window.title(f"输入模板导入预览与检查 - {inspection.path.name}")
        window.geometry("1120x700")
        window.minsize(920, 560)
        window.transient(self)

        container = ttk.Frame(window, padding=14)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(2, weight=1)
        status = "检查通过，可以生成CAD" if inspection.valid else "检查未通过，请先修正错误"
        color = "#166534" if inspection.valid else "#B91C1C"
        ttk.Label(container, text=status, font=("Microsoft YaHei UI", 14, "bold"), foreground=color).grid(row=0, column=0, sticky="w")
        summary = (
            f"有效端点：{len(inspection.rows)}　输入组数：{inspection.input_group_count}　地点：{inspection.location_count}　"
            f"OBD映射：{len(inspection.mappings)}　错误：{len(inspection.errors)}　警告：{len(inspection.warnings)}"
        )
        ttk.Label(container, text=summary).grid(row=1, column=0, sticky="w", pady=(5, 10))

        columns = ("row", "panel_group", "location_type", "location", "endpoint", "capacity", "address", "connection", "next")
        tree = ttk.Treeview(container, columns=columns, show="headings", height=16)
        headings = {
            "row": "Excel行", "location_type": "地点类型", "location": "地点名称",
            "panel_group": "面板合并组", "endpoint": "设备/端点", "capacity": "分纤箱容量", "address": "解析后的地址", "connection": "H列连接",
            "next": "连接到下一端点",
        }
        widths = {"row": 65, "panel_group": 105, "location_type": 105, "location": 185, "endpoint": 100, "capacity": 90, "address": 220, "connection": 110, "next": 235}
        for column in columns:
            tree.heading(column, text=headings[column])
            tree.column(column, width=widths[column], anchor="center" if column in {"row", "panel_group", "location_type", "endpoint", "capacity", "connection"} else "w")
        for index, row in enumerate(inspection.rows):
            next_text = ""
            if row.connection and index + 1 < len(inspection.rows):
                next_row = inspection.rows[index + 1]
                next_text = f"{next_row.location_name} / {endpoint_label(next_row)}"
            capacity_text = ""
            if row.location_type == "分纤箱":
                try:
                    capacity_text = f"{distribution_box_capacity(inspection.rows, row.location_name)}芯"
                except ValueError:
                    capacity_text = f"{row.capacity or '填写错误'}"
            tree.insert("", "end", values=(row.excel_row, row.panel_group, row.location_type, row.location_name, row.endpoint_type, capacity_text, endpoint_label(row), row.connection, next_text))
        scroll_y = ttk.Scrollbar(container, orient="vertical", command=tree.yview)
        scroll_x = ttk.Scrollbar(container, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        tree.grid(row=2, column=0, sticky="nsew")
        scroll_y.grid(row=2, column=1, sticky="ns")
        scroll_x.grid(row=3, column=0, sticky="ew")

        issue_frame = ttk.LabelFrame(container, text="检查结果", padding=8)
        issue_frame.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        issue_text = tk.Text(issue_frame, height=8, wrap="word", font=("Microsoft YaHei UI", 9), bg="#FFFDF7")
        issue_text.pack(fill="both", expand=True)
        if inspection.issues:
            for issue in inspection.issues:
                issue_text.insert("end", f"[{issue.level}] {issue.display}\n")
        else:
            issue_text.insert("end", "未发现错误或警告。端点顺序、地址范围和连接关系检查通过。")
        issue_text.configure(state="disabled")
        self.status_var.set(status + "；" + summary)
        self.log.insert("end", status + "；" + summary + "\n")
        self.log.see("end")

    def start_v12(self) -> None:
        if not self.input_var.get():
            messagebox.showwarning("缺少输入", "请先选择V12输入模板。")
            return
        path = Path(self.input_var.get())
        inspection = inspect_v12_template(path)
        self.last_inspection = inspection
        if not inspection.valid:
            self._show_inspection(inspection)
            messagebox.showerror("模板检查未通过", "发现填写错误，已打开检查结果；修正后再生成CAD。")
            return
        selected_frame = None if self.frame_var.get().startswith("内置图框模板") else Path(self.frame_var.get())
        panels_per_frame = int(self.panel_frame_count_var.get())
        self._start(
            lambda: generate_v12_cad(
                path,
                Path(self.output_var.get()),
                self.preview_var.get(),
                frame_path=selected_frame,
                use_frame=self.use_frame_var.get(),
                panels_per_frame=panels_per_frame,
            )
        )

    def _start(self, task) -> None:
        self._set_busy(True)
        self.status_var.set("正在生成CAD，请稍候……")
        threading.Thread(target=self._run, args=(task,), daemon=True).start()

    def _run(self, task) -> None:
        try:
            result: GenerationResult = task()
            paths = [result.dxf]
            if result.dwg:
                paths.append(result.dwg)
            if result.png:
                paths.append(result.png)
            message = "生成完成：" + "、".join(path.name for path in paths)
            if result.endpoint_count:
                message += f"；端点{result.endpoint_count}个，OBD映射{result.mapping_count}条"
            if result.warning:
                message += f"；提示：{result.warning}"
            self.after(0, lambda: self._finish(message, None))
        except Exception as exc:
            self.after(0, self._finish, "生成失败。", str(exc))

    def _finish(self, message: str, error: str | None) -> None:
        self._set_busy(False)
        self.status_var.set(message)
        self.log.insert("end", message + (f"\n{error}" if error else "") + "\n")
        self.log.see("end")
        if error:
            messagebox.showerror("生成失败", error)
        else:
            messagebox.showinfo("完成", message)


def run_packaged_self_test(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    sample = output_dir / "example.xlsx"
    create_template(sample)
    result = generate_v12_cad(sample, output_dir, make_preview=False)
    (output_dir / "EXE自检结果.json").write_text(
        json.dumps(
            {
                "status": "ok",
                "dxf": result.dxf.name,
                "dwg": result.dwg.name if result.dwg else None,
                "endpoint_count": result.endpoint_count,
                "mapping_count": result.mapping_count,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        index = sys.argv.index("--self-test")
        destination = Path(sys.argv[index + 1]) if len(sys.argv) > index + 1 else Path.cwd() / "exe_self_test"
        run_packaged_self_test(destination)
    else:
        FullCadApp().mainloop()
