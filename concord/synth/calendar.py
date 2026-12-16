"""Business-day arithmetic for settlement cycles and bank value dates."""

from collections.abc import Iterable
from datetime import date, timedelta


class BusinessCalendar:
    def __init__(self, holidays: Iterable[date]) -> None:
        self._holidays = frozenset(holidays)

    def is_business_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self._holidays

    def roll_forward(self, day: date) -> date:
        """The day itself if it's a business day, else the next business day."""
        while not self.is_business_day(day):
            day += timedelta(days=1)
        return day

    def add_business_days(self, day: date, n: int) -> date:
        """Move forward `n` business days from `day` (rolling `day` forward first)."""
        day = self.roll_forward(day)
        for _ in range(n):
            day = self.roll_forward(day + timedelta(days=1))
        return day
