"""Deadlines without the database: working days, submission windows of forms
and the processing deadline of a request.

* Submission windows: some forms are accepted only in the periods of the
  academic calendar (FX, appeals, course withdrawal ...). A form lists them as
  [{"label": ..., "opens": "YYYY-MM-DD", "closes": "YYYY-MM-DD"}] (both days included).
* Processing deadline: the office answers a request within PROCESSING_DAYS
  working days (7 for dean's office, admission and exchange forms). While the
  office waits for the student (needs_info) its clock stops and the student has
  REPLY_DAYS working days to answer; after the answer the office has
  AFTER_REPLY_DAYS working days.

All dates are local dates of the university (Asia/Almaty).
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from l10n import _, ngettext

TIMEZONE = ZoneInfo("Asia/Almaty")

PROCESSING_DAYS = 5      # default: the office answers within 5 working days
REPLY_DAYS = 5           # the student answers a needs_info request within 5 working days
AFTER_REPLY_DAYS = 3     # the office continues within 3 working days after the answer
FORWARD_MIN_DAYS = 3     # an office that receives a forwarded request has at least 3 working days
SOON_WORKING_DAYS = 1    # "due soon": today or the next working day
CLOSING_SOON_DAYS = 3    # a submission window that closes within 3 days is highlighted

# Public holidays of Kazakhstan. A holiday that falls on a weekend moves to the next working day
# (except the religious ones). SAMPLE DATA: check every year against the government decree
# (extra moved days off and the date of Kurban ait are not included).
FIXED_HOLIDAYS = ("01-01", "01-02", "03-08", "03-21", "03-22", "03-23", "05-01", "05-07", "05-09", "07-06",
                  "08-30", "10-25", "12-16")
RELIGIOUS_HOLIDAYS = ("01-07",)   # Orthodox Christmas: not moved


def _holidays(years):
    days = set()
    for year in years:
        days.update(date.fromisoformat(f"{year}-{md}") for md in RELIGIOUS_HOLIDAYS)
        fixed = sorted(date.fromisoformat(f"{year}-{md}") for md in FIXED_HOLIDAYS)
        days.update(fixed)
        for day in fixed:
            if day.weekday() >= 5:          # moved to the next day that is neither weekend nor holiday
                moved = day + timedelta(days=1)
                while moved.weekday() >= 5 or moved in days:
                    moved += timedelta(days=1)
                days.add(moved)
    return frozenset(days)


HOLIDAYS = _holidays(range(2025, 2031))


FIXED_TODAY = None   # tests set a date here (monkeypatch) to freeze "today"


def today():
    """Today in the university's time zone."""
    return FIXED_TODAY or datetime.now(TIMEZONE).date()


def local_date(moment):
    """The local date of a timestamp (aware datetimes are converted to Asia/Almaty)."""
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return (moment.astimezone(TIMEZONE) if moment.tzinfo else moment).date()
    return moment


def is_working_day(day):
    return day.weekday() < 5 and day not in HOLIDAYS


def add_working_days(start, days):
    """The date `days` working days after `start` (start itself is not counted)."""
    day = start
    left = days
    while left > 0:
        day += timedelta(days=1)
        if is_working_day(day):
            left -= 1
    return day


def working_days_between(start, end):
    """Working days after `start` up to and including `end` (negative when end is in the past)."""
    if end == start:
        return 0
    sign = 1 if end > start else -1
    lo, hi = (start, end) if sign > 0 else (end, start)
    count = sum(1 for i in range(1, (hi - lo).days + 1) if is_working_day(lo + timedelta(days=i)))
    return sign * count


def fmt(day):
    return day.strftime("%d.%m.%Y") if day else ""


# ---------------------------------------------------------------------------
# Submission windows of a form
# ---------------------------------------------------------------------------
def parse_windows(windows):
    out = []
    for w in windows or []:
        opens, closes = date.fromisoformat(w["opens"]), date.fromisoformat(w["closes"])
        if closes < opens:
            raise ValueError(f"window {w.get('label')!r} closes before it opens")
        out.append({"label": w.get("label") or "", "opens": opens, "closes": closes})
    return sorted(out, key=lambda w: w["opens"])


def window_state(windows, on=None):
    """Where a form stands today: None (no windows: always accepted) or
    {"state": "open" | "upcoming" | "closed", "label", "opens", "closes", "days_left",
     "closing_soon", "text"} — dates as ISO strings, text for the card."""
    items = parse_windows(windows)
    if not items:
        return None
    on = on or today()
    current = next((w for w in items if w["opens"] <= on <= w["closes"]), None)
    if current:
        left = (current["closes"] - on).days
        if left == 0:
            text = _("Open: %(period)s, until %(date)s (closes today).", period=_(current["label"]),
                     date=fmt(current["closes"]))
        elif left == 1:
            text = _("Open: %(period)s, until %(date)s (closes tomorrow).", period=_(current["label"]),
                     date=fmt(current["closes"]))
        else:
            text = ngettext("Open: %(period)s, until %(date)s (closes in %(num)d day).",
                            "Open: %(period)s, until %(date)s (closes in %(num)d days).", left,
                            period=_(current["label"]), date=fmt(current["closes"]))
        return _state("open", current, left, left <= CLOSING_SOON_DAYS, text)
    upcoming = next((w for w in items if w["opens"] > on), None)
    if upcoming:
        return _state("upcoming", upcoming, None, False,
                      _("Not open yet: %(period)s, %(opens)s – %(closes)s.", period=_(upcoming["label"]),
                        opens=fmt(upcoming["opens"]), closes=fmt(upcoming["closes"])))
    last = items[-1]
    return _state("closed", last, None, False,
                  _("Closed: the last period (%(period)s) ended on %(date)s. Dates of the next academic year are "
                    "not published yet.", period=_(last["label"]), date=fmt(last["closes"])))


def _state(state, window, days_left, soon, text):
    return {"state": state, "label": window["label"], "opens": window["opens"].isoformat(),
            "closes": window["closes"].isoformat(), "days_left": days_left, "closing_soon": soon, "text": text}


def closed_message(title, state):
    """Why a form cannot be submitted now."""
    return _("%(form)s is accepted only in the periods of the academic calendar.", form=_(title)) + " " + state["text"]


# ---------------------------------------------------------------------------
# Processing deadline of a request
# ---------------------------------------------------------------------------
def due_info(due, on=None):
    """{"date", "date_text", "days_left" (working days), "overdue", "soon", "text"} or None."""
    if due is None:
        return None
    on = on or today()
    left = working_days_between(on, due)
    overdue = due < on
    soon = not overdue and left <= SOON_WORKING_DAYS
    if overdue:
        late = -left if left < 0 else 1
        text = ngettext("Overdue by %(num)d working day (due %(date)s)", "Overdue by %(num)d working days (due %(date)s)",
                        late, date=fmt(due))
    elif due == on:
        text = _("Due today (%(date)s)", date=fmt(due))
    else:
        text = ngettext("Due %(date)s · %(num)d working day left", "Due %(date)s · %(num)d working days left", left,
                        date=fmt(due))
    return {"date": due.isoformat(), "date_text": fmt(due), "days_left": left, "overdue": overdue, "soon": soon,
            "text": text}
