#!/usr/bin/env python3
"""Exercise the real Tk console with a 50 MiB, 10,000-record burst."""

from __future__ import annotations

import argparse
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sql_monitor import (
    EVENT_QUEUE_SIZE,
    SEARCH_HIGHLIGHT_LIMIT,
    SQLMonitorApp,
    unwrap_console_copy,
)


HEARTBEAT_MS = 10
TIMEOUT_SECONDS = 30
MAX_HEARTBEAT_GAP_SECONDS = 0.1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", type=int, default=10_000)
    parser.add_argument("--mebibytes", type=int, default=50)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--search", default="SELECT")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    requested_characters = args.mebibytes * 1024 * 1024
    payload_size = max(1, (requested_characters + args.records - 1) // args.records)
    payload = "x" * payload_size

    app = SQLMonitorApp()
    limit = args.limit if args.limit is not None else args.records
    app.max_log_var.set(str(limit))
    app.attributes("-alpha", 0.01)
    app.update()

    event_queue: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=EVENT_QUEUE_SIZE)
    app.event_queue = event_queue
    producer_done = threading.Event()

    def produce() -> None:
        for index in range(1, args.records + 1):
            sql = f"SELECT '{payload}' /* record {index} */;"
            event_queue.put(("sql", sql))
        producer_done.set()

    heartbeat_gaps: list[float] = []
    search_probe: dict[str, float | bool] = {}
    interaction_probe: dict[str, float | bool] = {}
    last_heartbeat = time.perf_counter()
    start = last_heartbeat
    timed_out = False

    def heartbeat() -> None:
        nonlocal last_heartbeat
        now = time.perf_counter()
        heartbeat_gaps.append(now - last_heartbeat)
        last_heartbeat = now
        if (
            search_probe.get("started")
            and "completed_at" not in search_probe
            and app.search_scan_job is None
            and app.search_refresh_job is None
            and not app.search_scan_ranges
        ):
            search_probe["completed_at"] = now
        app.after(HEARTBEAT_MS, heartbeat)

    def check_complete() -> None:
        if (
            producer_done.is_set()
            and event_queue.empty()
            and app.output_buffer.total_records == args.records
            and app.search_scan_job is None
            and app.search_refresh_job is None
            and interaction_probe.get("executed")
        ):
            app.after_idle(app.quit)
            return
        app.after(5, check_complete)

    def run_search_probe() -> None:
        probe_start = time.perf_counter()
        search_probe["started_at"] = probe_start
        app.search_var.set(args.search)
        search_probe["started"] = True
        search_probe["lateness"] = probe_start - (start + 0.1)

    def run_interaction_probe() -> None:
        probe_start = time.perf_counter()
        app.auto_scroll = False
        app.sql_text.yview_moveto(0.5)
        visible_start = app.sql_text.index("@0,0")
        selection_end = app.sql_text.index(f"{visible_start}+20c")
        app.sql_text.tag_add("sel", visible_start, selection_end)
        app.sql_text.xview_moveto(0.25)
        interaction_probe["duration"] = time.perf_counter() - probe_start
        interaction_probe["executed"] = True

    def timeout() -> None:
        nonlocal timed_out
        timed_out = True
        app.quit()

    producer = threading.Thread(target=produce, daemon=True)
    producer.start()
    app.after(HEARTBEAT_MS, heartbeat)
    app.after(100, run_search_probe)
    app.after(500, run_interaction_probe)
    app.after(5, check_complete)
    app.after(TIMEOUT_SECONDS * 1000, timeout)
    app.mainloop()
    elapsed = time.perf_counter() - start

    rendered_characters = int(app.sql_text.count("1.0", "end-1c", "chars")[0])
    rendered_lines = int(app.sql_text.index("end-1c").split(".", maxsplit=1)[0])
    first_end_line = app.output_buffer.first_record_line_span + 1
    first_record = unwrap_console_copy(app.sql_text.get("1.0", f"{first_end_line}.0"))
    last_start_line = app.output_buffer.displayed_lines - app.output_buffer.last_record_line_span + 1
    last_record = unwrap_console_copy(app.sql_text.get(f"{last_start_line}.0", "end-1c"))
    max_heartbeat_gap = max(heartbeat_gaps, default=elapsed)
    search_probe["result"] = bool(app.sql_text.tag_ranges("search_match"))
    search_duration = float(search_probe.get("completed_at", time.perf_counter())) - float(
        search_probe.get("started_at", start)
    )
    app.destroy()

    summary = (
        f"records={args.records} displayed={app.output_buffer.displayed_records} "
        f"characters={rendered_characters} elapsed={elapsed:.3f}s "
        f"max_heartbeat_gap={max_heartbeat_gap * 1000:.1f}ms "
        f"search_lateness={float(search_probe.get('lateness', 0.0)) * 1000:.1f}ms "
        f"search_duration={search_duration * 1000:.1f}ms "
        f"highlighted={app.search_match_count} "
        f"interaction_duration={float(interaction_probe.get('duration', 0.0)) * 1000:.1f}ms"
    )
    print(summary)

    if timed_out:
        raise SystemExit(f"benchmark timed out after {TIMEOUT_SECONDS}s")
    if f"record {args.records}" not in last_record:
        raise SystemExit("final record was not rendered")
    if not search_probe.get("result"):
        raise SystemExit("search probe did not run successfully during output")
    if not interaction_probe.get("executed"):
        raise SystemExit("scroll and selection probe did not execute during output")
    if float(interaction_probe.get("duration", 0.0)) > MAX_HEARTBEAT_GAP_SECONDS:
        raise SystemExit("scroll and selection operation exceeded the UI responsiveness limit")
    if app.search_match_count > SEARCH_HIGHLIGHT_LIMIT:
        raise SystemExit("search highlight limit was exceeded")
    if max_heartbeat_gap > MAX_HEARTBEAT_GAP_SECONDS:
        raise SystemExit(
            f"UI heartbeat stalled for {max_heartbeat_gap * 1000:.1f}ms "
            f"(limit {MAX_HEARTBEAT_GAP_SECONDS * 1000:.0f}ms)"
        )
    if app.output_buffer.displayed_records != min(args.records, max(1, limit)):
        raise SystemExit("displayed record count does not match the configured limit")
    expected_first_record = args.records - app.output_buffer.displayed_records + 1
    if f"record {expected_first_record}" not in first_record:
        raise SystemExit("oldest retained record does not match the cyclic limit")
    if rendered_lines != app.output_buffer.displayed_lines + 1:
        raise SystemExit("rendered text record boundaries are inconsistent")
    if limit >= args.records and rendered_characters < requested_characters:
        raise SystemExit("rendered text did not reach the requested size")

if __name__ == "__main__":
    main()
