import tempfile
import unittest
import zipfile
from pathlib import Path

from h85convert.io import build_height_difference_rows, write_cass_dat, write_docx_report, write_xlsx


class OutputTests(unittest.TestCase):
    def test_build_height_difference_rows(self):
        rows = [
            {
                "id": "P1",
                "x": 500.0,
                "y": 600.0,
                "h": 100.0,
                "H85_final": 90.1234,
                "N_egm": 10.0,
                "correction_final": 0.1234,
                "inside_hull": True,
                "outside_distance": 0.0,
                "reliability": "较高",
            }
        ]

        out = build_height_difference_rows(rows)

        self.assertEqual(out[0]["id"], "P1")
        self.assertAlmostEqual(out[0]["height_difference"], -9.8766)

    def test_write_cass_dat_uses_converted_85_height(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cass.dat"
            write_cass_dat(path, [{"id": "P1", "x": 500.1234, "y": 600.5678, "H85_final": 90.9876}])

            self.assertEqual(path.read_text(encoding="gbk").strip(), "P1,,500.123,600.568,90.988")

    def test_write_xlsx_creates_workbook_parts(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "result.xlsx"
            write_xlsx(path, [("输入点高差对比", [["点号", "高差"], ["P1", -9.8766]])])

            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                self.assertIn("xl/workbook.xml", names)
                self.assertIn("xl/worksheets/sheet1.xml", names)
                sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
                self.assertIn("输入点", zf.read("xl/workbook.xml").decode("utf-8"))
                self.assertIn("P1", sheet)

    def test_write_docx_report_creates_word_document(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "report.docx"
            write_docx_report(path, [{"title": "可靠性分析", "paragraphs": ["本次转换结论：可采用"], "tables": [[["指标", "数值"], ["RMSE", "0.01"]]]}])

            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                self.assertIn("word/document.xml", names)
                document = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("可靠性分析", document)
                self.assertIn("RMSE", document)


if __name__ == "__main__":
    unittest.main()
