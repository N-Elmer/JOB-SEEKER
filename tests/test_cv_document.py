"""T1: the CV in Word format (read, edit with formatting kept, tracked changes, text boxes, save as
a copy), the structure guard, the fit check, the honesty check, and rendering with LibreOffice, on
an invented CV. JOBSEEKER_CV=<a .docx made by hand in Word> (and JOBSEEKER_LETTER=<a cover letter>)
runs the same on it, locally, printing counts only."""

import io
import os
import shutil
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from docx.shared import Pt
from lxml import etree

from src.agent.tools.office import LibreOffice, pdf_pages
from src.model.cv_document import CvDocument, _text_runs, dated_like, shape_problem
from src.model.honesty_check import HonestyCheck, _key

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"')
TRACKED = (f'<w:p {NS}><w:r><w:t xml:space="preserve">Based in </w:t></w:r>'
           '<w:ins w:id="1" w:author="Example" w:date="2026-01-01T00:00:00Z"><w:r><w:t>Example City</w:t></w:r></w:ins>'
           '<w:del w:id="2" w:author="Example" w:date="2026-01-01T00:00:00Z"><w:r><w:tab/><w:delText>Far City</w:delText></w:r></w:del>'
           '</w:p>')
BOX = (f'<w:p {NS}><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:txbxContent><w:p><w:r>'
       '<w:t>Open to remote work</w:t></w:r></w:p></w:txbxContent></mc:Choice><mc:Fallback><w:txbxContent><w:p><w:r>'
       '<w:t>Open to remote work</w:t></w:r></w:p></w:txbxContent></mc:Fallback></mc:AlternateContent></w:r></w:p>')
BULLETS = ["Built REST APIs in Python for invented customers.", "Ran PostgreSQL databases of 2 TB.",
           "Mentored two junior developers."]


def invented_cv(box: bool = True) -> bytes:
    d = Document()
    d.add_heading("<YOUR_NAME>", 0)
    p = d.add_paragraph()
    p.add_run("Skills: ").bold = True
    p.add_run("Python, Flask and PostgreSQL")
    p = d.add_paragraph()
    p.add_run("Backend developer, Example Corp").bold = True
    p.add_run("\t")
    dates = p.add_run("2021 to 2024")
    dates.italic, dates.font.size = True, Pt(9)
    for b in BULLETS:
        d.add_paragraph(b, style="List Bullet")
    d.element.body.insert(len(d.element.body) - 1, parse_xml(TRACKED))
    if box:
        d.element.body.insert(len(d.element.body) - 1, parse_xml(BOX))
    d.add_table(rows=1, cols=1).cell(0, 0).text = "Languages: English, German"
    d.sections[0].header.paragraphs[0].text = "Curriculum vitae"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def formats(cv: CvDocument, pid: str, fragment: str) -> set:
    """The run properties of each character of `fragment` in the paragraph."""
    text, props = "", []
    for r in _text_runs(cv._paras[pid]):
        t = "".join(c.text or "" if c.tag.endswith("}t") else "\t" for c in r if c.tag.endswith(("}t", "}tab")))
        rpr = r.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rPr")
        props += [etree.tostring(rpr) if rpr is not None else b""] * len(t)
        text += t
    i = text.index(fragment)
    return set(props[i:i + len(fragment)])


class CvDocumentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.master = Path(self.tmp.name) / "master.docx"
        self.original = invented_cv()
        self.master.write_bytes(self.original)

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self, cv):
        return {p["text"]: p["id"] for p in cv.paragraphs()}

    def test_reads_with_changes_accepted_and_text_boxes_once(self):
        texts = [p["text"] for p in CvDocument(self.master).paragraphs()]
        self.assertEqual(texts, ["<YOUR_NAME>", "Skills: Python, Flask and PostgreSQL",
                                 "Backend developer, Example Corp\t2021 to 2024", *BULLETS, "Based in Example City",
                                 "Open to remote work", "Languages: English, German", "Curriculum vitae"])

    def test_edits_keep_formatting_and_the_rest_untouched(self):
        cv = CvDocument(self.master)
        ids = self.ids(cv)
        skills, title = ids["Skills: Python, Flask and PostgreSQL"], ids["Backend developer, Example Corp\t2021 to 2024"]
        label, value, dates = (formats(cv, skills, "Skills:"), formats(cv, skills, "Flask"),
                               formats(cv, title, "2021 to 2024"))
        before = {pid: etree.tostring(p) for pid, p in cv._paras.items()}
        cv.edit(skills, "Skills: Python, PostgreSQL and Flask")
        cv.edit(title, "Backend developer (APIs), Example Corp\t2021 to 2024")
        cv.edit(ids["Open to remote work"], "Open to remote or hybrid work")
        out = cv.save(Path(self.tmp.name) / "tailored.docx")

        again = CvDocument(out)
        texts = [p["text"] for p in again.paragraphs()]
        self.assertIn("Skills: Python, PostgreSQL and Flask", texts)
        self.assertEqual(texts[3:6], BULLETS)  # nothing moves
        self.assertEqual((formats(again, skills, "Skills:"), formats(again, skills, "Flask")), (label, value))
        self.assertEqual(formats(again, title, "2021 to 2024"), dates)  # italic, small, after the tab
        self.assertEqual(formats(again, title, "(APIs)"), formats(again, title, "Backend"))  # bold like its neighbour
        untouched = set(before) - cv.touched
        self.assertTrue(all(etree.tostring(again._paras[pid]) == before[pid] for pid in untouched))
        xml = etree.tostring(again.doc.element.body).decode()
        self.assertNotIn("Fallback", xml)  # the text box's stale copy went with the edit
        self.assertNotIn("w:del", xml)
        self.assertNotIn("w:ins ", xml)
        self.assertEqual(self.master.read_bytes(), self.original)  # the master is never written

    def test_refuses(self):
        cv = CvDocument(self.master)
        ids = self.ids(cv)
        for bad in (lambda: cv.edit("b99", "x"), lambda: cv.edit(ids[BULLETS[0]], " - "), lambda: cv.save(self.master)):
            with self.assertRaises(ValueError):
                bad()

    def test_fit(self):
        cv = CvDocument(self.master)
        before = ["<YOUR_NAME> Skills: Python, Flask and PostgreSQL " + " ".join(BULLETS), "Languages: English, German"]
        self.assertEqual(cv.fit(before, before), [])
        cv.edit(self.ids(cv)[BULLETS[0]], BULLETS[0] + " A much longer line.")
        after = ["<YOUR_NAME> Skills: Python, Flask and PostgreSQL " + BULLETS[0],
                 " ".join(BULLETS[1:]), "Languages: English, German"]
        self.assertEqual(cv.fit(before, after), ["the CV grew from 2 to 3 pages",
                                                 '"Ran PostgreSQL databases of 2 TB." moved from page 1 to page 2',
                                                 '"Mentored two junior developers." moved from page 1 to page 2',
                                                 '"Languages: English, German" moved from page 2 to page 3'])


    def test_links_and_fonts(self):
        d = Document()
        p = d.add_paragraph("Code: ")
        p._p.append(parse_xml(f'<w:hyperlink {NS}><w:r><w:t>example.com/you</w:t></w:r></w:hyperlink>'))
        d.add_paragraph("Plain").runs[0].font.name = "Example Sans"
        d.save(Path(self.tmp.name) / "links.docx")
        cv = CvDocument(Path(self.tmp.name) / "links.docx")
        self.assertEqual([cv.links(x["id"]) for x in cv.paragraphs()], [["example.com/you"], []])
        self.assertIn("Example Sans", cv.fonts())


class StructureTest(unittest.TestCase):
    """Only details change (decided with the user 2026-12-05): no date or number added or removed,
    tabs, line breaks, labels and links kept, no much longer paragraph."""

    def test_shape_problem(self):
        link = lambda old: ["example.com/you"] if "example.com" in old else []  # noqa: E731
        for old, new in [("Built REST APIs in Python.", "Designed and built REST APIs in Python."),
                         ("Backend developer, Example Corp\t2021 to 2024", "Backend engineer, Example Corp\t2021 to 2024"),
                         ("Skills: Python, Flask", "Skills: Flask, Python"),
                         ("My code is at example.com/you.", "You can read my code at example.com/you.")]:
            self.assertIsNone(shape_problem(old, new, link(old)), new)
        for (old, new), why in {("Built REST APIs.", "Built REST APIs since 2019."): "date or number",
                                ("Ran 2 TB of data.", "Ran large databases."): "date or number",
                                ("Backend developer\t2021 to 2024", "Backend developer 2021 to 2024"): "tabs",
                                ("Example Corp\nExample City", "Example Corp, Example City"): "line breaks",
                                ("Skills: Python, Flask", "Tools: Python, Flask"): "label",
                                ("My code is at example.com/you.", "My code is on request."): "link",
                                ("Built APIs.", "Built APIs. " * 4): "longer"}.items():
            self.assertIn(why, shape_problem(old, new, link(old)) or "", new)

    def test_dated_like(self):
        day = date(2026, 12, 5)
        self.assertEqual(dated_like("25/08/2024", day), "05/12/2026")
        self.assertEqual(dated_like("2024-08-25", day), "2026-12-05")
        self.assertEqual(dated_like("25 August 2024.", day), "5 December 2026.")
        self.assertEqual(dated_like("August 25, 2024", day), "December 5, 2026")
        self.assertIsNone(dated_like("Example City, 25 August 2024", day))  # only a line that is a date
        self.assertIsNone(dated_like("Dear Hiring Team,", day))


class HonestyTest(unittest.TestCase):
    def test_flags_what_the_master_does_not_say(self):
        master = ["Skills: Python, Flask and PostgreSQL", "Backend developer, Example Corp, 2021 to 2024", *BULLETS]
        check = HonestyCheck(master, job="We need Terraform, Kubernetes and Go. You will maintain terraform modules.")
        flags = lambda text: [(f["term"], f["kind"]) for f in check.flags("b4", text)]  # noqa: E731
        self.assertEqual([_key(w) for w in ("mentored", "mentoring", "services", "service", "processes", "process",
                                            "matches", "shared", "share", "Go")],
                         ["mentor", "mentor", "servic", "servic", "process", "process", "match", "shar", "shar", "go"])
        self.assertEqual(flags("Designed and built REST APIs in Python for invented customers."), [])  # rephrasing
        self.assertEqual(flags("Mentored three junior developers."), [("three", "number")])
        self.assertEqual(flags("Built APIs in Python and Kubernetes for 40 customers."),
                         [("Kubernetes", "name or term"), ("40", "number")])
        self.assertEqual(flags("Senior backend developer, Example Labs, 2019 to 2024"),  # a title, even first in line
                         [("Senior", "title or degree"), ("Labs", "name or term"), ("2019", "number")])
        self.assertEqual(flags("Holds a bachelor degree."), [("bachelor", "title or degree"), ("degree", "title or degree")])
        self.assertEqual(flags("Ran terraform scripts."), [("terraform", "from the job")])  # "scripts": plain
        self.assertEqual(flags("Ran PostgreSQL on AWS with C++ tools."), [("AWS", "name or term"), ("C++", "name or term")])
        self.assertEqual(flags("Ran PostgreSQL databases of 2 TB."), [])  # the master's own figures
        self.assertEqual(flags("Mentoring two junior developers; ran services."), [])  # the CV's words, other endings
        lead = HonestyCheck(["Leading the migration of invented services."])
        self.assertEqual([f["term"] for f in lead.flags("b1", "Lead engineer of the migration.")], ["Lead"])
        self.assertEqual(check.check({"b1": "Skills: Python, Go", "b2": "Example Corp"}), [{"id": "b1", "term": "Go", "kind": "name or term"}])


@unittest.skipUnless(LibreOffice().binary and shutil.which("pdftotext"), "needs LibreOffice and pdftotext")
class RenderTest(unittest.TestCase):
    """LibreOffice makes the PDFs; a short edit fits, a long one is caught. A CV that came as a PDF
    (its text in text boxes, as F6 converts it) is edited the same way."""

    def test_render_fit_and_a_cv_from_pdf(self):
        office = LibreOffice()
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "master.docx").write_bytes(invented_cv(box=False))
            t0 = time.monotonic()
            before = pdf_pages(office.convert(d / "master.docx", "pdf", d / "master.pdf"))
            cv = CvDocument(d / "master.docx")
            ids = {p["text"]: p["id"] for p in cv.paragraphs()}
            cv.edit(ids[BULLETS[0]], "Built and documented REST APIs in Python for invented customers.")
            after = pdf_pages(office.convert(cv.save(d / "short.docx"), "pdf", d / "short.pdf"))
            self.assertIn("documented REST APIs", " ".join(after[0].split()))
            self.assertEqual(cv.fit(before, after), [])
            cv.edit(ids[BULLETS[0]], "Built REST APIs in Python for invented customers. " * 120)
            long = pdf_pages(office.convert(cv.save(d / "long.docx"), "pdf", d / "long.pdf"))
            problems = cv.fit(before, long)
            self.assertTrue(problems and problems[0].startswith("the CV grew from 1 to"), problems)
            self.assertTrue(any("Mentored two junior developers" in p for p in problems), problems)

            office.convert(d / "master.pdf", "docx:MS Word 2007 XML", d / "from-pdf.docx", infilter="writer_pdf_import")
            cv = CvDocument(d / "from-pdf.docx")
            ids = {p["text"]: p["id"] for p in cv.paragraphs()}
            self.assertIn(BULLETS[1], " ".join(ids), ids)
            pid = next(i for t, i in ids.items() if "PostgreSQL databases" in t)
            text = next(t for t in ids if "PostgreSQL databases" in t)
            cv.edit(pid, text.replace("Ran", "Looked after"))
            pages = pdf_pages(office.convert(cv.save(d / "pdf-edit.docx"), "pdf", d / "pdf-edit.pdf"))
            flat = " ".join(" ".join(pages).split())
            self.assertIn("Looked after PostgreSQL", flat)
            self.assertNotIn("Ran PostgreSQL", flat)
            print(f"\n4 renders and 1 PDF import in {time.monotonic() - t0:.1f} s")


@unittest.skipUnless(os.environ.get("JOBSEEKER_CV"), "JOBSEEKER_CV=<your .docx> checks a CV made by hand in Word")
class OwnCv(unittest.TestCase):
    """Local only, on the user's own CV (and letter): read, one edit, save a copy, render both, fit.
    Prints counts and timings, never the text; the copies are left in data/cv-check/ to compare by eye."""

    def test_own_cv(self):
        src = Path(os.environ["JOBSEEKER_CV"]).expanduser()
        out = Path("data/cv-check")
        out.mkdir(parents=True, exist_ok=True)
        cv = CvDocument(src)
        paras = cv.paragraphs()
        print(f"\n{len(paras)} paragraphs: {sum(p['id'][0] == 'b' for p in paras)} body, "
              f"{sum(p['id'][0] == 'h' for p in paras)} header, {sum(p['id'][0] == 'f' for p in paras)} footer")
        body = [p for p in paras if p["id"][0] == "b"]
        longest = max(body, key=lambda p: len(p["text"]))
        before = {pid: etree.tostring(p) for pid, p in cv._paras.items()}
        cv.edit(longest["id"], longest["text"].replace(" ", " (edited) ", 1))
        cv.save(out / "edited.docx")
        again = CvDocument(out / "edited.docx")
        changed = [pid for pid in before if pid != longest["id"] and etree.tostring(again._paras[pid]) != before[pid]]
        print(f"edited {longest['id']}; untouched paragraphs changed: {len(changed)}")
        self.assertEqual(changed, [])
        office, t0 = LibreOffice(), time.monotonic()
        shutil.copyfile(src, out / "original.docx")
        a = pdf_pages(office.convert(out / "original.docx", "pdf", out / "original.pdf"))
        b = pdf_pages(office.convert(out / "edited.docx", "pdf", out / "edited.pdf"))
        problems = cv.fit(a, b)
        print(f"pages {len(a)} and {len(b)}; fit problems: {len(problems)}; rendered in {time.monotonic() - t0:.1f} s; "
              f"compare {out}/original.pdf and edited.pdf")
        self.assertLessEqual(len(b), len(a))
        letter = os.environ.get("JOBSEEKER_LETTER")
        if not letter:
            return
        lt = CvDocument(Path(letter).expanduser())
        lines = lt.paragraphs()
        dates = [p["id"] for p in lines if dated_like(p["text"], date.today())]
        links = sum(len(lt.links(p["id"])) for p in lines)
        shutil.copyfile(Path(letter).expanduser(), out / "letter.docx")
        pages = pdf_pages(office.convert(out / "letter.docx", "pdf", out / "letter.pdf"))
        print(f"letter: {len(lines)} paragraphs, date line {dates}, {links} links, {len(pages)} page(s)")
        self.assertEqual(len(dates), 1, "the letter has one line that is only a date")

if __name__ == "__main__":
    unittest.main()
