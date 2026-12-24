"""The calendar and mail, read from this Mac's own stores."""
import glob
import re
import sqlite3
import urllib.parse
from datetime import datetime, timedelta

from constants.live.LiveConstants import HOME

APPLE_EPOCH = 978307200          # Core Data's 2001-01-01, which both stores count from
CAL_DB = HOME / "Library" / "Group Containers" / "group.com.apple.calendar" / "Calendar.sqlitedb"
ACCOUNTS_DB = HOME / "Library" / "Accounts" / "Accounts4.sqlite"
# Calendars that hold guesses rather than the owner's plans, and the reminders' own list.
SKIP_CALENDARS = {"Found in Mail", "Found in Natural Language", "DEFAULT_TASK_CALENDAR_NAME"}
CANCELED, DECLINED = 3, 3        # EKEventStatusCanceled, EKParticipantStatusDeclined


def _iso(t) -> str:
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


def _ro(path):
    """A read-only connection that still sees what the app has in its write-ahead log."""
    return sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=2)


CAL_SQL = """
SELECT o.event_id, o.occurrence_date, o.occurrence_end_date, i.start_date, i.end_date,
       i.summary, i.all_day, c.title, COALESCE(l.title, ''), COALESCE(i.status, 0),
       COALESCE((SELECT p.status FROM Participant p WHERE p.ROWID = i.self_attendee_id), 0)
FROM OccurrenceCache o
JOIN CalendarItem i ON i.ROWID = o.event_id
JOIN Calendar c ON c.ROWID = o.calendar_id
LEFT JOIN Location l ON l.ROWID = i.location_id
WHERE o.occurrence_date < ? AND COALESCE(o.occurrence_end_date, o.occurrence_date) > ?
  AND i.entity_type = 2 AND COALESCE(i.hidden, 0) = 0
"""


def calendar(now) -> dict:
    """The events that haven't ended yet and start within the next 36 hours, or by the end of
    tomorrow if that is later, so "tomorrow" is always whole."""
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    until = max(now + 36 * 3600, (midnight + timedelta(days=2)).timestamp())
    con = _ro(CAL_DB)
    try:
        rows = con.execute(CAL_SQL, (until - APPLE_EPOCH, now - APPLE_EPOCH)).fetchall()
    finally:
        con.close()
    seen, events = set(), []
    for (eid, occ, occ_end, start0, end0, title, all_day, cal, where, status, mine) in rows:
        # A multi-day event has a cache row for each day it covers; it is one event.
        if (eid, occ) in seen or cal in SKIP_CALENDARS or status == CANCELED or mine == DECLINED:
            continue
        seen.add((eid, occ))
        start = occ + APPLE_EPOCH
        end = (occ_end + APPLE_EPOCH) if occ_end is not None else start + max(0, (end0 or 0) - (start0 or 0))
        events.append({"title": (title or "").strip() or "(no title)", "start": _iso(start), "end": _iso(end),
                       "all_day": bool(all_day), "calendar": cal or "", "location": " ".join((where or "").split())[:80]})
    events.sort(key=lambda e: (e["start"], not e["all_day"]))
    return {"at": now, "events": events[:60]}


def _mail_db():
    """The newest version of Apple Mail's envelope index (~/Library/Mail/V<n>)."""
    found = glob.glob(str(HOME / "Library" / "Mail" / "V*" / "MailData" / "Envelope Index"))
    found.sort(key=lambda p: int(re.search(r"/V(\d+)/", p).group(1)) if re.search(r"/V(\d+)/", p) else 0)
    if not found:
        raise FileNotFoundError("no Apple Mail envelope index")
    return found[-1]


def _account_names(uuids) -> list:
    """What each mail account is called (an iCloud account's IMAP part is named for iCloud)."""
    if not uuids:
        return []
    try:
        con = _ro(ACCOUNTS_DB)
        try:
            q = ("SELECT COALESCE(p.ZACCOUNTDESCRIPTION, a.ZACCOUNTDESCRIPTION, a.ZUSERNAME) FROM ZACCOUNT a "
                 "LEFT JOIN ZACCOUNT p ON a.ZPARENTACCOUNT = p.Z_PK WHERE a.ZIDENTIFIER IN (%s)"
                 % ",".join("?" * len(uuids)))
            return sorted({r[0] for r in con.execute(q, list(uuids)).fetchall() if r[0]})
        finally:
            con.close()
    except sqlite3.Error:
        return []


def mail(now) -> dict:
    con = _ro(_mail_db())
    try:
        boxes = con.execute("SELECT ROWID, url FROM mailboxes WHERE lower(url) LIKE '%/inbox'").fetchall()
        ids = [b[0] for b in boxes]
        marks = ",".join("?" * len(ids)) or "NULL"
        unread = con.execute("SELECT COUNT(*) FROM messages WHERE mailbox IN (%s) AND read = 0 AND deleted = 0"
                             % marks, ids).fetchone()[0]
        rows = con.execute(
            "SELECT a.address, a.comment, s.subject, m.date_received FROM messages m "
            "LEFT JOIN addresses a ON a.ROWID = m.sender LEFT JOIN subjects s ON s.ROWID = m.subject "
            "WHERE m.mailbox IN (%s) AND m.read = 0 AND m.deleted = 0 ORDER BY m.date_received DESC LIMIT 5"
            % marks, ids).fetchall()
    finally:
        con.close()
    uuids = {re.sub(r"^[a-z]+://([^/]+)/.*$", r"\1", url) for _, url in boxes}
    recent = [{"from": (name or "").strip() or (addr or "").strip() or "someone",
               "subject": " ".join((subject or "").split())[:120],
               "at": _iso(received) if received else None} for addr, name, subject, received in rows]
    return {"at": now, "unread": int(unread), "recent": recent, "accounts": _account_names(uuids) or ["Apple Mail"],
            "not_read": ["Outlook"]}


def read_here(now) -> dict:
    """Calendar and mail read in this process, each on its own: one failing leaves the other."""
    out, errors = {}, {}
    for name, fn in (("calendar", calendar), ("mail", mail)):
        try:
            out[name] = fn(now)
        except Exception as e:  # a store that moved or changed shape costs that section only
            errors[name] = "%s: %s" % (type(e).__name__, e)
    if errors:
        out["errors"] = errors
    return out
