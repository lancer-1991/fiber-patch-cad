from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable


@dataclass(frozen=True)
class SplitterObdInput:
    gpqx_box: str
    splitter_id: str
    splitter_model: str
    out_port: int
    obd_box: str
    fusion_cores: int
    used_sequence: int = 1
    obd_tray: str = "A"
    obd_core: int = 1
    upstream_destination: str = ""
    obd_splitter_model: str = "插片式1×4"
    requested_start_core: int | None = None


@dataclass(frozen=True)
class SplitterObdAllocation:
    source: SplitterObdInput
    gpqx_start_core: int
    gpqx_end_core: int
    gpqx_used_core: int


def splitter_ratio(model: str) -> int:
    match = re.search(r"1\s*[×xX:比]\s*(4|8|16|32|64)", model)
    if not match:
        raise ValueError(f"无法识别分光器型号：{model}")
    return int(match.group(1))


def allocate_obd_mappings(
    rows: Iterable[SplitterObdInput],
    *,
    first_downstream_core: int = 13,
    maximum_core: int | dict[str, int] = 72,
) -> list[SplitterObdAllocation]:
    # Core allocation is continuous inside one GPQX box, even when the rows
    # switch to another splitter. Example: splitter 1 uses cores 13-44, so
    # splitter 2 must continue at core 45 instead of restarting at core 13.
    next_core: dict[str, int] = {}
    occupied_ranges: dict[str, list[tuple[int, int]]] = {}
    used_out_ports: set[tuple[str, str, int]] = set()
    allocations: list[SplitterObdAllocation] = []
    for row in rows:
        if not row.gpqx_box or not row.splitter_id or not row.obd_box:
            raise ValueError("GPQX箱号、分光器编号和OBD箱号不能为空")
        ratio = splitter_ratio(row.splitter_model)
        if not 1 <= row.out_port <= ratio:
            raise ValueError(f"{row.splitter_model}不存在OUT{row.out_port:02d}")
        if not 1 <= row.fusion_cores <= 12:
            raise ValueError("熔接芯数仅支持1至12芯")
        if not 1 <= row.used_sequence <= row.fusion_cores:
            raise ValueError("使用芯序必须位于本次熔接芯数范围内")
        if row.obd_tray.upper() not in ("A", "B") or not 1 <= row.obd_core <= 12:
            raise ValueError("OBD熔纤盘仅支持A/B盘，每盘1至12芯")

        out_key = (row.gpqx_box, row.splitter_id, row.out_port)
        if out_key in used_out_ports:
            raise ValueError(f"{row.gpqx_box}/{row.splitter_id}/OUT{row.out_port:02d}重复")
        used_out_ports.add(out_key)

        start = (
            row.requested_start_core
            if row.requested_start_core is not None
            else next_core.get(row.gpqx_box, first_downstream_core)
        )
        if start < 1:
            raise ValueError(f"{row.gpqx_box}/{row.splitter_id}起始纤芯必须大于等于1")
        end = start + row.fusion_cores - 1
        box_capacity = (
            maximum_core.get(row.gpqx_box, 72)
            if isinstance(maximum_core, dict)
            else maximum_core
        )
        if end > box_capacity:
            raise ValueError(f"{row.gpqx_box}/{row.splitter_id}分配至第{end}芯，超出{box_capacity}芯容量")
        for occupied_start, occupied_end in occupied_ranges.get(row.gpqx_box, []):
            if start <= occupied_end and end >= occupied_start:
                raise ValueError(
                    f"{row.gpqx_box}/{row.splitter_id}分配{start}-{end}芯，"
                    f"与已有{occupied_start}-{occupied_end}芯重叠"
                )
        used = start + row.used_sequence - 1
        allocations.append(SplitterObdAllocation(row, start, end, used))
        occupied_ranges.setdefault(row.gpqx_box, []).append((start, end))
        next_core[row.gpqx_box] = max(next_core.get(row.gpqx_box, first_downstream_core), end + 1)
    return allocations
