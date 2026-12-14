# Fiber Patch CAD · 光纤跳接制图

[English](README.md) · [示例表格](docs/example.xlsx) · [示例图纸](docs/example.dxf) · [参与开发](CONTRIBUTING.md)

把一份 Excel 跳纤表生成可编辑的链路总图和设备面板图。端口或芯号有变化时，修改表格后重新出图即可。维护者和同事已在日常工作中使用这套制图流程。这里的站点、端口和图纸均为虚构示例。

## 从表格追踪一条光路

<table>
<tr><th>Excel 输入 · 简易输入第 6–9 行</th><th>DXF 链路局部</th></tr>
<tr><td valign="top">

**机房 Demo**

- J1A · 5800-1-3-5
- FC-SC-15M
- ODF1-ODU1-01c

**光缆至 CAB-01**

- J1B · A-1-1c
- FC-FC-3M
- B-6-8c

把 G6 从 5 改为 7 后再导出，核对第一条光路的设备标注变为 <code>5800-1-3-7</code>。

</td><td width="44%"><img src="docs/route.png" alt="Demo PON 5 → ODF 01 → CAB-01 A-1-1c → B-6-8c"></td></tr>
</table>

两条光路共用机房面板（左）和光交箱面板（右）。绿色线条表示跳纤。点击图片可放大。

![Demo and CAB-01](docs/panels.png)

## 运行示例

在 Windows 上安装带 Tkinter 的 Python 3.12。下载源码并解压后，在包含 `requirements.txt` 的目录中打开 PowerShell，执行以下命令。请使用新的输出目录，避免覆盖同名文件。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe full_cad_app.py --self-test output
```

打开 `output` 中的 DXF。两条光路从 PON 口 5、6 出发，分别经 ODF 第 1、2 芯接到 CAB-01。每条光路有一张总图。示例图使用每框两张面板，程序默认每框四张。

生成 DXF 无需安装 AutoCAD。若在 `C:\Program Files\Autodesk` 下找到 AutoCAD Core Console，程序还会尝试转换为 DWG。中文显示异常时，请检查查看器是否能使用仿宋等中文字体。图纸仅作示意，施工前请对照现场台账核实端口。

## 绘制自己的跳纤图

运行 `.\.venv\Scripts\python.exe full_cad_app.py`。复制自检生成的 `example.xlsx` 或点击「导出内置V30模板」。保留工作表名称，从「简易输入」第 6 行替换示例数据。

| 列 | 填写内容 |
| --- | --- |
| A | 每段本地跳纤的首行填编号，续行留空。 |
| B–D | 地点类型、地点名称、设备或端点类型。 |
| E–G | OLT 填设备号、槽位、端口。ODF 填架号、ODU、芯号。光交填面、盘、芯号。 |
| H | 到下一行的连接。跳纤填型号，如 `FC-SC-3M`，跨站填「光缆」，末端留空。 |
| I–K | 上联地点、下联地点、备注。 |
| L | 分纤箱容量，可选 48、72、96、144 芯。 |
| M | 可选。同一地点 2–20 条兼容跳纤填写相同组名即可共用面板。 |

有分光器时，在「分光器下挂关系」填写输出端口与下联箱的对应关系。点击「导入并检查模板」，核对提示后选择「根据输入表生成合并CAD」。可选每框 1–4 张面板，也可以使用自己的图框。

## Python 接口

```python
from pathlib import Path
from full_cad_app import generate_v12_cad

result = generate_v12_cad(Path("output/example.xlsx"), Path("drawings"),
                          make_preview=True, panels_per_frame=2)
print(result.dxf)
```

## 反馈与许可

按[贡献指南](CONTRIBUTING.md)运行测试或提交问题。请仅使用虚构数据，勿附工程原件或现场信息。

本项目采用 [MIT 许可证](LICENSE)。AutoCAD 和字体需自行准备。
