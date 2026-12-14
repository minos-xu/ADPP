"""Generate the six synthetic release demo files without outside material."""

import argparse
from io import BytesIO
from pathlib import Path
from textwrap import wrap

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def make_pdf(text: str) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    name = NameObject
    page[name("/Resources")] = DictionaryObject({
        name("/Font"): DictionaryObject({
            name("/F1"): DictionaryObject({
                name("/Type"): name("/Font"),
                name("/Subtype"): name("/Type1"),
                name("/BaseFont"): name("/Helvetica"),
            }),
        }),
    })
    lines = ["Thermal Sentinel", *wrap(text, width=75)]
    content = ["BT /F1 16 Tf 54 720 Td 26 TL"]
    for line in lines:
        content.append("(" + line + ") Tj T*")
    content.append("ET")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(content).encode("ascii"))
    page[name("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_docx(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    output = BytesIO()
    document.save(output)
    return output.getvalue()



def build(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    files = {
        "Thermal Sentinel.pdf": make_pdf(
            "Thermal Sentinel uses a fixed temperature threshold. It alerts above 70 Celsius. "
            "Ablation removes moving-average smoothing. All measurements are synthetic."
        ),
        "Spectral Sentinel.docx": make_docx(
            "Spectral Sentinel identifies periodic bearing vibration using a Fourier transform. "
            "Ablation removes high-frequency bands. All vibration records are synthetic."
        ),
        "Topology Sentinel.md": (
            b"# Topology Sentinel\n\nTopology Sentinel traces fault propagation through a directed "
            b"dependency graph. The upstream node identifies a candidate fault source. "
            b"All service traces are synthetic.\n"
        ),
        "Evaluation Notes.md": (
            b"# Evaluation notes\n\nCompare threshold, spectral and topology signals at the same "
            b"sampling time. A claim requires an original source and one reproducible observation.\n"
        ),
        "Evidence Protocol.docx": make_docx(
            "The controlled protocol records the trigger, source signal and scope of each synthetic incident."
        ),
        "Glossary.md": (
            b"# Glossary\n\nAblation compares the effect of removing one component. "
            b"A threshold is a fixed decision boundary. Spectral analysis separates frequencies.\n"
        ),
    }
    for filename, content in files.items():
        (directory / filename).write_bytes(content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    build(parser.parse_args().directory)
