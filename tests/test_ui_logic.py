"""Cálculos de las pantallas que no dependen de Qt."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from models.enums import DownloadDirection, RequestType
from ui import logic


class PeriodTests(unittest.TestCase):
    def test_presets_end_yesterday_and_previous_month_is_complete(self):
        periods = logic.presets(date(2026, 12, 15))

        self.assertEqual(periods["Ayer"], (date(2026, 12, 14), date(2026, 12, 14)))
        self.assertEqual(periods["Este mes"], (date(2026, 12, 1), date(2026, 12, 14)))
        self.assertEqual(periods["Mes anterior"], (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(periods["Últimos 7 días"], (date(2026, 12, 8), date(2026, 12, 14)))

    def test_today_is_requested_up_to_the_time_of_the_request(self):
        now = datetime(2026, 12, 15, 11, 42, 37)
        self.assertEqual(logic.presets(now.date())["Hoy"], (now.date(), now.date()))

        requests = logic.build_requests(
            "CLA240930JS9", date(2026, 12, 15), date(2026, 12, 15),
            [DownloadDirection.RECEIVED], RequestType.XML, now=now,
        )

        self.assertEqual(requests[0].start, datetime(2026, 12, 15, 0, 0, 0))
        self.assertEqual(requests[0].end, datetime(2026, 12, 15, 11, 42, 37))

    def test_filters_go_into_the_request_and_survive_a_retry(self):
        from models.enums import DocumentType
        from sat.download_flow import _filters

        request = logic.build_requests(
            "CLA240930JS9", date(2026, 12, 1), date(2026, 12, 10),
            [DownloadDirection.RECEIVED], RequestType.XML,
            now=datetime(2026, 12, 15), document_type=DocumentType.PAGO, counterpart="EKU9003173C9",
        )[0]
        self.assertEqual(request.document_type, DocumentType.PAGO)
        self.assertEqual(request.counterparts, ["EKU9003173C9"])

        self.assertEqual(
            logic.saved_filters(_filters(request)), (DocumentType.PAGO, ["EKU9003173C9"])
        )
        self.assertEqual(logic.saved_filters("Estado Todos"), (None, []))

    def test_past_days_still_end_at_midnight(self):
        now = datetime(2026, 12, 15, 11, 42)
        self.assertEqual(logic.period_end(date(2026, 12, 14), now), datetime(2026, 12, 14, 23, 59, 59))

    def test_nothing_to_request_at_the_very_start_of_today(self):
        now = datetime(2026, 12, 15, 0, 0, 0, 400)
        requests = logic.build_requests(
            "CLA240930JS9", date(2026, 12, 15), date(2026, 12, 15),
            [DownloadDirection.RECEIVED], RequestType.XML, now=now,
        )
        self.assertEqual(requests, [])

    def test_first_of_month_this_month_is_yesterday(self):
        periods = logic.presets(date(2026, 3, 1))
        self.assertEqual(periods["Este mes"], (date(2026, 2, 28), date(2026, 2, 28)))
        self.assertEqual(periods["Mes anterior"], (date(2026, 2, 1), date(2026, 2, 28)))

    def test_long_period_is_split_by_calendar_month(self):
        pieces = logic.split_by_month(date(2026, 10, 20), date(2026, 12, 3))

        self.assertEqual(
            pieces,
            [
                (date(2026, 10, 20), date(2026, 10, 31)),
                (date(2026, 11, 1), date(2026, 11, 30)),
                (date(2026, 12, 1), date(2026, 12, 3)),
            ],
        )

    def test_split_rejects_reversed_period(self):
        with self.assertRaises(ValueError):
            logic.split_by_month(date(2026, 12, 3), date(2026, 12, 1))

    def test_build_requests_covers_whole_days_for_each_side(self):
        requests = logic.build_requests(
            "CLA240930JS9",
            date(2026, 11, 20),
            date(2026, 12, 5),
            [DownloadDirection.RECEIVED, DownloadDirection.ISSUED],
            RequestType.XML,
        )

        self.assertEqual(len(requests), 4)
        first = requests[0]
        self.assertEqual(first.direction, DownloadDirection.RECEIVED)
        self.assertEqual(first.start, datetime(2026, 11, 20, 0, 0, 0))
        self.assertEqual(first.end, datetime(2026, 11, 30, 23, 59, 59))
        self.assertEqual(requests[-1].direction, DownloadDirection.ISSUED)
        self.assertEqual(requests[-1].end, datetime(2026, 12, 5, 23, 59, 59))

    def test_retry_is_one_second_shorter_so_sat_takes_it_as_new(self):
        stored = SimpleNamespace(
            rfc="CLA240930JS9",
            start_at=datetime(2026, 11, 1),
            end_at=datetime(2026, 11, 30, 23, 59, 59),
            direction=DownloadDirection.RECEIVED,
            request_type=RequestType.XML,
        )

        again = logic.retry_parameters(stored)

        self.assertEqual(again.end, datetime(2026, 11, 30, 23, 59, 58))
        self.assertEqual(again.start, stored.start_at)


class CoverageTests(unittest.TestCase):
    def test_year_months_and_years(self):
        import tempfile
        self.assertEqual(logic.year_months(2025)[0], "2025-01")
        self.assertEqual(logic.year_months(2025)[-1], "2025-12")
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / "Recibidos" / "AAA010101AAA" / "2024-05").mkdir(parents=True)
            (base / "Emitidos" / "AAA010101AAA" / "2025-01").mkdir(parents=True)
            (base / "Emitidos" / "AAA010101AAA" / "Sin clasificar").mkdir(parents=True)
            self.assertEqual(logic.coverage_years(base, "AAA010101AAA", date(2026, 12, 16)), [2026, 2025, 2024])

    def test_last_months_ends_in_current_month(self):
        months = logic.last_months(date(2026, 2, 10), 4)
        self.assertEqual(months, ["2025-11", "2025-12", "2026-01", "2026-02"])

    def test_counts_real_xml_and_skips_small_marker_files(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            month = base / "Recibidos" / "CLA240930JS9" / "2026-11"
            month.mkdir(parents=True)
            (month / "a.xml").write_bytes(b"<x>" + b" " * 2000 + b"</x>")
            (month / "B.XML").write_bytes(b"<x>" + b" " * 2000 + b"</x>")
            (month / "marca.xml").write_bytes(b"8|UUID|9|RFC")  # archivo de DM4
            (month / "otro.txt").write_bytes(b" " * 2000)

            counts = logic.coverage(base, "CLA240930JS9", ["2026-10", "2026-11"])

        self.assertEqual(counts[("Recibidos", "2026-11")], 2)
        self.assertEqual(counts[("Recibidos", "2026-10")], 0)
        self.assertEqual(counts[("Emitidos", "2026-11")], 0)


class TextTests(unittest.TestCase):
    def test_relative_day(self):
        now = datetime(2026, 12, 15, 10, 0)
        self.assertEqual(logic.relative_day(datetime(2026, 12, 15, 9, 26), now), "hoy 09:26")
        self.assertEqual(logic.relative_day(datetime(2026, 12, 16, 9, 0), now), "mañana 09:00")
        self.assertEqual(logic.relative_day(datetime(2026, 12, 14, 9, 0), now), "ayer 09:00")
        self.assertEqual(logic.relative_day(datetime(2026, 12, 1, 9, 0), now), "01/12/2026 09:00")

    def test_month_label(self):
        self.assertEqual(logic.month_label("2026-11"), "nov 26")
        self.assertEqual(logic.month_label("2026-11", long=True), "noviembre 2026")


if __name__ == "__main__":
    unittest.main()
