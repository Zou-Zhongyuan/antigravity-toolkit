import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from docx import Document

BUILDER = Path(__file__).resolve().parents[1] / "skills/docx-builder/scripts/docx_builder.py"


class TestDocumentOutput(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name) / "report.docx"

    def build(self, *args, text):
        return subprocess.run(
            [sys.executable, str(BUILDER), *args, "--output", str(self.output)],
            input=text, capture_output=True, text=True,
        )

    def test_failed_create_preserves_output_and_cleans_staging(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    self.output.write_bytes(b"original")
                result = self.build("create", "--from-markdown", "-", text="# Draft\n\nTODO")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Unresolved placeholder", result.stderr)
                self.assertEqual(self.output.exists(), existing)
                if existing:
                    self.assertEqual(self.output.read_bytes(), b"original")
                self.assertEqual(list(self.output.parent.glob(".docx-builder-*")), [])

    def test_invalid_fill_cannot_replace_template_even_with_permission(self):
        template = Document()
        template.add_paragraph("Name")
        template.save(self.output)
        original = self.output.read_bytes()
        result = self.build(
            "fill-template", "--template", str(self.output), "--overwrite-template", "--spec", "-",
            text=json.dumps({"replacements": {"Name": "TODO"}}),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unresolved placeholder", result.stderr)
        self.assertEqual(self.output.read_bytes(), original)

    def test_success_reports_final_path_and_preserves_permissions(self):
        self.output.write_bytes(b"previous")
        self.output.chmod(0o600)
        result = self.build("create", "--from-markdown", "-", text="# Report\n\nPublished")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.output), result.stdout)
        self.assertIn("Published", [p.text for p in Document(self.output).paragraphs])
        if sys.platform != "win32":
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
