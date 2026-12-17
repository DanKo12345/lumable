from __future__ import annotations

import re
from html.parser import HTMLParser

from PySide6.QtGui import QFont, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QFrame, QTextEdit

from app.theme import qcolor_from_token, theme_manager


class _ReleaseNotesTextExtractor(HTMLParser):
    _BLOCK_TAGS = frozenset({"div", "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "ol", "ul"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n• ")
        elif tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def release_notes_plain_text(notes: str) -> str:
    """Turn untrusted GitHub HTML/Markdown into readable, inert text."""
    parser = _ReleaseNotesTextExtractor()
    parser.feed(str(notes or ""))
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"!\[[^]]*]\([^)]*\)", "", text)
    text = re.sub(r"\[([^]]+)]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?<!\\)(?:\*\*|__)(.+?)(?:\*\*|__)", r"\1", text)
    text = re.sub(r"(?<!\\)(?:\*|_)(.+?)(?:\*|_)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)

    lines: list[str] = []
    previous_blank = True
    for raw_line in text.splitlines():
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", raw_line)
        line = re.sub(r"^\s*[-+*]\s+", "• ", line)
        line = re.sub(r"\s+", " ", line).strip()
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            if not previous_blank and lines:
                lines.append("")
            previous_blank = True
            continue
        lines.append(line)
        previous_blank = False
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


class ReleaseNotes(QTextEdit):
    """Only locally generated formatting; no external HTML, links or images."""

    def __init__(self, notes: str, labels: dict[str, str], parent):
        super().__init__(parent)
        self.setObjectName("updateBody")
        self.setAccessibleName(labels.get("whats_new", "What's new"))
        self.setReadOnly(True)
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setMinimumHeight(0)
        self.document().setDocumentMargin(0)
        self.viewport().setAutoFillBackground(False)
        self.setUndoRedoEnabled(False)

        normal = QTextCharFormat()
        heading = QTextCharFormat()
        heading.setFontWeight(QFont.Weight.Bold)
        heading.setForeground(qcolor_from_token(theme_manager.palette["text"]))
        cursor = self.textCursor()
        cursor.beginEditBlock()
        for line in notes.splitlines():
            if not line:
                continue
            key = line.casefold()
            section = key in {"added", "changed", "fixed"}
            block = QTextBlockFormat()
            block.setRightMargin(10)
            block.setLineHeight(118, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            if line.startswith("• "):
                block.setLeftMargin(15)
                block.setTextIndent(-15)
                line = "•   " + line[2:]
            if cursor.atStart():
                cursor.setBlockFormat(block)
            else:
                block.setTopMargin(14 if section else 6)
                cursor.insertBlock(block)
            if section:
                line = labels.get(key, line)
            cursor.insertText(line, heading if section else normal)
        cursor.endEditBlock()
        self.moveCursor(QTextCursor.MoveOperation.Start)
