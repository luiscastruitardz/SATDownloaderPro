"""Pruebas de qué pide la descarga programada cada día."""

from __future__ import annotations

import unittest
from datetime import date, datetime

from models.enums import DownloadDirection, RequestType
from sat.schedule import ScheduleSettings, plan, previous_month

RFC = "CLA240930JS9"


def periods(items):
    return [(p.parameters.start, p.parameters.end) for p in items]


class PlanTests(unittest.TestCase):
    def test_daily_last_three_days_until_yesterday(self):
        items = plan(ScheduleSettings(rfc=RFC), date(2026, 12, 3))

        self.assertEqual(
            periods(items),
            [(datetime(2026, 11, 30), datetime(2026, 12, 2, 23, 59, 59))],
        )
        parameters = items[0].parameters
        self.assertEqual(parameters.direction, DownloadDirection.RECEIVED)
        self.assertEqual(parameters.request_type, RequestType.XML)

    def test_monthly_sweep_from_day_five(self):
        items = plan(ScheduleSettings(rfc=RFC), date(2026, 12, 5))

        self.assertEqual(len(items), 2)
        self.assertEqual(
            periods(items)[1],
            (datetime(2026, 11, 1), datetime(2026, 11, 30, 23, 59, 59)),
        )
        self.assertIn("mensual", items[1].reason)

    def test_january_sweeps_december(self):
        self.assertEqual(
            previous_month(date(2027, 1, 9)), (date(2026, 12, 1), date(2026, 12, 31))
        )

    def test_missed_days_are_covered(self):
        # La última diaria cubrió hasta el 1/12; la computadora estuvo apagada.
        items = plan(
            ScheduleSettings(rfc=RFC),
            date(2026, 12, 10),
            {("RECIBIDOS", "XML"): datetime(2026, 12, 1, 23, 59, 59)},
        )
        self.assertEqual(periods(items)[0][0], datetime(2026, 12, 2))

    def test_gap_is_capped(self):
        items = plan(
            ScheduleSettings(rfc=RFC),
            date(2026, 12, 3),
            {("RECIBIDOS", "XML"): datetime(2026, 6, 1, 23, 59, 59)},
        )
        self.assertEqual(periods(items)[0][0], datetime(2026, 11, 2))

    def test_settings_round_trip_and_validation(self):
        settings = ScheduleSettings(rfc=RFC, hour="07:30", lookback_days=5)
        self.assertEqual(ScheduleSettings.from_dict(settings.to_dict()), settings)

        with self.assertRaises(ValueError):
            ScheduleSettings(rfc=RFC, hour="25:00").validate()
        with self.assertRaises(ValueError):
            ScheduleSettings(rfc=RFC, sweep_day=31).validate()


if __name__ == "__main__":
    unittest.main()
