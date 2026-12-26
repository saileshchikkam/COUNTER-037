"""Clock and sequence guards for the synthetic mobile numbering authority."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from counter.domain import require
from counter.numbering import year_for_date

# Asia/Kolkata has used UTC+05:30 throughout the supported 2000–2099 invoice dates.
# Windows' pinned Python lacks IANA data. Android uses ZoneId.of("Asia/Kolkata").
BUSINESS_ZONE = timezone(timedelta(hours=5, minutes=30), 'Asia/Kolkata')
CLOCK_TOLERANCE_MS = 2_000


@dataclass(frozen=True)
class ClockSample:
    instant: datetime
    elapsed_ms: int
    boot_id: str

    def normalized(self):
        require(self.instant.tzinfo is not None and self.instant.utcoffset() is not None
                and type(self.elapsed_ms) is int and self.elapsed_ms >= 0
                and isinstance(self.boot_id, str) and 0 < len(self.boot_id) <= 128,
                'Trusted clock sample is unavailable.')
        return self.instant.astimezone(timezone.utc)


def fiscal_identity(invoice_date, instant):
    label = year_for_date(invoice_date)
    day = date.fromisoformat(invoice_date)
    require(day == instant.astimezone(BUSINESS_ZONE).date(),
            'Invoice date must match the current Asia/Kolkata business date.')
    return day.year - (day.month < 4), label


def validate_clock(db, sample):
    instant = sample.normalized()
    saved = db.execute('SELECT issued_utc,elapsed_ms,boot_id FROM authority_clock WHERE id=1').fetchone()
    if saved:
        previous, elapsed, boot_id = saved
        delta = timedelta(milliseconds=sample.elapsed_ms - elapsed)
        wall = instant - datetime.fromisoformat(previous)
        require(boot_id == sample.boot_id and delta >= timedelta(0) and wall >= timedelta(0)
                and abs(wall - delta) <= timedelta(milliseconds=CLOCK_TOLERANCE_MS),
                'Authority clock moved unexpectedly or the device rebooted. Reconcile before issuing.')
    return instant


def advance_year(db, year_start):
    latest = db.execute('SELECT MAX(year_start) FROM year_sequences').fetchone()[0]
    require(latest is None or year_start >= latest, 'The requested financial year is closed.')
    following = db.execute('''INSERT INTO year_sequences(year_start,next_ordinal) VALUES(?,2)
                          ON CONFLICT(year_start) DO UPDATE SET next_ordinal=next_ordinal+1
                          RETURNING next_ordinal''', (year_start,)).fetchone()[0]
    return following - 1
