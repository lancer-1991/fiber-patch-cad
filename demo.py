"""Generate public example data and a neutral sheet border locally."""
import ezdxf
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation


def default_frame():
    doc = ezdxf.new("R2007", setup=True)
    for inset in (0, 5):
        doc.modelspace().add_lwpolyline(
            [(inset, inset), (420-inset, inset), (420-inset, 297-inset), (inset, 297-inset)],
            close=True,
        )
    return doc


def create_template(path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "简易输入"
    options = workbook.create_sheet("选项")
    mapping = workbook.create_sheet("分光器下挂关系")
    for tab, headings in [
        (sheet, "跳纤编号 地点类型 地点名称 设备/端点类型 设备号/面/型号 槽/ODU/盘 端口/芯号 连接到下一行 上联地点 下联地点 备注 分纤箱容量 面板合并组"),
        (mapping, "序号 GPQX箱号 分光器编号 分光器型号 OUT口 OBD箱号 熔接芯数 使用芯序 OBD熔纤盘 OBD芯位 上联去向 GPQX分配起始芯 下联分光器型号"),
    ]:
        tab["A1"] = "Fiber Patch CAD  /  " + tab.title
        tab["A2"] = "请从第6行开始填写。示例数据可以替换。"
        tab.freeze_panes = "D6"
        for col, name in enumerate(headings.split(), 1):
            cell = tab.cell(5, col, name)
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.font = Font(color="FFFFFF", bold=True)
            tab.column_dimensions[get_column_letter(col)].width = 24
    for col, choices in [
        ("B", "机房,光交,分纤箱,2槽位分纤箱（OBD箱）,用户端"),
        ("D", "5800,C600,8600,大客户上联设备,ODF,综合架,光交,熔纤盘,分光器,用户设备,其他"),
        ("L", "48,72,96,144"),
    ]:
        options.append([col, *choices.split(",")])
        rule = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True)
        sheet.add_data_validation(rule)
        rule.add(f"{col}6:{col}205")
    for n in (1, 2):
        sheet.append([f"J{n}A", "机房", "Demo", "5800", 1, 3, n+4, "FC-SC-15M", None, None, None, None, "Room"])
        sheet.append([None, "机房", "Demo", "ODF", 1, 1, n, "光缆", None, "CAB-01"])
        sheet.append([f"J{n}B", "光交", "CAB-01", "光交", "A", 1, n, "FC-FC-3M", "Demo", None, None, None, "Cabinet"])
        sheet.append([None, "光交", "CAB-01", "光交", "B", 6, n+7])
    workbook.save(path)
