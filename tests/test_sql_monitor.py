import queue
import threading
import time
import unittest

from sql_monitor import (
    BoundedTextBuilder,
    ConsoleOutputBuffer,
    MAX_TEXT_LINE_CHARS,
    SqlLogParser,
    mouse_wheel_scroll_units,
    unwrap_console_copy,
)


def render_plain_event(event: tuple[str, str]):
    _event_type, text = event
    builder = BoundedTextBuilder()
    builder.append(text, "sql_string")
    return builder.finish_record()


class ConsoleOutputBufferTest(unittest.TestCase):
    def test_formats_a_batch_and_retains_record_boundaries(self) -> None:
        buffer = ConsoleOutputBuffer()

        batch = buffer.prepare([("sql", "one"), ("direct", "two")], 10, render_plain_event)

        self.assertEqual(0, batch.trim_existing_records)
        self.assertEqual(0, batch.trim_existing_lines)
        self.assertEqual(2, batch.displayed_records)
        self.assertEqual(4, batch.displayed_lines)
        self.assertEqual(2, buffer.total_records)

    def test_discards_superseded_incoming_records_before_rendering(self) -> None:
        buffer = ConsoleOutputBuffer()

        batch = buffer.prepare(
            [("sql", f"SQL {index}") for index in range(10_000)],
            100,
            render_plain_event,
        )

        rendered = "".join(segment.text for segment in batch.segments)
        self.assertEqual(100, batch.displayed_records)
        self.assertTrue(rendered.startswith("SQL 9900\n\n"))
        self.assertTrue(rendered.endswith("SQL 9999\n\n"))

    def test_trims_existing_long_record_by_known_line_span(self) -> None:
        buffer = ConsoleOutputBuffer()
        long_text = "x" * (MAX_TEXT_LINE_CHARS * 2)
        first = buffer.prepare([("sql", long_text), ("sql", "two")], 2, render_plain_event)

        batch = buffer.prepare([("sql", "three")], 2, render_plain_event)

        self.assertEqual(1, batch.trim_existing_records)
        self.assertEqual(first.displayed_lines - 2, batch.trim_existing_lines)
        self.assertEqual(2, batch.displayed_records)

    def test_reset_restarts_counts(self) -> None:
        buffer = ConsoleOutputBuffer()
        buffer.prepare([("sql", "one")], 10, render_plain_event)

        buffer.reset()

        self.assertEqual(0, buffer.total_records)
        self.assertEqual(0, buffer.displayed_records)
        self.assertEqual(0, buffer.displayed_lines)


class BoundedTextBuilderTest(unittest.TestCase):
    def test_long_record_uses_bounded_lines_and_copies_losslessly(self) -> None:
        text = "SELECT '" + ("x" * (MAX_TEXT_LINE_CHARS * 2)) + "';"
        builder = BoundedTextBuilder()
        builder.append("SELECT ", "sql_keyword")
        builder.append(text.removeprefix("SELECT "), "sql_string")

        rendered = builder.finish_record()
        content = "".join(segment.text for segment in rendered.segments)

        self.assertGreater(rendered.line_span, 2)
        self.assertTrue(all(len(line) <= MAX_TEXT_LINE_CHARS for line in content.splitlines()))
        self.assertEqual(text + "\n\n", unwrap_console_copy(content))
        self.assertIn("sql_keyword", {tag for segment in rendered.segments for tag in segment.tags})


class QueueBackpressureTest(unittest.TestCase):
    def test_full_event_queue_waits_instead_of_dropping_sql(self) -> None:
        event_queue: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=1)
        event_queue.put(("sql", "already queued"))
        parser = SqlLogParser(event_queue)
        producer = threading.Thread(
            target=parser.emit_sql,
            args=("2026-07-19 09:00:00", "SELECT 1"),
            daemon=True,
        )

        producer.start()
        time.sleep(0.02)
        self.assertTrue(producer.is_alive())

        self.assertEqual(("sql", "already queued"), event_queue.get_nowait())
        event_queue.task_done()
        producer.join(timeout=1)

        self.assertFalse(producer.is_alive())
        self.assertEqual(("sql", "2026-07-19 09:00:00 SELECT 1;"), event_queue.get_nowait())


class CrossPlatformInputTest(unittest.TestCase):
    def test_normalizes_windows_macos_and_x11_wheel_events(self) -> None:
        self.assertEqual(-2, mouse_wheel_scroll_units(120))
        self.assertEqual(4, mouse_wheel_scroll_units(-240))
        self.assertEqual(-2, mouse_wheel_scroll_units(1))
        self.assertEqual(-2, mouse_wheel_scroll_units(0, 4))
        self.assertEqual(2, mouse_wheel_scroll_units(0, 5))


if __name__ == "__main__":
    unittest.main()
