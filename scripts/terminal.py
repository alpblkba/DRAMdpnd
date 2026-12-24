"""Terminal output of the noun-verb commands (docs/contracts/cli.md): one place for tables, JSON, progress, hints and visible control characters. The compatibility forms do not use it."""
import csv
import io
import json
import os
import re
import shutil
import sys
import threading
import time

# C0 and C1 controls, the delete character, line and paragraph separators and every character that changes the direction of text.
CONTROLS = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]")


def clean(value):
    """Text from data as one printable line: a control character appears as its escape, so it can neither move the cursor nor forge a line."""
    return CONTROLS.sub(lambda match: {"\n": "\\n", "\r": "\\r", "\t": "\\t"}.get(match[0]) or (f"\\x{ord(match[0]):02x}" if ord(match[0]) < 256 else f"\\u{ord(match[0]):04x}"), "none" if value is None else str(value))


def printable(text):
    """A whole text whose own line ends stay."""
    return "\n".join(map(clean, text.split("\n")))


def table(columns, rows, indent=""):
    """Aligned columns that never cut a value. On a terminal that is too narrow for them, each row becomes a block of labelled lines."""
    cells = [[clean(", ".join(map(str, value)) if isinstance(value, list) else value) for value in row] for row in rows]
    widths = [max(len(text) for text in column) for column in zip(columns, *cells)]
    if sys.stdout.isatty() and len(indent) + sum(widths) + 2 * (len(widths) - 1) > shutil.get_terminal_size().columns:
        return "".join("".join(f"{indent}{name}: {value}\n" for name, value in zip(columns, row)) + "\n" for row in cells)
    return "".join(indent + "  ".join(text.ljust(width) for text, width in zip(row, widths)).rstrip() + "\n" for row in [columns, *cells])


def envelope(schema, data):
    return json.dumps({"schema": schema, "data": data}, indent=2, default=str) + "\n"


def rows_as(form, rows, fields):
    """Rows for other programs. JSON keeps the exact strings; CSV shows control characters as text."""
    if form == "jsonl":
        return "".join(json.dumps(row, default=str) + "\n" for row in rows)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    cell = lambda value: "" if value is None else clean(" ".join(map(str, value)) if isinstance(value, list) else value)
    writer.writerows([fields, *([cell(row[name]) for name in fields] for row in rows)])
    return out.getvalue()


def send(stream, text):
    """Write and flush. After the reader has gone the descriptor is replaced, so that later writes and the interpreter's own flush at exit are quiet."""
    try:
        stream.write(text)
        stream.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())


def interactive(stream):
    """Whether a person reads the stream: a terminal that can move its cursor, outside CI."""
    return stream.isatty() and os.environ.get("TERM") != "dumb" and "CI" not in os.environ


class Progress:
    """Says on stderr what runs. A terminal shows one line whose seconds count up; anything else gets a line at the start and one at the end."""

    def __init__(self, text, quiet=False):
        self.text, self.quiet, self.stop = clean(text), quiet, threading.Event()
        self.moves = not quiet and interactive(sys.stderr) and "NO_COLOR" not in os.environ

    def tell(self, text):
        if not self.quiet:
            send(sys.stderr, text)

    def count(self):
        while not self.stop.wait(1):
            self.tell(f"\r{self.text}, {time.monotonic() - self.start:.0f} s")

    def __enter__(self):
        self.start = time.monotonic()
        self.tell(self.text + ("" if self.moves else "\n"))
        if self.moves:
            self.thread = threading.Thread(target=self.count, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, kind, error, trace):
        self.stop.set()
        if self.moves:
            self.thread.join()
        ending = f"{'stopped' if kind else 'done'} after {time.monotonic() - self.start:.1f} s\n"
        self.tell(f"\r{self.text}, {ending}" if self.moves else f"{self.text}: {ending}")


def message(kind, what, reason, following):
    """An error in three parts: what happened, why, and what can be done next."""
    return f"{kind}: {what}\n  Reason: {reason}\n  Next: {following}\n"
