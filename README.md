# Fiber Patch CAD

[简体中文](README.zh-CN.md) · [Sample workbook](docs/example.xlsx) · [Sample DXF](docs/example.dxf) · [Contributing](CONTRIBUTING.md)

Turn an Excel patch list into editable CAD drawings for fiber access networks. The same rows drive both the end-to-end route and the equipment panels, so a change to a core number only needs to be entered once.

The desktop interface, workbook headers and drawing labels are in **Simplified Chinese**. This public edition includes a synthetic example, a simple sheet border and a Python API. No activation is required.

The maintainer and colleagues use this workflow to prepare fiber patching drawings at work. All examples here use fictional sites and ports.

## Follow a jumper from Excel to CAD

<table>
<tr><th>Excel input · rows 6–9</th><th>DXF route detail</th></tr>
<tr><td valign="top">

**Demo equipment room**

- J1A · 5800-1-3-5
- FC-SC-15M
- ODF1-ODU1-01c

**Fiber cable to CAB-01**

- J1B · A-1-1c
- FC-FC-3M
- B-6-8c

Change G6 from 5 to 7 and export again. The first route should now show <code>5800-1-3-7</code>.

</td><td width="44%"><img src="docs/route.png" alt="Demo PON 5 → ODF 01 → CAB-01 A-1-1c → B-6-8c"></td></tr>
</table>

Both routes share the equipment room (left) and the cabinet (right). Green lines trace the jumpers. Open the image to zoom in.

![Demo and CAB-01](docs/panels.png)

## Try it on Windows

Use Python 3.12 with Tkinter. Run these commands in PowerShell.

```powershell
git clone https://github.com/lancer-1991/fiber-patch-cad.git
cd fiber-patch-cad
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe full_cad_app.py --self-test output
```

Open the DXF in `output`. The example shows two routes from PON ports 5 and 6 through ODF cores 1 and 2 to cabinet CAB-01. Each route has its own overview. The two routes share one equipment-room panel and one cabinet panel.

DXF generation works without AutoCAD. If the app finds AutoCAD Core Console under `C:\Program Files\Autodesk`, it also attempts DWG conversion. Use a CAD viewer with a Chinese font such as FangSong (`simfang.ttf`). The diagrams are schematic. Verify port assignments against site records before installation.

## Draw your own routes

Launch `.\.venv\Scripts\python.exe full_cad_app.py`. Open a copy of `output/example.xlsx` or select **导出内置V30模板** to create a starter workbook. The public starter uses the V30 column layout with basic dropdowns.

Edit **简易输入** starting at row 6. Replace the sample rows and keep the sheet names unchanged.

| Columns | Meaning |
| --- | --- |
| A | Start a local jumper with an ID. Leave subsequent rows blank in A to continue it. |
| B–D | Site type, site name and equipment type. |
| E–G | Equipment number, slot and port for an OLT. Rack, ODU and core for an ODF. Face, tray and core for a cabinet. |
| H | Connection to the next endpoint. Use a patch cord model such as `FC-SC-3M`, or `光缆` between sites. Leave the end of a route blank. |
| I–K | Upstream site, downstream site and notes. |
| L | Distribution box capacity in cores (48, 72, 96 or 144). |
| M | Optional panel group. Give 2–20 compatible jumpers at the same site the same group name to share a panel. |

For splitter branches, use **分光器下挂关系** to map output ports to downstream boxes. Select **导入并检查模板** to review validation results, then **根据输入表生成合并CAD** to export. Choose one to four panels per sheet or supply your own frame. Use a fresh output folder to avoid replacing earlier drawings.

## Python API

```python
from pathlib import Path
from full_cad_app import generate_v12_cad

result = generate_v12_cad(Path("output/example.xlsx"), Path("drawings"),
                          make_preview=True, panels_per_frame=2)
print(result.dxf)
```

Run the tests with `python -m unittest discover -s tests`. Please use synthetic site names and routes in issues and pull requests.

## License

[MIT](LICENSE). AutoCAD and fonts are separate products and are not distributed here.
