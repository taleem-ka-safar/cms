"""Synthetic educational documents generated at test time (no third-party content)."""

from __future__ import annotations

import io
import random
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter

BODY = {
    "measurements": (
        "Physics is the branch of science that deals with matter, energy and their interactions. "
        "A physical quantity is a quantity that can be measured, such as length, mass and time. "
        "Base quantities are independent of other quantities, while derived quantities are expressed "
        "in terms of base quantities. The International System of Units (SI) defines seven base units."
    ),
    "units": (
        "The SI unit of length is the metre, the unit of mass is the kilogram and the unit of time is the "
        "second. Prefixes such as kilo and milli express very large and very small values. Scientific "
        "notation writes numbers as a coefficient multiplied by a power of ten, for example 3.0 x 10^8 m/s."
    ),
    "vectors": (
        "A scalar is a quantity that has magnitude only. A vector is a physical quantity that has both "
        "magnitude and direction. Displacement, velocity and force are vectors, whereas mass, time and "
        "temperature are scalars. Vectors are represented by arrows drawn to scale."
    ),
    "addition": (
        "The resultant of two vectors is a single vector that has the same effect as the two vectors "
        "together. Vectors are added by the head to tail rule. If a vector A has rectangular components "
        "Ax and Ay, its magnitude is A = sqrt(Ax^2 + Ay^2). For example, components of 3 N and 4 N give a "
        "resultant force of 5 N."
    ),
}


def _paragraphs(page: pymupdf.Page, y: float, text: str, size: float = 11) -> float:
    rect = pymupdf.Rect(56, y, page.rect.width - 56, y + 260)
    page.insert_textbox(rect, text, fontsize=size, fontname="helv")
    return y + 140


def make_text_pdf(
    directory: Path, name: str = "physics-grade-11.pdf", *, with_outline: bool = False
) -> Path:
    doc = pymupdf.open()
    layout = [
        (
            "Chapter 1: Measurements",
            [("1.1 Physical Quantities", "measurements"), ("1.2 Units and Prefixes", "units")],
        ),
        (
            "Chapter 2: Vectors",
            [("2.1 Scalars and Vectors", "vectors"), ("2.2 Vector Addition", "addition")],
        ),
    ]
    toc: list[list[object]] = []
    for chapter, sections in layout:
        page = doc.new_page()
        page.insert_text((56, 40), "PHYSICS GRADE 11", fontsize=8, fontname="helv")
        page.insert_text((56, 100), chapter, fontsize=22, fontname="hebo")
        toc.append([1, chapter, page.number + 1])
        y = 130.0
        for index, (heading, key) in enumerate(sections):
            if index > 0:
                page = doc.new_page()
                page.insert_text((56, 40), "PHYSICS GRADE 11", fontsize=8, fontname="helv")
                y = 70.0
            page.insert_text((56, y), heading, fontsize=14, fontname="hebo")
            toc.append([2, heading, page.number + 1])
            y = _paragraphs(page, y + 12, BODY[key] + " " + BODY[key])
        for page_index in range(doc.page_count):
            p = doc.load_page(page_index)
            p.insert_text(
                (p.rect.width / 2, p.rect.height - 30),
                str(page_index + 1),
                fontsize=9,
                fontname="helv",
            )
    if with_outline:
        doc.set_toc(toc)
    doc.set_metadata({"title": "Physics Grade 11 (test)", "author": "Taleem test suite"})
    path = directory / name
    doc.save(path)
    doc.close()
    return path


def _render_text_page(text: str, dpi: int = 200, fontsize: float = 13) -> bytes:
    src = pymupdf.open()
    page = src.new_page()
    page.insert_textbox(
        pymupdf.Rect(56, 60, page.rect.width - 56, page.rect.height - 60),
        text,
        fontsize=fontsize,
        fontname="tiro",
    )
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    data = pix.tobytes("png")
    src.close()
    return data


def make_scanned_pdf(
    directory: Path, name: str = "scanned-biology.pdf", *, rotate: int = 0, noise: bool = False
) -> Path:
    text = (
        "Photosynthesis\n\nPhotosynthesis is the process by which green plants make glucose from carbon "
        "dioxide and water using light energy. Chlorophyll in the chloroplasts absorbs sunlight. Oxygen is "
        "released as a by-product of photosynthesis.\n\nRespiration releases energy from glucose in the "
        "mitochondria of every living cell."
    )
    png = _render_text_page(text)
    image = Image.open(io.BytesIO(png)).convert("L")
    if noise:
        rng = random.Random(7)
        pixels = image.load()
        assert pixels is not None
        for _ in range(image.width * image.height // 60):
            x, y = rng.randrange(image.width), rng.randrange(image.height)
            pixels[x, y] = rng.choice((0, 255))
        image = image.rotate(1.5, fillcolor=255, expand=False)
    if rotate:
        image = image.rotate(rotate, expand=True, fillcolor=255)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    doc = pymupdf.open()
    width, height = (842, 595) if rotate in {90, 270} else (595, 842)
    page = doc.new_page(width=width, height=height)
    page.insert_image(page.rect, stream=buffer.getvalue())
    path = directory / name
    doc.save(path)
    doc.close()
    return path


def make_photo_pdf(directory: Path, name: str = "photo-heavy.pdf") -> Path:
    """A page with a large, high-resolution photographic image placed small (high DPI)."""
    image = make_photo_image(2600, 2000)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (56, 60), "Figure 3.1 A field experiment photograph", fontsize=12, fontname="helv"
    )
    page.insert_image(pymupdf.Rect(56, 80, 356, 311), stream=buffer.getvalue())
    page.insert_textbox(
        pymupdf.Rect(56, 330, 540, 600), BODY["measurements"], fontsize=11, fontname="helv"
    )
    path = directory / name
    doc.save(path)
    doc.close()
    return path


def make_photo_image(width: int = 1800, height: int = 1200) -> Image.Image:
    rng = random.Random(42)
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    for y in range(height):
        shade = int(120 + 100 * y / height)
        draw.line([(0, y), (width, y)], fill=(shade // 2, shade, 255 - shade // 3))
    for _ in range(120):
        x, y = rng.randrange(width), rng.randrange(height)
        r = rng.randrange(20, 160)
        color = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        draw.ellipse([x - r, y - r, x + r, y + r], fill=color)
    image = image.filter(ImageFilter.GaussianBlur(3))
    noise = Image.effect_noise((width, height), 18).convert("RGB")
    return Image.blend(image, noise, 0.12)


def make_photo_jpeg(directory: Path, name: str = "field-photo.jpg") -> Path:
    path = directory / name
    make_photo_image().save(path, format="JPEG", quality=96)
    return path


def make_diagram_png(directory: Path, name: str = "vector-diagram.png") -> Path:
    image = Image.new("RGB", (2400, 1600), "white")
    draw = ImageDraw.Draw(image)
    draw.line([(200, 1400), (1400, 1400)], fill="black", width=8)
    draw.line([(1400, 1400), (1400, 500)], fill="black", width=8)
    draw.line([(200, 1400), (1400, 500)], fill=(200, 0, 0), width=10)
    from PIL import ImageFont

    font = ImageFont.load_default(size=72)
    draw.text((600, 1430), "Ax = 3 N", fill="black", font=font)
    draw.text((1430, 900), "Ay = 4 N", fill="black", font=font)
    draw.text((500, 800), "R = 5 N", fill=(200, 0, 0), font=font)
    path = directory / name
    image.save(path, format="PNG")
    return path


def make_text_image(directory: Path, name: str = "notes.png") -> Path:
    png = _render_text_page(
        "Newton's First Law\n\nAn object remains at rest or moves with uniform velocity unless an external "
        "force acts on it. This property is called inertia.",
        dpi=170,
    )
    path = directory / name
    path.write_bytes(png)
    return path


def make_webp(directory: Path, name: str = "chart.webp") -> Path:
    path = directory / name
    make_photo_image(1200, 800).save(path, format="WEBP", quality=90)
    return path


def make_docx(directory: Path, name: str = "chemistry-notes.docx") -> Path:
    import docx

    document = docx.Document()
    document.core_properties.title = "Chemistry Notes (test)"
    document.core_properties.author = "Taleem test suite"
    document.add_heading("Atomic Structure", level=1)
    document.add_paragraph(
        "An atom consists of a nucleus containing protons and neutrons, surrounded by electrons in shells."
    )
    document.add_heading("Electron Configuration", level=2)
    document.add_paragraph(
        "Electrons fill orbitals in order of increasing energy: 1s, 2s, 2p, 3s and 3p."
    )
    table = document.add_table(rows=3, cols=3)
    for r, row in enumerate(
        [("Particle", "Charge", "Mass"), ("Proton", "+1", "1 u"), ("Electron", "-1", "1/1836 u")]
    ):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    document.add_page_break()
    document.add_heading("Chemical Bonding", level=1)
    document.add_paragraph(
        "A covalent bond is formed by sharing a pair of electrons between two atoms."
    )
    path = directory / name
    document.save(str(path))
    return path


def make_pptx(directory: Path, name: str = "biology-slides.pptx") -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[0])
    slide.shapes.title.text = "Cell Biology"
    slide.placeholders[1].text = "Grade 9 Biology"
    for title, bullets in (
        (
            "The Cell",
            ["The cell is the basic unit of life.", "Cells contain cytoplasm and a cell membrane."],
        ),
        ("Mitochondria", ["Mitochondria release energy by respiration."]),
    ):
        s = presentation.slides.add_slide(presentation.slide_layouts[1])
        s.shapes.title.text = title
        frame = s.placeholders[1].text_frame
        frame.text = bullets[0]
        for bullet in bullets[1:]:
            frame.add_paragraph().text = bullet
        s.notes_slide.notes_text_frame.text = f"Explain {title.lower()} with a diagram."
    rows = presentation.slides.add_slide(presentation.slide_layouts[5])
    rows.shapes.title.text = "Organelles"
    table = rows.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1.5)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Organelle", "Function"
    table.cell(1, 0).text, table.cell(1, 1).text = "Ribosome", "Protein synthesis"
    path = directory / name
    presentation.save(str(path))
    return path


def make_encrypted_pdf(directory: Path, name: str = "locked.pdf") -> Path:
    source = make_text_pdf(directory, "unlocked-source.pdf")
    doc = pymupdf.open(source)
    path = directory / name
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="student", owner_pw="teacher")
    doc.close()
    return path


def make_corrupted_pdf(directory: Path, name: str = "broken.pdf") -> Path:
    path = directory / name
    path.write_bytes(
        b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nthis is not a valid pdf body\n%%EOF"
    )
    return path


def make_empty(directory: Path, name: str = "empty.pdf") -> Path:
    path = directory / name
    path.write_bytes(b"")
    return path
