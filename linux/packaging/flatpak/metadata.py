from html.parser import HTMLParser
import subprocess
import xml.etree.ElementTree as ET


class ReleaseText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"p", "li", "pre", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")


def note_paragraphs(notes: str) -> list[str]:
    if not notes.strip():
        return []
    rendered = subprocess.run(
        ["cmark", "--nobreaks"], input=notes, capture_output=True, encoding="utf-8", check=True,
    ).stdout
    document = ReleaseText()
    document.feed(rendered)
    document.close()
    return [line.strip() for line in "".join(document.parts).splitlines() if line.strip()]


def add_release(releases, version: str, date: str, notes: str, homepage: str) -> list[str]:
    release = ET.SubElement(releases, "release", version=version, date=date)
    paragraphs = note_paragraphs(notes)
    if notes:
        ET.SubElement(release, "url", type="details").text = f"{homepage}/releases/tag/{version}"
        description = ET.SubElement(release, "description")
        for paragraph in paragraphs:
            ET.SubElement(description, "p").text = paragraph
    return paragraphs
