import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf
from openpyxl import load_workbook

from demo import create_template
from full_cad_app import generate_v12_cad


class WorkbookEditTest(unittest.TestCase):
    @patch("full_cad_app.find_core_console", return_value=None)
    def test_edit_one_pon_port_preserves_second_route(self, _console):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "example.xlsx"
            create_template(source)
            book = load_workbook(source)
            book["简易输入"]["G6"] = 7
            book.save(source)
            book.close()
            result = generate_v12_cad(source, source.parent, make_preview=False,
                                      panels_per_frame=2)
            self.assertEqual(result.endpoint_count, 8)
            model = ezdxf.readfile(result.dxf).modelspace()
            labels = {entity.dxf.text for entity in model.query("TEXT")}
            self.assertIn("5800-1-3-7", labels)
            self.assertNotIn("5800-1-3-5", labels)
            self.assertIn("5800-1-3-6", labels)
            self.assertIn("ODF1-ODU1-01c", labels)
            self.assertIn("ODF1-ODU1-02c", labels)
