"""Pruebas de qué pide la descarga programada cada día."""

from __future__ import annotations

import unittest
from datetime import date, datetime

from models.enums import DownloadDirection, RequestType
from sat.schedule import ScheduleSettings, next_run_day, plan, previous_month

RFC = "CLA240930JS9"


def periods(items):
    return [(p.parameters.start, p.parameters.end) for p in items]


class PlanTests(unittest.TestCase):
    def test_daily_last_three_days_until_yesterday(self):
        items = plan(ScheduleSettings(rfcs=[RFC]), RFC, date(2026, 12, 3))

        self.assertEqual(
            periods(items),
            [(datetime(2026, 11, 30), datetime(2026, 12, 2, 23, 59, 59))],
        )
        parameters = items[0].parameters
        self.assertEqual(parameters.direction, DownloadDirection.RECEIVED)
        self.assertEqual(parameters.request_type, RequestType.XML)

    def test_monday_looks_one_more_day_back_because_sunday_does_not_run(self):
        settings = ScheduleSettings(rfcs=[RFC], lookback_days=2)
        days = {day: periods(plan(settings, RFC, date(2026, 12, day)))[0][0].day for day in (19, 21, 22)}
        self.assertEqual(days, {19: 17, 21: 18, 22: 20})

    def test_next_run_day_skips_sunday(self):
        self.assertEqual(next_run_day(date(2026, 12, 18)), date(2026, 12, 19))
        self.assertEqual(next_run_day(date(2026, 12, 19)), date(2026, 12, 21))
        self.assertEqual(next_run_day(date(2026, 12, 20)), date(2026, 12, 21))

    def test_monthly_sweep_from_day_five(self):
        items = plan(ScheduleSettings(rfcs=[RFC]), RFC, date(2026, 12, 5))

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
            ScheduleSettings(rfcs=[RFC]),
            RFC,
            date(2026, 12, 10),
            {("RECIBIDOS", "XML"): datetime(2026, 12, 1, 23, 59, 59)},
        )
        self.assertEqual(periods(items)[0][0], datetime(2026, 12, 2))

    def test_gap_is_capped(self):
        items = plan(
            ScheduleSettings(rfcs=[RFC]),
            RFC,
            date(2026, 12, 3),
            {("RECIBIDOS", "XML"): datetime(2026, 6, 1, 23, 59, 59)},
        )
        self.assertEqual(periods(items)[0][0], datetime(2026, 11, 2))

    def test_settings_round_trip_and_validation(self):
        settings = ScheduleSettings(rfcs=[RFC], hour="07:30", lookback_days=5)
        self.assertEqual(ScheduleSettings.from_dict(settings.to_dict()), settings)

        with self.assertRaises(ValueError):
            ScheduleSettings(rfcs=[RFC], hour="25:00").validate()
        with self.assertRaises(ValueError):
            ScheduleSettings(rfcs=[RFC], sweep_day=31).validate()
        with self.assertRaises(ValueError):
            ScheduleSettings(rfcs=[]).validate()

    def test_old_config_with_one_company_still_reads(self):
        old = {"rfc": RFC, "hora": "09:00", "dias_atras": 3, "dia_repaso": 5, "tipos": ["RECIBIDOS:XML"]}
        self.assertEqual(ScheduleSettings.from_dict(old).rfcs, [RFC])

    def test_each_company_gets_its_own_requests(self):
        settings = ScheduleSettings(rfcs=[RFC, "CIG170717P5A"])
        other = plan(settings, "CIG170717P5A", date(2026, 12, 3))
        self.assertTrue(all(item.parameters.rfc == "CIG170717P5A" for item in other))


if __name__ == "__main__":
    unittest.main()
