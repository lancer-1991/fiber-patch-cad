# 参与开发 · Contributing

[中文指南](README.zh-CN.md) · [English guide](README.md) · [Issues](https://github.com/lancer-1991/fiber-patch-cad/issues/new/choose)

## 复现问题 · Reproduce

先用自检命令生成示例工作簿。说明改了哪些单元格、预期端口、实际结果和软件版本。请勿提交真实工程表格、图纸、站点标识、坐标、客户信息或含个人路径的日志。

Start from the self-test workbook. Report the cells you changed, the expected ports, the observed result and your environment. Only share synthetic data. Keep production workbooks, drawings, coordinates, customer information and local paths private.

## 验证修改 · Verify

在仓库根目录按 README 安装依赖，再运行以下命令。自检请使用空目录。
Install dependencies as described in the README. Run these commands from the project root with a fresh output folder.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe full_cad_app.py --self-test output-check
git diff --cached
```

每个 PR 专注一个问题。修改出图逻辑时，请加回归测试，并核对两条示例光路的端口和共享面板。说明是否测试过 DWG 转换。

Keep each pull request focused. For drawing changes, include a regression test and check both demo routes and shared panels. State whether you tested DWG conversion.
