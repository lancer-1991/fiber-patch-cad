import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf

from demo import create_template
from full_cad_app import build_site_documents, generate_v12_cad, inspect_v12_template


class DemoTest(unittest.TestCase):
    def test_two_routes_share_panels_and_keep_downlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "example.xlsx"
            create_template(source)
            data = inspect_v12_template(source)
            self.assertTrue(data.valid, data.errors)
            self.assertEqual(data.input_group_count, 2)
            panels = build_site_documents(data.rows, [])
            self.assertEqual(len(panels), 2)
            with patch("full_cad_app.find_core_console", return_value=None):
                result = generate_v12_cad(source, Path(folder), make_preview=False)
            self.assertIsNone(result.dwg)
            doc = ezdxf.readfile(result.dxf)
            labels = {e.dxf.text for e in doc.modelspace().query("TEXT")}
            for n in (1, 2):
                self.assertIn(f"J{n}A 光缆至CAB-01", labels)
