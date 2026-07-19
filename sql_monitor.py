#!/usr/bin/env python3
"""Tail JetBrains IDEA SQL logs and rebuild executable SQL statements.

Python 3.12, standard library only.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import queue
import re
import threading
import time
import tkinter as tk
import webbrowser
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox


APP_TITLE = "SQL Monitor"
APP_VERSION = "v1.0.17"
APP_BRAND = "菜鸟驿站出品"
THEME_TOGGLE_TEXT = "切换主题"
LATEST_VERSION_TEXT = "获取最新版本"
LATEST_VERSION_URL = "https://www.cainiao.com/"
CONFIG_FILE = Path.home() / ".sql_monitor_config.json"
DEFAULT_GEOMETRY = "1120x760"
DEFAULT_MAX_LOG_COUNT = "1000"
POLL_MS = 40
ACTIVE_POLL_MS = 1
TAIL_SLEEP_SECONDS = 0.05
LINE_QUEUE_SIZE = 2048
EVENT_QUEUE_SIZE = 2048
QUEUE_PUT_TIMEOUT_SECONDS = 0.05
UI_DRAIN_BUDGET_SECONDS = 0.006
UI_BATCH_MAX_EVENTS = 512
UI_BATCH_MAX_CHARS = 256 * 1024
MAX_TEXT_LINE_CHARS = 1024
SEARCH_BATCH_LINES = 256
SEARCH_BATCH_MAX_MATCHES = 512
SEARCH_HIGHLIGHT_LIMIT = 10_000
SEARCH_REFRESH_DELAY_MS = 100
SCROLL_BOTTOM_THRESHOLD = 0.999
STATUS_ANIMATION_MS = 120
STATUS_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
TIMESTAMP_RE = re.compile(r"^\s*(?P<timestamp>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\b\s*(?P<body>.*)$")
DIRECT_PRINT_KEYWORDS: list[str] = [
    r"sql\s*id",
    r"sqlId",
    r"statement\s*id",
    r"MappedStatement",
]
DIRECT_PRINT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(pattern, re.IGNORECASE) for pattern in DIRECT_PRINT_KEYWORDS
]
WUSHAN_EXCLUDE_KEYWORDS: list[str] = [
    "wushan_",
]

SQL_KEYWORDS = {
    "ADD", "ALL", "ALTER", "AND", "ANY", "AS", "ASC", "BETWEEN", "BY", "CASE", "CHECK",
    "COLUMN", "CONSTRAINT", "CREATE", "CROSS", "DATABASE", "DEFAULT", "DELETE", "DESC",
    "DISTINCT", "DROP", "ELSE", "END", "EXISTS", "FALSE", "FOREIGN", "FROM", "FULL",
    "GROUP", "HAVING", "IN", "INDEX", "INNER", "INSERT", "INTERSECT", "INTO", "IS", "JOIN",
    "KEY", "LEFT", "LIKE", "LIMIT", "NOT", "NULL", "ON", "OR", "ORDER", "OUTER", "PRIMARY",
    "REFERENCES", "RIGHT", "SELECT", "SET", "TABLE", "THEN", "TRUE", "UNION", "UNIQUE",
    "UPDATE", "VALUES", "WHEN", "WHERE", "WITH",
}
SQL_TYPES = {
    "BIGINT", "BINARY", "BIT", "BLOB", "BOOLEAN", "CHAR", "CLOB", "DATE", "DATETIME",
    "DECIMAL", "DOUBLE", "FLOAT", "INT", "INTEGER", "JSON", "LONGTEXT", "NUMERIC", "REAL",
    "SMALLINT", "TEXT", "TIME", "TIMESTAMP", "TINYINT", "VARCHAR",
}
SQL_FUNCTIONS = {
    "AVG", "CAST", "COALESCE", "COUNT", "CURRENT_DATE", "CURRENT_TIME", "CURRENT_TIMESTAMP",
    "IFNULL", "LOWER", "MAX", "MIN", "NOW", "NVL", "SUM", "TRIM", "UPPER",
}

THEMES = {
    "light": {
        "bg": "#f1f2f4",
        "panel": "#f1f2f4",
        "titlebar_bg": "#f1f2f4",
        "titlebar_separator": "#d8dde5",
        "fg": "#222222",
        "muted_fg": "#69707a",
        "entry_bg": "#ffffff",
        "entry_fg": "#111111",
        "text_bg": "#ffffff",
        "text_fg": "#111111",
        "button_bg": "#ffffff",
        "button_hover_bg": "#e9edf3",
        "button_disabled_bg": "#edf0f3",
        "button_disabled_fg": "#9aa1aa",
        "button_fg": "#222222",
        "border": "#b7bdc7",
        "active_border": "#2f7ee6",
        "select_bg": "#cfe8ff",
        "select_fg": "#111111",
        "search_bg": "#fff59d",
        "search_fg": "#111111",
        "search_current_bg": "#ffcc66",
        "search_current_fg": "#111111",
        "timestamp_fg": "#6a737d",
        "direct_print_fg": "#795548",
        "sql_keyword_fg": "#0033b3",
        "sql_type_fg": "#00627a",
        "sql_function_fg": "#7a3e9d",
        "sql_string_fg": "#067d17",
        "sql_number_fg": "#1750eb",
        "sql_comment_fg": "#8c8c8c",
        "sql_operator_fg": "#9a6700",
        "menu_active_bg": "#dbeafe",
        "menu_active_fg": "#111111",
        "link": "#0b63ce",
    },
    "dark": {
        # Soft Darcula-like console palette. The output area intentionally uses
        # muted foregrounds and lower saturation than editor syntax colors to
        # avoid glare during continuous log monitoring.
        "bg": "#2a2c2f",
        "panel": "#2a2c2f",
        "titlebar_bg": "#2a2c2f",
        "titlebar_separator": "#3a3d42",
        "surface": "#303236",
        "fg": "#9aa0a6",
        "muted_fg": "#70777f",
        "entry_bg": "#202124",
        "entry_fg": "#9aa0a6",
        "text_bg": "#202124",
        "text_fg": "#8f969e",
        "button_bg": "#303236",
        "button_hover_bg": "#393c40",
        "button_disabled_bg": "#2a2c2f",
        "button_disabled_fg": "#666d75",
        "button_fg": "#9aa0a6",
        "border": "#35383d",
        "active_border": "#425b78",
        "select_bg": "#333b46",
        "select_fg": "#a9afb6",
        "search_bg": "#403927",
        "search_fg": "#aaa088",
        "search_current_bg": "#4a4029",
        "search_current_fg": "#b6aa90",
        "timestamp_fg": "#6f8f66",
        "direct_print_fg": "#9b8f78",
        "sql_keyword_fg": "#5f7f9f",
        "sql_type_fg": "#608f88",
        "sql_function_fg": "#9d9066",
        "sql_string_fg": "#9f7167",
        "sql_number_fg": "#74869d",
        "sql_comment_fg": "#626a72",
        "sql_operator_fg": "#747b83",
        "menu_active_bg": "#35383d",
        "menu_active_fg": "#a4aab1",
        "link": "#6685a6",
    },
}


MYBATIS_PREPARING_RE = re.compile(r"==>\s+Preparing:\s*(?P<sql>.*)$")
MYBATIS_PARAMETERS_RE = re.compile(r"==>\s+Parameters:\s*(?P<params>.*)$")
SPRING_SQL_START_RE = re.compile(
    r"JdbcTemplate\s*[: -]+.*?Executing prepared SQL statement\s*\[",
    re.IGNORECASE,
)
SPRING_PARAM_RE = re.compile(
    r"Setting SQL statement parameter value:\s*column index\s+(?P<index>\d+),\s*"
    r"parameter value\s*\[(?P<value>.*?)\],\s*value class\s*\[(?P<class>.*?)\]",
    re.IGNORECASE,
)
SPRING_LOG_START_RE = re.compile(
    r"\b(?:DEBUG|TRACE|INFO|WARN|ERROR)\b\s+[^:]+:\s*-\s+",
    re.IGNORECASE,
)


@dataclass
class Param:
    value: str
    type_name: str = ""


@dataclass
class PendingSql:
    source: str
    template: str
    params: dict[int, Param]
    timestamp: str

    @property
    def placeholder_count(self) -> int:
        return count_placeholders(self.template)

    def ordered_params(self) -> list[Param]:
        return [self.params[index] for index in sorted(self.params)]


@dataclass(frozen=True)
class TextSegment:
    text: str
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class RenderedRecord:
    segments: tuple[TextSegment, ...]
    line_span: int


@dataclass(frozen=True)
class ConsoleRenderBatch:
    segments: tuple[TextSegment, ...]
    trim_existing_records: int
    trim_existing_lines: int
    displayed_records: int
    displayed_lines: int


class ConsoleOutputBuffer:
    """Track record boundaries so trimming never scans the Tk document."""

    def __init__(self) -> None:
        self.total_records = 0
        self.displayed_records = 0
        self.displayed_lines = 0
        self.line_spans: deque[int] = deque()

    def prepare(self, events: list[tuple[str, str]], limit: int, renderer) -> ConsoleRenderBatch:
        if not events:
            return ConsoleRenderBatch((), 0, 0, self.displayed_records, self.displayed_lines)

        limit = max(1, limit)
        incoming_count = len(events)
        self.total_records += incoming_count
        overflow = max(0, self.displayed_records + incoming_count - limit)
        trim_existing = min(self.displayed_records, overflow)
        trim_existing_lines = sum(self.line_spans.popleft() for _index in range(trim_existing))
        self.displayed_lines -= trim_existing_lines
        skip_incoming = overflow - trim_existing

        segments: list[TextSegment] = []
        for event in events[skip_incoming:]:
            rendered = renderer(event)
            segments.extend(rendered.segments)
            self.line_spans.append(rendered.line_span)
            self.displayed_lines += rendered.line_span

        self.displayed_records = len(self.line_spans)
        return ConsoleRenderBatch(
            tuple(segments),
            trim_existing,
            trim_existing_lines,
            self.displayed_records,
            self.displayed_lines,
        )

    def reset(self) -> None:
        self.total_records = 0
        self.displayed_records = 0
        self.displayed_lines = 0
        self.line_spans.clear()

    def trim_to_limit(self, limit: int) -> tuple[int, int]:
        trim_records = max(0, self.displayed_records - max(1, limit))
        trim_lines = sum(self.line_spans.popleft() for _index in range(trim_records))
        self.displayed_records = len(self.line_spans)
        self.displayed_lines -= trim_lines
        return trim_records, trim_lines

    @property
    def first_record_line_span(self) -> int:
        return self.line_spans[0] if self.line_spans else 0

    @property
    def last_record_line_span(self) -> int:
        return self.line_spans[-1] if self.line_spans else 0


class BoundedTextBuilder:
    """Split pathological Tk logical lines while retaining syntax tags."""

    def __init__(self, max_line_chars: int = MAX_TEXT_LINE_CHARS) -> None:
        self.max_line_chars = max(1, max_line_chars)
        self.current_line_chars = 0
        self.artificial_breaks = 0
        self.segments: list[TextSegment] = []

    def append(self, text: str, tag: str = "") -> None:
        tags = (tag,) if tag else ()
        position = 0
        while position < len(text):
            capacity = self.max_line_chars - self.current_line_chars
            if capacity == 0:
                self._append_segment("\n", ())
                self.current_line_chars = 0
                self.artificial_breaks += 1
                capacity = self.max_line_chars

            chunk = text[position : position + capacity]
            self._append_segment(chunk, tags)
            position += len(chunk)
            self.current_line_chars += len(chunk)

    def finish_record(self) -> RenderedRecord:
        self._append_segment("\n\n", ())
        return RenderedRecord(tuple(self.segments), self.artificial_breaks + 2)

    def _append_segment(self, text: str, tags: tuple[str, ...]) -> None:
        if not text:
            return
        if self.segments and self.segments[-1].tags == tags:
            previous = self.segments[-1]
            self.segments[-1] = TextSegment(previous.text + text, tags)
            return
        self.segments.append(TextSegment(text, tags))


def unwrap_console_copy(text: str) -> str:
    """Remove visual line breaks while preserving blank record separators."""
    record_separator = "\0"
    return text.replace("\n\n", record_separator).replace("\n", "").replace(record_separator, "\n\n")


def mouse_wheel_scroll_units(delta: int, button_number: int | None = None) -> int:
    """Normalize Windows/macOS wheel deltas and X11 wheel buttons."""
    if button_number == 4:
        return -2
    if button_number == 5:
        return 2
    if not delta:
        return 0
    direction = -1 if delta > 0 else 1
    magnitude = max(2, abs(delta) // 120 * 2)
    return direction * magnitude


def current_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def split_timestamp(line: str) -> tuple[str, str]:
    match = TIMESTAMP_RE.match(line)
    if match:
        return match.group("timestamp"), match.group("body")
    return current_timestamp(), line


def count_placeholders(sql: str) -> int:
    return sum(1 for _ in iter_placeholder_positions(sql))


def iter_placeholder_positions(sql: str):
    in_single = False
    in_double = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False
    index = 0
    while index < len(sql):
        char = sql[index]
        nxt = sql[index + 1] if index + 1 < len(sql) else ""

        if in_line_comment:
            if char in "\r\n":
                in_line_comment = False
            index += 1
            continue
        if in_block_comment:
            if char == "*" and nxt == "/":
                in_block_comment = False
                index += 2
            else:
                index += 1
            continue

        if not in_single and not in_double and not in_backtick:
            if char == "-" and nxt == "-":
                in_line_comment = True
                index += 2
                continue
            if char == "/" and nxt == "*":
                in_block_comment = True
                index += 2
                continue

        if char == "'" and not in_double and not in_backtick:
            if in_single and nxt == "'":
                index += 2
                continue
            in_single = not in_single
        elif char == '"' and not in_single and not in_backtick:
            in_double = not in_double
        elif char == "`" and not in_single and not in_double:
            in_backtick = not in_backtick
        elif char == "?" and not in_single and not in_double and not in_backtick:
            yield index
        index += 1


def replace_placeholders(sql: str, params: list[Param]) -> str:
    parts: list[str] = []
    last = 0
    for param, position in zip(params, iter_placeholder_positions(sql), strict=False):
        parts.append(sql[last:position])
        parts.append(format_sql_literal(param))
        last = position + 1
    parts.append(sql[last:])
    return "".join(parts)


def format_sql_literal(param: Param) -> str:
    raw_value = param.value.strip()
    type_name = param.type_name.lower()
    if raw_value.lower() in {"null", "<null>", "none"}:
        return "NULL"
    if raw_value.lower() in {"true", "false"} and "string" not in type_name:
        return raw_value.upper()

    numeric_types = (
        "int", "long", "short", "byte", "double", "float", "bigdecimal", "biginteger", "number",
    )
    if any(token in type_name for token in numeric_types) and is_number(raw_value):
        return raw_value
    if not type_name and is_number(raw_value):
        return raw_value

    escaped = raw_value.replace("'", "''")
    return f"'{escaped}'"


def is_number(value: str) -> bool:
    return bool(re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value.strip()))


def parse_mybatis_parameters(raw: str) -> list[Param]:
    raw = raw.strip()
    if not raw:
        return []
    params: list[Param] = []
    position = 0
    pattern = re.compile(r"\s*(?P<value>.*?)(?:\((?P<type>[^()]*)\))(?P<sep>,\s*|$)")
    while position < len(raw):
        match = pattern.match(raw, position)
        if not match:
            remainder = raw[position:].strip().strip(",")
            if remainder:
                params.append(Param(remainder, ""))
            break
        params.append(Param(match.group("value").strip(), match.group("type").strip()))
        position = match.end()
    return params


class SqlLogParser:
    def __init__(self, event_queue: queue.Queue[tuple[str, str]]) -> None:
        self.event_queue = event_queue
        self.pending: PendingSql | None = None
        self.spring_sql_timestamp = ""
        self.spring_sql_lines: list[str] = []

    def parse_line(self, line: str) -> None:
        timestamp, body = split_timestamp(line)

        if self.is_collecting_spring_sql():
            self.collect_spring_sql_line(body)
            return

        if self.should_print_directly(body):
            self.emit_direct_line(timestamp, body)

        if match := MYBATIS_PREPARING_RE.search(body):
            self.pending = PendingSql("MyBatis", match.group("sql").strip(), {}, timestamp)
            if self.pending.placeholder_count == 0:
                self.emit_sql(self.pending.timestamp, self.pending.template)
                self.pending = None
            return

        if match := MYBATIS_PARAMETERS_RE.search(body):
            if self.pending and self.pending.source == "MyBatis":
                params = parse_mybatis_parameters(match.group("params"))
                self.emit_sql(self.pending.timestamp, replace_placeholders(self.pending.template, params))
                self.pending = None
            return

        if self.try_start_spring_sql(timestamp, body):
            return

        if match := SPRING_PARAM_RE.search(body):
            if self.pending and self.pending.source == "Spring JdbcTemplate":
                index = int(match.group("index"))
                self.pending.params[index] = Param(match.group("value"), match.group("class"))
                if len(self.pending.params) >= self.pending.placeholder_count:
                    self.emit_sql(
                        self.pending.timestamp,
                        replace_placeholders(self.pending.template, self.pending.ordered_params()),
                    )
                    self.pending = None

    def is_collecting_spring_sql(self) -> bool:
        return bool(self.spring_sql_lines)

    def try_start_spring_sql(self, timestamp: str, body: str) -> bool:
        match = SPRING_SQL_START_RE.search(body)
        if not match:
            return False
        self.spring_sql_timestamp = timestamp
        self.spring_sql_lines = []
        self.collect_spring_sql_line(body[match.end():])
        return True

    def collect_spring_sql_line(self, line: str) -> None:
        sql_fragment, finished = self.extract_spring_sql_fragment(line)
        self.spring_sql_lines.append(sql_fragment)
        if finished:
            template = "\n".join(self.spring_sql_lines).strip()
            self.spring_sql_lines = []
            self.pending = PendingSql("Spring JdbcTemplate", template, {}, self.spring_sql_timestamp or current_timestamp())
            self.spring_sql_timestamp = ""
            if self.pending.placeholder_count == 0:
                self.emit_sql(self.pending.timestamp, self.pending.template)
                self.pending = None

    def extract_spring_sql_fragment(self, line: str) -> tuple[str, bool]:
        end_index = self.find_spring_sql_end(line)
        if end_index == -1:
            return line, False
        return line[:end_index], True

    def find_spring_sql_end(self, line: str) -> int:
        in_single = False
        in_double = False
        for index, char in enumerate(line):
            next_char = line[index + 1] if index + 1 < len(line) else ""
            if char == "'" and not in_double:
                if in_single and next_char == "'":
                    continue
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif char == "]" and not in_single and not in_double:
                return index
        return -1

    def emit_sql(self, timestamp: str, sql: str) -> None:
        normalized = " ".join(sql.split())
        if normalized:
            suffix = "" if normalized.endswith(";") else ";"
            self.put_event(("sql", f"{timestamp} {normalized}{suffix}"))

    def emit_direct_line(self, timestamp: str, line: str) -> None:
        normalized = " ".join(line.split())
        if normalized:
            self.put_event(("direct", f"{timestamp} {normalized}"))

    def should_print_directly(self, line: str) -> bool:
        return any(pattern.search(line) for pattern in DIRECT_PRINT_PATTERNS)

    def put_event(self, event: tuple[str, str]) -> None:
        # The tailed file is the durable source. Backpressure lets the reader
        # catch up after bursts without silently dropping parsed records.
        self.event_queue.put(event)


class TailReader(threading.Thread):
    def __init__(self, path: str, line_queue: queue.Queue[str], stop_event: threading.Event) -> None:
        super().__init__(daemon=True)
        self.path = path
        self.line_queue = line_queue
        self.stop_event = stop_event

    def run(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as file:
                file.seek(0, os.SEEK_END)
                while not self.stop_event.is_set():
                    line = file.readline()
                    if line:
                        self.enqueue(line.rstrip("\r\n"))
                        continue
                    try:
                        if os.path.getsize(self.path) < file.tell():
                            file.seek(0, os.SEEK_SET)
                    except OSError:
                        pass
                    time.sleep(TAIL_SLEEP_SECONDS)
        except OSError as exc:
            self.enqueue(f"[读取日志失败] {exc}")

    def enqueue(self, line: str) -> None:
        while not self.stop_event.is_set():
            try:
                self.line_queue.put(line, timeout=QUEUE_PUT_TIMEOUT_SECONDS)
                return
            except queue.Full:
                continue


class Analyzer(threading.Thread):
    def __init__(
        self,
        line_queue: queue.Queue[str],
        event_queue: queue.Queue[tuple[str, str]],
        stop_event: threading.Event,
        wushan_exclude_enabled_provider=None,
    ) -> None:
        super().__init__(daemon=True)
        self.line_queue = line_queue
        self.event_queue = event_queue
        self.stop_event = stop_event
        self.wushan_exclude_enabled_provider = wushan_exclude_enabled_provider
        self.parser = SqlLogParser(event_queue)

    def run(self) -> None:
        while not self.stop_event.is_set() or not self.line_queue.empty():
            try:
                line = self.line_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if not self.should_exclude(line):
                self.parser.parse_line(line)
            self.line_queue.task_done()

    def should_exclude(self, line: str) -> bool:
        if not self.is_wushan_exclude_enabled():
            return False
        return any(keyword in line for keyword in WUSHAN_EXCLUDE_KEYWORDS)

    def is_wushan_exclude_enabled(self) -> bool:
        if not self.wushan_exclude_enabled_provider:
            return False
        try:
            return bool(self.wushan_exclude_enabled_provider())
        except Exception:
            return False


class ThemedScrollbar(tk.Canvas):
    def __init__(self, parent: tk.Widget, command, orient: str = "vertical") -> None:
        options = {"width": 14} if orient == "vertical" else {"height": 14}
        super().__init__(parent, highlightthickness=0, borderwidth=0, **options)
        self.command = command
        self.orient = orient
        self.first = 0.0
        self.last = 1.0
        self.drag_start_position: int | None = None
        self.drag_start_first = 0.0
        self.track_color = "#161b22"
        self.thumb_color = "#30363d"
        self.thumb_hover_color = "#484f58"
        self.is_hovering = False
        self.redraw_pending = False

        self.bind("<Configure>", lambda _event: self.schedule_redraw())
        self.bind("<Button-1>", self.on_button_press)
        self.bind("<B1-Motion>", self.on_drag)
        self.bind("<ButtonRelease-1>", self.on_button_release)
        self.bind("<Enter>", self.on_enter)
        self.bind("<Leave>", self.on_leave)

    def set_theme(self, track_color: str, thumb_color: str, thumb_hover_color: str) -> None:
        self.track_color = track_color
        self.thumb_color = thumb_color
        self.thumb_hover_color = thumb_hover_color
        self.configure(bg=track_color)
        self.schedule_redraw()

    def set(self, first: str, last: str) -> None:
        self.first = max(0.0, min(1.0, float(first)))
        self.last = max(self.first, min(1.0, float(last)))
        self.schedule_redraw()

    def schedule_redraw(self) -> None:
        if self.redraw_pending:
            return
        self.redraw_pending = True
        self.after_idle(self.redraw)

    def redraw(self) -> None:
        self.redraw_pending = False
        self.delete("thumb")
        length = self.track_length()
        cross_length = self.cross_length()
        thumb_start = int(self.first * length)
        thumb_end = int(self.last * length)
        if thumb_end - thumb_start < 28:
            thumb_end = min(length, thumb_start + 28)
        color = self.thumb_hover_color if self.is_hovering else self.thumb_color
        if self.orient == "vertical":
            coordinates = (
                3,
                thumb_start + 2,
                cross_length - 3,
                max(thumb_start + 3, thumb_end - 2),
            )
        else:
            coordinates = (
                thumb_start + 2,
                3,
                max(thumb_start + 3, thumb_end - 2),
                cross_length - 3,
            )
        self.create_rectangle(*coordinates, fill=color, outline=color, tags="thumb")

    def on_button_press(self, event: tk.Event) -> None:
        position = self.pointer_position(event)
        self.drag_start_position = position
        self.drag_start_first = self.first
        start, end = self.thumb_bounds()
        if position < start or position > end:
            self.scroll_to_pointer(position)

    def on_drag(self, event: tk.Event) -> None:
        if self.drag_start_position is None:
            return
        length = self.track_length()
        view_size = max(0.01, self.last - self.first)
        delta = (self.pointer_position(event) - self.drag_start_position) / length
        target = max(0.0, min(1.0 - view_size, self.drag_start_first + delta))
        self.command("moveto", target)

    def on_button_release(self, _event: tk.Event) -> None:
        self.drag_start_position = None

    def on_enter(self, _event: tk.Event) -> None:
        self.is_hovering = True
        self.schedule_redraw()

    def on_leave(self, _event: tk.Event) -> None:
        self.is_hovering = False
        self.schedule_redraw()

    def scroll_to_pointer(self, position: int) -> None:
        length = self.track_length()
        view_size = max(0.01, self.last - self.first)
        target = max(0.0, min(1.0 - view_size, (position / length) - (view_size / 2)))
        self.command("moveto", target)

    def thumb_bounds(self) -> tuple[int, int]:
        length = self.track_length()
        return int(self.first * length), int(self.last * length)

    def pointer_position(self, event: tk.Event) -> int:
        return event.y if self.orient == "vertical" else event.x

    def track_length(self) -> int:
        return max(1, self.winfo_height() if self.orient == "vertical" else self.winfo_width())

    def cross_length(self) -> int:
        return max(1, self.winfo_width() if self.orient == "vertical" else self.winfo_height())


class SQLMonitorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.config_data = self.load_config()
        self.theme_name = str(self.config_data.get("theme", "light"))
        self.apply_window_appearance()
        self.minsize(860, 560)

        self.path_var = tk.StringVar()
        self.max_log_var = tk.StringVar(value=DEFAULT_MAX_LOG_COUNT)
        self.status_var = tk.StringVar(value="准备")
        self.search_var = tk.StringVar()
        self.exclude_wushan_var = tk.BooleanVar(value=False)
        self.last_normal_geometry = str(self.config_data.get("geometry", DEFAULT_GEOMETRY))

        self.stop_event: threading.Event | None = None
        self.reader: TailReader | None = None
        self.analyzer: Analyzer | None = None
        self.line_queue: queue.Queue[str] | None = None
        self.event_queue: queue.Queue[tuple[str, str]] | None = None
        self.output_buffer = ConsoleOutputBuffer()
        self.log_count = 0
        self.auto_scroll = True
        self.scroll_to_end_pending = False
        self.listening = False
        self.status_frame_index = 0
        self.status_animation_job: str | None = None
        self.search_entry: tk.Entry | None = None
        self.search_scan_job: str | None = None
        self.search_refresh_job: str | None = None
        self.search_scan_generation = 0
        self.search_scan_ranges: deque[tuple[str, str]] = deque()
        self.search_match_count = 0
        self.search_focus_pending = False
        self.theme_widgets: list[tk.Widget] = []
        self.button_widgets: list[tk.Label] = []
        self.entry_widgets: list[tk.Entry] = []
        self.checkbutton_widgets: list[tk.Checkbutton] = []
        self.titlebar_separator: tk.Frame | None = None
        self.button_commands: dict[tk.Label, object] = {}

        self.configure_grid()
        self.build_titlebar_separator()
        self.build_controls()
        self.build_output_windows()
        self.search_var.trace_add("write", lambda *_args: self.highlight_search())
        self.restore_config()
        self.apply_theme()
        self.update_button_states()
        self.bind("<Configure>", self.remember_normal_geometry)
        self.bind_all("<Control-f>", self.open_search)
        self.bind_all("<Control-F>", self.open_search)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(POLL_MS, self.poll_events)

    def configure_grid(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

    def build_titlebar_separator(self) -> None:
        self.titlebar_separator = tk.Frame(self, height=1, borderwidth=0, highlightthickness=0)
        self.titlebar_separator.grid(row=0, column=0, sticky="ew")

    def build_controls(self) -> None:
        frame = tk.Frame(self, padx=8, pady=8)
        frame.grid(row=1, column=0, sticky="ew")
        frame.columnconfigure(1, weight=1)
        self.theme_widgets.append(frame)

        self.add_label(frame, "日志文件路径").grid(row=0, column=0, padx=(0, 6), sticky="w")
        path_entry = self.add_entry(frame, self.path_var)
        path_entry.grid(row=0, column=1, padx=(0, 6), sticky="ew")
        self.add_button(frame, "选择文件", self.choose_file).grid(row=0, column=2, padx=(0, 10))

        self.add_label(frame, "日志展示条数").grid(row=0, column=3, padx=(0, 6), sticky="w")
        max_entry = self.add_entry(frame, self.max_log_var, width=8)
        max_entry.configure(validate="key", validatecommand=(self.register(self.validate_digits), "%P"))
        max_entry.grid(row=0, column=4, padx=(0, 10))
        self.start_button = self.add_button(frame, "开始监听", self.start_listening)
        self.start_button.grid(row=0, column=5, padx=(0, 6))
        self.stop_button = self.add_button(frame, "停止监听", self.stop_listening)
        self.stop_button.grid(row=0, column=6)

    def build_output_windows(self) -> None:
        label_frame = tk.Frame(self, padx=8, pady=4)
        label_frame.grid(row=2, column=0, sticky="ew")
        label_frame.columnconfigure(1, weight=1)
        self.theme_widgets.append(label_frame)

        self.add_label(label_frame, "SQL输出窗口").grid(row=0, column=0, sticky="w")

        self.exclude_wushan_check = self.add_checkbutton(label_frame, "屏蔽巫山", self.exclude_wushan_var)
        self.exclude_wushan_check.grid(row=0, column=2, padx=(12, 10), sticky="e")

        self.add_label(label_frame, "搜索日志：").grid(row=0, column=3, padx=(0, 4), sticky="e")
        self.search_entry = self.add_entry(label_frame, self.search_var, width=24)
        self.search_entry.grid(row=0, column=4, sticky="e")
        self.search_entry.bind("<Return>", lambda _event: self.focus_next_match())

        self.sql_text = self.create_scrolled_text(row=3)
        self.create_output_menu()
        self.configure_text_tags()
        self.build_status_bar()

    def build_status_bar(self) -> None:
        status_frame = tk.Frame(self, padx=8, pady=5)
        status_frame.grid(row=4, column=0, sticky="ew")
        status_frame.columnconfigure(0, weight=1)
        self.theme_widgets.append(status_frame)

        self.status_label = self.add_label(status_frame, "")
        self.status_label.configure(textvariable=self.status_var)
        self.status_label.grid(row=0, column=0, sticky="w")

        right_frame = tk.Frame(status_frame)
        right_frame.grid(row=0, column=1, sticky="e")
        self.theme_widgets.append(right_frame)

        self.theme_link = self.add_link(right_frame, THEME_TOGGLE_TEXT, self.toggle_theme)
        self.theme_link.pack(side="left")
        self.version_label = self.add_label(right_frame, f" | 当前版本：{APP_VERSION} | ")
        self.version_label.pack(side="left")
        self.latest_link = self.add_link(right_frame, LATEST_VERSION_TEXT, self.open_latest_version)
        self.latest_link.pack(side="left")
        self.brand_label = self.add_label(right_frame, f" | {APP_BRAND}")
        self.brand_label.pack(side="left")

    def create_scrolled_text(self, row: int) -> tk.Text:
        frame = tk.Frame(self, padx=8, pady=0)
        frame.grid(row=row, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.theme_widgets.append(frame)

        text = tk.Text(
            frame,
            wrap="none",
            undo=False,
            autoseparators=False,
            maxundo=0,
            font=self.console_font(),
            relief="solid",
            borderwidth=1,
            highlightthickness=0,
            padx=8,
            pady=6,
        )
        scrollbar = ThemedScrollbar(frame, command=text.yview, orient="vertical")
        horizontal_scrollbar = ThemedScrollbar(frame, command=text.xview, orient="horizontal")
        self.sql_scrollbar = scrollbar
        text.configure(yscrollcommand=self.on_sql_scroll, xscrollcommand=horizontal_scrollbar.set)
        text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal_scrollbar.grid(row=1, column=0, sticky="ew")
        self.theme_widgets.extend([text, scrollbar, horizontal_scrollbar])
        text.bind("<MouseWheel>", self.on_sql_mouse_wheel)
        text.bind("<Button-4>", self.on_sql_mouse_wheel)
        text.bind("<Button-5>", self.on_sql_mouse_wheel)
        for sequence in ("<KeyRelease>", "<ButtonRelease-1>"):
            text.bind(sequence, lambda _event: self.after_idle(self.refresh_auto_scroll), add=True)
        return text

    def on_sql_mouse_wheel(self, event: tk.Event) -> str:
        units = mouse_wheel_scroll_units(
            int(getattr(event, "delta", 0)),
            getattr(event, "num", None),
        )
        if units:
            self.sql_text.yview_scroll(units, "units")
        self.after_idle(self.refresh_auto_scroll)
        return "break"

    def console_font(self) -> tuple[str, int]:
        system = platform.system()
        if system == "Windows":
            return ("JetBrains Mono", 10)
        if system == "Darwin":
            return ("JetBrains Mono", 11)
        return ("JetBrains Mono", 10)

    def add_label(self, parent: tk.Widget, text: str) -> tk.Label:
        label = tk.Label(parent, text=text)
        self.theme_widgets.append(label)
        return label

    def add_entry(self, parent: tk.Widget, variable: tk.StringVar, width: int | None = None) -> tk.Entry:
        entry = tk.Entry(parent, textvariable=variable, width=width, relief="solid", borderwidth=1, highlightthickness=0)
        self.theme_widgets.append(entry)
        self.entry_widgets.append(entry)
        return entry

    def add_checkbutton(self, parent: tk.Widget, text: str, variable: tk.BooleanVar) -> tk.Checkbutton:
        checkbutton = tk.Checkbutton(
            parent,
            text=text,
            variable=variable,
            cursor="hand2",
            padx=0,
            pady=0,
            borderwidth=0,
            highlightthickness=0,
            takefocus=True,
        )
        self.theme_widgets.append(checkbutton)
        self.checkbutton_widgets.append(checkbutton)
        return checkbutton

    def add_button(self, parent: tk.Widget, text: str, command) -> tk.Label:
        button = tk.Label(
            parent,
            text=text,
            cursor="hand2",
            padx=16,
            pady=3,
            relief="solid",
            borderwidth=1,
            anchor="center",
        )
        self.button_commands[button] = command
        button.enabled = True  # type: ignore[attr-defined]
        button.bind("<Button-1>", self.invoke_button)
        button.bind("<Return>", self.invoke_button)
        button.bind("<Enter>", lambda event: self.set_button_hover(event.widget, True))
        button.bind("<Leave>", lambda event: self.set_button_hover(event.widget, False))
        self.theme_widgets.append(button)
        self.button_widgets.append(button)
        return button

    def invoke_button(self, event: tk.Event) -> None:
        button = event.widget
        if not getattr(button, "enabled", True):
            return
        command = self.button_commands.get(button)
        if command:
            command()

    def set_button_enabled(self, button: tk.Label, enabled: bool) -> None:
        button.enabled = enabled  # type: ignore[attr-defined]
        button.configure(cursor="hand2" if enabled else "arrow")
        self.apply_button_style(button)

    def set_button_hover(self, button: tk.Widget, hovering: bool) -> None:
        if not getattr(button, "enabled", True):
            return
        theme = THEMES.get(self.theme_name, THEMES["light"])
        color = theme["button_hover_bg"] if hovering else theme["button_bg"]
        self.safe_configure(button, bg=color)

    def apply_button_style(self, button: tk.Widget) -> None:
        theme = THEMES.get(self.theme_name, THEMES["light"])
        enabled = getattr(button, "enabled", True)
        self.safe_configure(
            button,
            bg=theme["button_bg"] if enabled else theme["button_disabled_bg"],
            fg=theme["button_fg"] if enabled else theme["button_disabled_fg"],
            highlightbackground=theme["border"],
            borderwidth=1,
            relief="solid",
        )

    def update_button_states(self) -> None:
        self.set_button_enabled(self.start_button, not self.listening)
        self.set_button_enabled(self.stop_button, self.listening)

    def add_link(self, parent: tk.Widget, text: str, command) -> tk.Label:
        link = tk.Label(parent, text=text, cursor="hand2")
        link.bind("<Button-1>", lambda _event: command())
        self.theme_widgets.append(link)
        return link

    def create_output_menu(self) -> None:
        self.output_menu_popup: tk.Toplevel | None = None
        self.sql_text.bind("<<Copy>>", self.copy_output_selection)
        self.sql_text.bind("<Button-3>", self.show_output_menu)
        self.sql_text.bind("<Button-2>", self.show_output_menu)
        self.sql_text.bind("<Control-Button-1>", self.show_output_menu)

    def show_output_menu(self, event: tk.Event) -> str:
        self.close_output_menu()
        theme = THEMES.get(self.theme_name, THEMES["light"])

        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.transient(self)
        popup.configure(bg=theme["border"], borderwidth=0, highlightthickness=0)

        container = tk.Frame(
            popup,
            bg=theme["border"],
            padx=1,
            pady=1,
            borderwidth=0,
            highlightthickness=0,
        )
        container.pack(fill="both", expand=True)

        self.add_output_menu_item(container, theme, "复制", self.copy_output_from_menu)
        self.add_output_menu_item(container, theme, "清空", self.clear_output_from_menu)

        popup.bind("<Escape>", lambda _event: self.close_output_menu())
        popup.geometry(f"+{event.x_root}+{event.y_root}")
        popup.update_idletasks()
        popup.lift(self)
        self.output_menu_popup = popup
        self.bind_all("<ButtonPress-1>", self.close_output_menu_on_outer_click, add="+")
        return "break"

    def add_output_menu_item(
        self,
        parent: tk.Widget,
        theme: dict[str, str],
        text: str,
        command: Callable[[], str],
    ) -> None:
        item = tk.Label(
            parent,
            text=text,
            anchor="w",
            padx=16,
            pady=7,
            cursor="hand2",
            bg=theme["panel"],
            fg=theme["fg"],
            borderwidth=0,
            highlightthickness=0,
        )
        item.pack(fill="x")
        item.bind(
            "<Enter>",
            lambda _event: item.configure(
                bg=theme.get("menu_active_bg", theme["button_hover_bg"]),
                fg=theme.get("menu_active_fg", theme["fg"]),
            ),
        )
        item.bind("<Leave>", lambda _event: item.configure(bg=theme["panel"], fg=theme["fg"]))
        item.bind("<ButtonPress-1>", lambda _event: "break")
        item.bind("<ButtonRelease-1>", lambda _event: command())

    def copy_output_from_menu(self) -> str:
        try:
            content = self.sql_text.get("sel.first", "sel.last")
        except tk.TclError:
            content = self.sql_text.get("1.0", "end-1c")

        if content:
            self.clipboard_clear()
            self.clipboard_append(unwrap_console_copy(content))

        self.close_output_menu()
        return "break"

    def copy_output_selection(self, _event: tk.Event | None = None) -> str:
        try:
            content = self.sql_text.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.clipboard_clear()
        self.clipboard_append(unwrap_console_copy(content))
        return "break"

    def clear_output_from_menu(self) -> str:
        self.close_output_menu()
        self.clear_sql_output()
        return "break"

    def close_output_menu_on_outer_click(self, event: tk.Event) -> None:
        popup = getattr(self, "output_menu_popup", None)
        if not popup or not popup.winfo_exists():
            return

        x = popup.winfo_rootx()
        y = popup.winfo_rooty()
        width = popup.winfo_width()
        height = popup.winfo_height()
        if x <= event.x_root <= x + width and y <= event.y_root <= y + height:
            return

        self.close_output_menu()

    def close_output_menu(self) -> None:
        popup = getattr(self, "output_menu_popup", None)
        if popup and popup.winfo_exists():
            popup.destroy()
        self.output_menu_popup = None
        try:
            self.unbind_all("<ButtonPress-1>")
        except tk.TclError:
            pass

    def clear_sql_output(self) -> None:
        self.sql_text.delete("1.0", "end")
        self.output_buffer.reset()
        self.log_count = 0
        self.clear_search_highlight()

    def choose_file(self) -> None:
        path = filedialog.askopenfilename(title="选择 IDEA SQL 日志文件")
        if path:
            self.path_var.set(path)

    def start_listening(self) -> None:
        if self.reader and self.reader.is_alive():
            return
        path = self.path_var.get().strip()
        if not path:
            messagebox.showwarning("缺少日志文件", "请选择日志文件路径。")
            return
        if not os.path.isfile(path):
            messagebox.showwarning("日志文件不存在", "日志文件路径不存在或不是文件。")
            return

        self.stop_event = threading.Event()
        self.line_queue = queue.Queue(maxsize=LINE_QUEUE_SIZE)
        self.event_queue = queue.Queue(maxsize=EVENT_QUEUE_SIZE)
        self.reader = TailReader(path, self.line_queue, self.stop_event)
        self.analyzer = Analyzer(self.line_queue, self.event_queue, self.stop_event, self.is_wushan_exclude_enabled)
        self.analyzer.start()
        self.reader.start()
        self.listening = True
        self.update_button_states()
        self.start_status_animation()

    def stop_listening(self) -> None:
        if self.stop_event:
            self.stop_event.set()
        self.listening = False
        self.update_button_states()
        self.stop_status_animation("停止监听")

    def start_status_animation(self) -> None:
        if self.status_animation_job:
            self.after_cancel(self.status_animation_job)
        self.status_frame_index = 0
        self.animate_status()

    def animate_status(self) -> None:
        if not self.listening:
            self.status_animation_job = None
            return
        frame = STATUS_FRAMES[self.status_frame_index % len(STATUS_FRAMES)]
        self.status_var.set(f"监听中 {frame}")
        self.status_frame_index += 1
        self.status_animation_job = self.after(STATUS_ANIMATION_MS, self.animate_status)

    def stop_status_animation(self, status: str) -> None:
        if self.status_animation_job:
            self.after_cancel(self.status_animation_job)
            self.status_animation_job = None
        self.status_var.set(status)

    def poll_events(self) -> None:
        events: list[tuple[str, str]] = []
        if self.event_queue:
            deadline = time.perf_counter() + UI_DRAIN_BUDGET_SECONDS
            character_count = 0
            while len(events) < UI_BATCH_MAX_EVENTS:
                try:
                    event_type, text = self.event_queue.get_nowait()
                except queue.Empty:
                    break
                if event_type in {"sql", "direct"}:
                    events.append((event_type, text))
                    character_count += len(text)
                self.event_queue.task_done()

                if character_count >= UI_BATCH_MAX_CHARS or time.perf_counter() >= deadline:
                    break

        if events:
            self.append_log_batch(events)

        queue_has_more = bool(self.event_queue and not self.event_queue.empty())
        self.after(ACTIVE_POLL_MS if queue_has_more else POLL_MS, self.poll_events)

    def append_sql(self, sql: str) -> None:
        self.append_log_batch([("sql", sql)])

    def append_direct_log(self, text: str) -> None:
        self.append_log_batch([("direct", text)])

    def append_log_batch(self, events: list[tuple[str, str]]) -> None:
        if not events:
            return

        should_follow = self.auto_scroll or self.is_sql_scrolled_to_bottom()
        batch = self.output_buffer.prepare(events, self.get_max_log_count(), self.render_output_record)
        if batch.trim_existing_lines:
            first_remaining_line = batch.trim_existing_lines + 1
            self.sql_text.delete("1.0", f"{first_remaining_line}.0")
            if self.search_var.get():
                self.schedule_search_refresh()

        insert_start = self.sql_text.index("end-1c")
        self.insert_text_segments(batch.segments)
        insert_end = self.sql_text.index("end-1c")
        self.log_count = batch.displayed_records

        if self.search_var.get() and insert_start != insert_end:
            self.schedule_search_range(insert_start, insert_end)
        if should_follow:
            self.request_scroll_to_end()

    def insert_text_segments(self, segments: tuple[TextSegment, ...]) -> None:
        if not segments:
            return
        arguments: list[object] = []
        for segment in segments:
            arguments.extend((segment.text, segment.tags))
        self.sql_text.insert("end", arguments[0], *arguments[1:])

    def render_output_record(self, event: tuple[str, str]) -> RenderedRecord:
        event_type, text = event
        if event_type == "direct":
            return self.render_direct_record(text)
        return self.render_sql_record(text)

    def render_direct_record(self, text: str) -> RenderedRecord:
        builder = BoundedTextBuilder()
        match = TIMESTAMP_RE.match(text)
        if not match:
            builder.append(text, "direct_print")
            return builder.finish_record()

        timestamp = match.group("timestamp")
        body = match.group("body")
        builder.append(timestamp, "timestamp")
        builder.append(" ")
        builder.append(body, "direct_print")
        return builder.finish_record()

    def render_sql_record(self, text: str) -> RenderedRecord:
        builder = BoundedTextBuilder()
        match = TIMESTAMP_RE.match(text)
        if not match:
            self.append_sql_segments(builder, text)
            return builder.finish_record()

        timestamp = match.group("timestamp")
        body = match.group("body")
        builder.append(timestamp, "timestamp")
        builder.append(" ")
        self.append_sql_segments(builder, body)
        return builder.finish_record()

    def append_sql_segments(self, builder: BoundedTextBuilder, sql: str) -> None:
        for segment, tag in self.tokenize_sql(sql):
            builder.append(segment, tag)

    def request_scroll_to_end(self) -> None:
        if self.scroll_to_end_pending:
            return
        self.scroll_to_end_pending = True
        self.after_idle(self.scroll_to_end)

    def scroll_to_end(self) -> None:
        self.scroll_to_end_pending = False
        try:
            self.sql_text.yview_moveto(1.0)
            self.auto_scroll = True
        except tk.TclError:
            pass

    def tokenize_sql(self, sql: str):
        index = 0
        length = len(sql)
        while index < length:
            char = sql[index]
            nxt = sql[index + 1] if index + 1 < length else ""

            if char.isspace():
                start = index
                while index < length and sql[index].isspace():
                    index += 1
                yield sql[start:index], ""
                continue

            if char == "-" and nxt == "-":
                yield sql[index:], "sql_comment"
                break

            if char == "/" and nxt == "*":
                end = sql.find("*/", index + 2)
                if end == -1:
                    yield sql[index:], "sql_comment"
                    break
                yield sql[index:end + 2], "sql_comment"
                index = end + 2
                continue

            if char in {"'", '"'}:
                start = index
                quote = char
                index += 1
                while index < length:
                    current = sql[index]
                    next_char = sql[index + 1] if index + 1 < length else ""
                    if current == quote:
                        if quote == "'" and next_char == "'":
                            index += 2
                            continue
                        index += 1
                        break
                    if current == "\\" and index + 1 < length:
                        index += 2
                        continue
                    index += 1
                yield sql[start:index], "sql_string"
                continue

            if char == "`":
                start = index
                index += 1
                while index < length:
                    if sql[index] == "`":
                        index += 1
                        break
                    index += 1
                yield sql[start:index], "sql_string"
                continue

            if char.isdigit() or (char == "." and nxt.isdigit()):
                start = index
                index += 1
                while index < length and (sql[index].isalnum() or sql[index] in "."):
                    index += 1
                yield sql[start:index], "sql_number"
                continue

            if char.isalpha() or char == "_":
                start = index
                index += 1
                while index < length and (sql[index].isalnum() or sql[index] in "_$"):
                    index += 1
                word = sql[start:index]
                upper_word = word.upper()
                tag = ""
                if upper_word in SQL_KEYWORDS:
                    tag = "sql_keyword"
                elif upper_word in SQL_TYPES:
                    tag = "sql_type"
                elif upper_word in SQL_FUNCTIONS:
                    tag = "sql_function"
                yield word, tag
                continue

            if char in "=<>!+-*/%,.;()[]{}":
                yield char, "sql_operator"
                index += 1
                continue

            yield char, ""
            index += 1

    def trim_sql_output(self) -> None:
        _trim_records, trim_lines = self.output_buffer.trim_to_limit(self.get_max_log_count())
        if trim_lines:
            self.sql_text.delete("1.0", f"{trim_lines + 1}.0")
        self.log_count = self.output_buffer.displayed_records

    def get_max_log_count(self) -> int:
        try:
            return max(1, int(self.max_log_var.get()))
        except ValueError:
            self.max_log_var.set(DEFAULT_MAX_LOG_COUNT)
            return int(DEFAULT_MAX_LOG_COUNT)

    def on_sql_scroll(self, first: str, last: str) -> None:
        self.sql_scrollbar.set(first, last)
        self.auto_scroll = float(last) >= SCROLL_BOTTOM_THRESHOLD

    def refresh_auto_scroll(self) -> None:
        self.auto_scroll = self.is_sql_scrolled_to_bottom()

    def is_sql_scrolled_to_bottom(self) -> bool:
        try:
            return self.sql_text.yview()[1] >= SCROLL_BOTTOM_THRESHOLD
        except tk.TclError:
            return True

    def configure_text_tags(self) -> None:
        theme = THEMES.get(self.theme_name, THEMES["light"])
        self.sql_text.tag_configure("timestamp", foreground=theme["timestamp_fg"])
        self.sql_text.tag_configure("direct_print", foreground=theme["direct_print_fg"])
        self.sql_text.tag_configure("sql_keyword", foreground=theme["sql_keyword_fg"])
        self.sql_text.tag_configure("sql_type", foreground=theme["sql_type_fg"])
        self.sql_text.tag_configure("sql_function", foreground=theme["sql_function_fg"])
        self.sql_text.tag_configure("sql_string", foreground=theme["sql_string_fg"])
        self.sql_text.tag_configure("sql_number", foreground=theme["sql_number_fg"])
        self.sql_text.tag_configure("sql_comment", foreground=theme["sql_comment_fg"])
        self.sql_text.tag_configure("sql_operator", foreground=theme["sql_operator_fg"])
        self.sql_text.tag_configure(
            "search_match",
            background=theme["search_bg"],
            foreground=theme["search_fg"],
        )
        self.sql_text.tag_configure(
            "search_current",
            background=theme["search_current_bg"],
            foreground=theme["search_current_fg"],
        )
        self.sql_text.tag_raise("search_match")
        self.sql_text.tag_raise("search_current")

    def open_search(self, event: tk.Event | None) -> str:
        if self.search_entry:
            self.search_entry.focus_set()
            self.search_entry.select_range(0, "end")
        return "break"

    def close_search(self) -> None:
        self.clear_search_highlight()
        self.search_var.set("")

    def clear_search_highlight(self) -> None:
        self.cancel_search_scan()
        self.cancel_search_refresh()
        self.sql_text.tag_remove("search_match", "1.0", "end")
        self.sql_text.tag_remove("search_current", "1.0", "end")

    def highlight_search(self, focus_first: bool = True) -> None:
        self.cancel_search_scan()
        self.cancel_search_refresh()
        keyword = self.search_var.get()
        self.sql_text.tag_remove("search_match", "1.0", "end")
        self.sql_text.tag_remove("search_current", "1.0", "end")
        self.search_match_count = 0
        if not keyword:
            return

        self.search_focus_pending = focus_first
        generation = self.search_scan_generation
        document_end = self.sql_text.index("end")
        viewport_start = self.sql_text.index("@0,0 linestart")
        viewport_bottom = max(0, self.sql_text.winfo_height() - 1)
        viewport_stop = self.sql_text.index(f"@0,{viewport_bottom} +1 lines linestart")
        if self.sql_text.compare(viewport_stop, ">", document_end):
            viewport_stop = document_end

        # Editors prioritize visible feedback, then search forward and wrap.
        self.enqueue_search_range(viewport_start, viewport_stop)
        self.enqueue_search_range(viewport_stop, document_end)
        self.enqueue_search_range("1.0", viewport_start)
        self.search_scan_job = self.after_idle(lambda: self.scan_search_chunk(generation))

    def cancel_search_scan(self) -> None:
        self.search_scan_generation += 1
        if self.search_scan_job:
            try:
                self.after_cancel(self.search_scan_job)
            except tk.TclError:
                pass
        self.search_scan_job = None
        self.search_scan_ranges.clear()
        self.search_focus_pending = False

    def cancel_search_refresh(self) -> None:
        if self.search_refresh_job:
            try:
                self.after_cancel(self.search_refresh_job)
            except tk.TclError:
                pass
        self.search_refresh_job = None

    def schedule_search_refresh(self) -> None:
        self.cancel_search_refresh()
        self.search_refresh_job = self.after(
            SEARCH_REFRESH_DELAY_MS,
            self.refresh_search_after_output,
        )

    def refresh_search_after_output(self) -> None:
        self.search_refresh_job = None
        if self.search_var.get():
            self.highlight_search(focus_first=False)

    def enqueue_search_range(self, start: str, stop: str) -> None:
        start = self.sql_text.index(start)
        stop = self.sql_text.index(stop)
        if self.sql_text.compare(start, ">=", stop):
            return
        if self.search_scan_ranges:
            previous_start, previous_stop = self.search_scan_ranges[-1]
            if self.sql_text.compare(previous_stop, "==", start):
                self.search_scan_ranges[-1] = (previous_start, stop)
                return
        self.search_scan_ranges.append((start, stop))

    def schedule_search_range(self, start: str, stop: str) -> None:
        if not self.search_var.get() or self.search_match_count >= SEARCH_HIGHLIGHT_LIMIT:
            return
        self.enqueue_search_range(start, stop)
        if self.search_scan_job is None and self.search_scan_ranges:
            generation = self.search_scan_generation
            self.search_scan_job = self.after_idle(lambda: self.scan_search_chunk(generation))

    def scan_search_chunk(self, generation: int) -> None:
        self.search_scan_job = None
        if generation != self.search_scan_generation or not self.search_var.get():
            return

        while self.search_scan_ranges:
            start, range_stop = self.search_scan_ranges.popleft()
            document_end = self.sql_text.index("end")
            if self.sql_text.compare(start, ">", document_end):
                continue
            if self.sql_text.compare(range_stop, ">", document_end):
                range_stop = document_end
            if self.sql_text.compare(start, ">=", range_stop):
                continue
            break
        else:
            return

        chunk_stop = self.sql_text.index(f"{start}+{SEARCH_BATCH_LINES} lines")
        if self.sql_text.compare(chunk_stop, ">", range_stop):
            chunk_stop = range_stop

        remaining = SEARCH_HIGHLIGHT_LIMIT - self.search_match_count
        first_match, next_start, added = self.add_search_matches(
            start,
            chunk_stop,
            min(SEARCH_BATCH_MAX_MATCHES, remaining),
        )
        self.search_match_count += added
        self.ensure_current_search_match(first_match)

        if self.search_match_count >= SEARCH_HIGHLIGHT_LIMIT:
            self.search_scan_ranges.clear()
            return
        if next_start and self.sql_text.compare(next_start, "<", chunk_stop):
            self.search_scan_ranges.appendleft((next_start, range_stop))
        elif self.sql_text.compare(chunk_stop, "<", range_stop):
            self.search_scan_ranges.appendleft((chunk_stop, range_stop))

        if not self.search_scan_ranges:
            return
        self.search_scan_job = self.after(
            ACTIVE_POLL_MS,
            lambda: self.scan_search_chunk(generation),
        )

    def ensure_current_search_match(self, first_match: str) -> None:
        if not first_match or self.sql_text.tag_ranges("search_current"):
            return
        keyword = self.search_var.get()
        self.sql_text.tag_add("search_current", first_match, f"{first_match}+{len(keyword)}c")
        if self.search_focus_pending:
            self.sql_text.see(first_match)
            self.auto_scroll = self.is_sql_scrolled_to_bottom()
            self.search_focus_pending = False

    def add_search_matches(self, start: str, stop: str, limit: int) -> tuple[str, str, int]:
        keyword = self.search_var.get()
        if not keyword or limit <= 0:
            return "", start, 0

        first_match = ""
        added = 0
        while added < limit:
            match = self.sql_text.search(keyword, start, stopindex=stop, nocase=True)
            if not match:
                return first_match, "", added
            end = f"{match}+{len(keyword)}c"
            self.sql_text.tag_add("search_match", match, end)
            if not first_match:
                first_match = match
            start = end
            added += 1
        return first_match, self.sql_text.index(start), added

    def focus_next_match(self) -> None:
        ranges = self.sql_text.tag_ranges("search_match")
        if not ranges:
            return
        current_ranges = self.sql_text.tag_ranges("search_current")
        current_start = current_ranges[0] if current_ranges else None
        starts = list(ranges[0::2])
        next_match = starts[0]
        if current_start is not None:
            for candidate in starts:
                if self.sql_text.compare(candidate, ">", current_start):
                    next_match = candidate
                    break
        self.sql_text.tag_remove("search_current", "1.0", "end")
        keyword = self.search_var.get()
        self.sql_text.tag_add("search_current", next_match, f"{next_match}+{len(keyword)}c")
        self.sql_text.see(next_match)
        self.auto_scroll = self.is_sql_scrolled_to_bottom()

    def is_wushan_exclude_enabled(self) -> bool:
        return bool(self.exclude_wushan_var.get())

    def validate_digits(self, value: str) -> bool:
        return value == "" or value.isdigit()

    def toggle_theme(self) -> None:
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.apply_theme()
        self.save_config()

    def open_latest_version(self) -> None:
        webbrowser.open(LATEST_VERSION_URL)

    def apply_theme(self) -> None:
        theme = THEMES.get(self.theme_name, THEMES["light"])
        self.configure(bg=theme["bg"])
        self.apply_window_appearance()

        if self.titlebar_separator is not None:
            self.safe_configure(self.titlebar_separator, bg=theme.get("titlebar_separator", theme["border"]))

        for widget in self.theme_widgets:
            if isinstance(widget, tk.Text):
                self.safe_configure(
                    widget,
                    bg=theme["text_bg"],
                    fg=theme["text_fg"],
                    insertbackground=theme["text_fg"],
                    highlightbackground=theme["border"],
                    highlightcolor=theme["border"],
                    selectbackground=theme.get("select_bg", "#cfe8ff"),
                    selectforeground=theme.get("select_fg", theme["text_fg"]),
                    borderwidth=1,
                    relief="solid",
                )
            elif isinstance(widget, ThemedScrollbar):
                widget.set_theme(
                    theme["panel"],
                    theme.get("surface", theme["button_bg"]),
                    theme["button_hover_bg"],
                )
            elif widget in self.entry_widgets:
                self.safe_configure(
                    widget,
                    bg=theme["entry_bg"],
                    fg=theme["entry_fg"],
                    insertbackground=theme["entry_fg"],
                    highlightbackground=theme["border"],
                    highlightcolor=theme.get("active_border", theme["border"]),
                    selectbackground=theme.get("select_bg", "#cfe8ff"),
                    selectforeground=theme.get("select_fg", theme["entry_fg"]),
                    borderwidth=1,
                    relief="solid",
                    highlightthickness=1,
                )
            elif widget in self.checkbutton_widgets:
                self.safe_configure(
                    widget,
                    bg=theme["panel"],
                    fg=theme["fg"],
                    activebackground=theme["panel"],
                    activeforeground=theme["fg"],
                    selectcolor=theme.get("entry_bg", theme["panel"]),
                )
            elif widget in self.button_widgets:
                self.apply_button_style(widget)
            elif isinstance(widget, tk.Frame):
                self.safe_configure(widget, bg=theme["panel"])
            else:
                self.safe_configure(widget, bg=theme["panel"], fg=theme["fg"])

        self.configure_text_tags()
        self.theme_link.configure(fg=theme["link"])
        self.latest_link.configure(fg=theme["link"])
        self.close_output_menu()

    def apply_window_appearance(self, window: tk.Tk | tk.Toplevel | None = None) -> None:
        target = window or self
        if platform.system() == "Windows":
            self.apply_windows_titlebar_theme(target)
            return

        appearances = ("darkAqua", "dark") if self.theme_name == "dark" else ("aqua", "light")
        for appearance in appearances:
            try:
                target.tk.call("::tk::unsupported::MacWindowStyle", "appearance", target._w, appearance)
                return
            except tk.TclError:
                continue

    def apply_windows_titlebar_theme(self, window: tk.Tk | tk.Toplevel) -> None:
        try:
            window.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            value = ctypes.c_int(1 if self.theme_name == "dark" else 0)
            for attribute in (20, 19):
                result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd,
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
                if result == 0:
                    break

            theme = THEMES.get(self.theme_name, THEMES["light"])
            caption_color = self.hex_to_windows_color(theme.get("titlebar_bg", theme["panel"]))
            color_value = ctypes.c_int(caption_color)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd,
                35,
                ctypes.byref(color_value),
                ctypes.sizeof(color_value),
            )
        except Exception:
            return

    @staticmethod
    def hex_to_windows_color(color: str) -> int:
        normalized = color.strip().lstrip("#")
        if len(normalized) != 6:
            return 0
        red = int(normalized[0:2], 16)
        green = int(normalized[2:4], 16)
        blue = int(normalized[4:6], 16)
        return red | (green << 8) | (blue << 16)

    def safe_configure(self, widget: tk.Widget, **options: str | int) -> None:
        for key, value in options.items():
            try:
                widget.configure(**{key: value})
            except tk.TclError:
                pass

    def load_config(self) -> dict[str, object]:
        try:
            with CONFIG_FILE.open("r", encoding="utf-8") as file:
                data = json.load(file)
                if isinstance(data, dict):
                    return data
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    def restore_config(self) -> None:
        self.path_var.set(str(self.config_data.get("log_path", "")))
        saved_count = self.config_data.get("max_log_count", self.config_data.get("max_sql_count", DEFAULT_MAX_LOG_COUNT))
        self.max_log_var.set(str(saved_count or DEFAULT_MAX_LOG_COUNT))
        self.exclude_wushan_var.set(bool(self.config_data.get("exclude_wushan", False)))
        if "geometry" in self.config_data:
            self.geometry(self.last_normal_geometry)
        else:
            self.center_window(DEFAULT_GEOMETRY)
        if bool(self.config_data.get("maximized", False)):
            self.after(100, self.maximize_window)

    def center_window(self, size: str) -> None:
        width_text, height_text = size.split("x", maxsplit=1)
        width = int(width_text)
        height = int(height_text)
        x = max(0, (self.winfo_screenwidth() - width) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def maximize_window(self) -> None:
        try:
            self.state("zoomed")
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def save_config(self) -> None:
        maximized = self.is_maximized()
        data = {
            "log_path": self.path_var.get().strip(),
            "max_log_count": self.max_log_var.get().strip() or DEFAULT_MAX_LOG_COUNT,
            "exclude_wushan": self.exclude_wushan_var.get(),
            "theme": self.theme_name,
            "maximized": maximized,
            "geometry": self.last_normal_geometry if maximized else self.geometry(),
        }
        try:
            with CONFIG_FILE.open("w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
        except OSError:
            pass
        self.config_data = data

    def is_maximized(self) -> bool:
        try:
            if self.state() == "zoomed":
                return True
        except tk.TclError:
            pass
        try:
            return bool(self.attributes("-zoomed"))
        except tk.TclError:
            return False

    def remember_normal_geometry(self, event: tk.Event) -> None:
        if event.widget is self and not self.is_maximized():
            geometry = self.geometry()
            if geometry:
                self.last_normal_geometry = geometry

    def on_close(self) -> None:
        self.save_config()
        self.stop_listening()
        self.destroy()


def main() -> None:
    app = SQLMonitorApp()
    app.mainloop()


if __name__ == "__main__":
    main()
