#!/usr/bin/env python3
"""Targeted unit tests for Azam/Docs generators (AUD-A-011, AUD-A-013)."""

import os
import sys
import tempfile
import unittest

import docx

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
if DOCS_DIR not in sys.path:
    sys.path.insert(0, DOCS_DIR)

import generate_doc
import generate_upstream_report


class TestDocsGenerators(unittest.TestCase):
    def test_aud_a_011_fenced_code_hash_heading_not_split(self):
        md_sample = (
            "# Master Report\n\n"
            "Intro summary.\n\n"
            "## Section One\n\n"
            "```bash\n"
            "## This comment inside a fenced block must stay in Section One\n"
            "echo ok\n"
            "```\n\n"
            "## Section Two\n\n"
            "Closing paragraph.\n"
        )
        intro_lines, sections = generate_upstream_report._split_md_sections(md_sample)
        titles = [t for t, _ in sections]
        self.assertEqual(titles, ["Section One", "Section Two"])
        self.assertTrue(
            any("## This comment inside a fenced block must stay in Section One" in ln for ln in sections[0][1])
        )

        with tempfile.TemporaryDirectory() as td:
            md_path = os.path.join(td, "sample.md")
            docx_path = os.path.join(td, "sample.docx")
            with open(md_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(md_sample)

            generate_upstream_report.parse_markdown_to_docx(md_path, docx_path)
            doc = docx.Document(docx_path)

            para_texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            self.assertIn("Section One", para_texts)
            self.assertIn("Section Two", para_texts)
            self.assertNotIn("This comment inside a fenced block must stay in Section One", para_texts)

            code_cells = [
                cell.text
                for tbl in doc.tables
                for row in tbl.rows
                for cell in row.cells
            ]
            matching = [
                c for c in code_cells
                if "## This comment inside a fenced block must stay in Section One" in c and "echo ok" in c
            ]
            self.assertEqual(len(matching), 1, f"Expected single code block containing ## line and echo ok, got: {code_cells}")

    def test_aud_a_013_step2_find_includes_iol_and_relay_wrappers(self):
        with tempfile.TemporaryDirectory() as td:
            docx_path = os.path.join(td, "Offline Install.docx")
            generate_doc.build_offline_install_doc(docx_path)
            doc = docx.Document(docx_path)

            step2_blocks = [
                tbl.cell(0, 0).text
                for tbl in doc.tables
                if len(tbl.rows) == 1
                and len(tbl.columns) == 1
                and "find . -maxdepth 5" in tbl.cell(0, 0).text
                and "pnet-qemu-wrapper" in tbl.cell(0, 0).text
            ]
            self.assertEqual(len(step2_blocks), 2, f"Expected 2 Step 2 find blocks (Master + Satellite), got {len(step2_blocks)}")
            for block in step2_blocks:
                lines = [ln for ln in block.splitlines() if ln.strip().startswith("find ")]
                self.assertEqual(len(lines), 2, f"Expected sed + chmod find lines in block:\n{block}")
                for find_line in lines:
                    self.assertIn("-name 'pnet-iol-wrapper'", find_line)
                    self.assertIn("-name 'eve-pnet-relay-fw'", find_line)

    def test_aud_g2_1_001_escaped_pipes_and_mismatched_table_rows(self):
        md_sample = (
            "# Report\n\n"
            "## Table Section\n\n"
            "| Field | Expression | Note |\n"
            "| :--- | :--- | :--- |\n"
            "| width | `lk.channel_width_mhz \\|\\| lk.width_mhz \\|\\| model.channel_width_mhz` | ok |\n"
            "| short_row | only_two_cols |\n"
            "| long_row | c2 | c3 | extra_c4 |\n"
        )
        with tempfile.TemporaryDirectory() as td:
            md_path = os.path.join(td, "pipes.md")
            docx_path = os.path.join(td, "pipes.docx")
            with open(md_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(md_sample)

            generate_upstream_report.parse_markdown_to_docx(md_path, docx_path)
            doc = docx.Document(docx_path)
            data_tables = [t for t in doc.tables if len(t.rows) == 4 and len(t.columns) == 3]
            self.assertEqual(len(data_tables), 1)
            tbl = data_tables[0]
            self.assertEqual(tbl.cell(1, 0).text.strip(), "width")
            self.assertEqual(
                tbl.cell(1, 1).text.strip(),
                "lk.channel_width_mhz || lk.width_mhz || model.channel_width_mhz",
            )
            self.assertEqual(tbl.cell(1, 2).text.strip(), "ok")
            self.assertEqual(tbl.cell(2, 2).text.strip(), "")
            self.assertIn("extra_c4", tbl.cell(3, 2).text.strip())

    def test_aud_g2_1_001_real_master_bugs_and_fixes_renders_cleanly(self):
        master_md = os.path.join(DOCS_DIR, "PNETLab-Resolute-Master-Bugs-and-Fixes.md")
        self.assertTrue(os.path.isfile(master_md), f"Missing {master_md}")
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "PNETLab-Resolute-Upstream-Vendor-Report-and-PR.docx")
            generate_upstream_report.parse_markdown_to_docx(master_md, out_docx)
            self.assertTrue(os.path.isfile(out_docx))
            self.assertGreater(os.path.getsize(out_docx), 10000)
            doc = docx.Document(out_docx)
            self.assertGreater(len(doc.tables), 5)


if __name__ == "__main__":
    unittest.main()
