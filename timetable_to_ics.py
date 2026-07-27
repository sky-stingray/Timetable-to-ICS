#!/usr/bin/env python3
"""
timetable_to_ics.py
--------------------
Parses the "Lecture timetable" PDF (a table of Day x Time-Slot, each cell
listing every course offered in that slot) and builds an .ics calendar
containing only the courses you select, recurring weekly between a
semester start and end date.

WHY IT WORKS THIS WAY
----------------------
The PDF's cells are messy free text (courses separated inconsistently by
commas/newlines, and some course names themselves contain commas, e.g.
"Networks, Signals and Systems"). Reliably *splitting* every cell into a
clean list of discrete course names is not possible in general. Instead,
this script takes the course names YOU supply and searches for each one
as a substring inside every timetable cell. That sidesteps the splitting
problem entirely: as long as you give the (near-exact) course name from
the PDF, the script finds which day(s) and slot it lives in.

USAGE (interactive)
--------------------
    python3 timetable_to_ics.py

    It will prompt you for:
      - path to the PDF (default: lecture_timetable.pdf in current folder)
      - semester start date (YYYY-MM-DD)
      - semester end date (YYYY-MM-DD)
      - courses, one per line (blank line to finish)

USAGE (non-interactive / scriptable)
--------------------------------------
    python3 timetable_to_ics.py \\
        --pdf lecture_timetable.pdf \\
        --start 2026-07-30 \\
        --end 2026-11-30 \\
        --course "Algorithm Analysis and Design" \\
        --course "Operating Systems and Networks" \\
        --course "Probability and Statistics" \\
        --course "Automata Theory (H1)|2026-07-30|2026-09-30" \\
        --course "Data and Applications (H2)|2026-10-01|2026-11-30" \\
        --course "Science 1(Section A" \\
        --course "Embedded Systems Workshop (Lecture)" \\
        --course "Embedded Systems Workshop (Lab)"

    Each --course value is either just the course name (uses the global
    --start/--end), or "Course Name|YYYY-MM-DD|YYYY-MM-DD" to override the
    date range for that one course (handy for a course that changes, e.g.
    an H1/H2 split partway through the semester).

OUTPUT
------
    timetable.ics  -- import into iPhone: AirDrop it to your phone, or
    email it to yourself and tap the attachment, then tap "Add All".

A report is printed to the console for every course showing exactly
which day/slot/time it was matched to, so you can sanity-check before
importing (especially for courses that appear more than once, or not
at all).
"""

import argparse
import datetime
import re
import sys
import uuid

try:
    import pdfplumber
except ImportError:
    sys.exit(
        "This script needs pdfplumber. Install it with:\n"
        "    pip install pdfplumber --break-system-packages"
    )

SLOT_TIMES = {
    1: ((8, 30), (9, 55)),
    2: ((10, 5), (11, 30)),
    3: ((11, 40), (13, 5)),
    4: ((14, 0), (15, 25)),
    5: ((15, 35), (17, 0)),
    6: ((17, 10), (18, 40)),
}

DAY_PATTERN = re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b", re.IGNORECASE)
DAY_TO_BYDAY = {
    "mon": "MO", "tue": "TU", "wed": "WE",
    "thu": "TH", "fri": "FR", "sat": "SA", "sun": "SU",
}

TIMEZONE = "Asia/Kolkata" 

VTIMEZONE_BLOCK = """BEGIN:VTIMEZONE
TZID:Asia/Kolkata
BEGIN:STANDARD
DTSTART:19700101T000000
TZOFFSETFROM:+0530
TZOFFSETTO:+0530
TZNAME:IST
END:STANDARD
END:VTIMEZONE"""

# PDF PARSING

def extract_schedule(pdf_path):
    """
    Returns a list of dicts, one per (day, slot) cell that actually has
    content:
        {"day": "Mon", "slot_num": 1, "start": (8,30), "end": (9,55),
         "text": "<normalized cell text>", "raw": "<original cell text>"}
    """
    schedule = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables()
            if not tables:
                continue
            table = tables[0]
            header = table[0]

            # Map column index -> slot number, by finding "(N)" at the end
            # of the header cell text.
            col_to_slot = {}
            for col_idx, cell in enumerate(header):
                if not cell:
                    continue
                m = re.search(r"\((\d+)\)\s*$", cell.strip())
                if m:
                    col_to_slot[col_idx] = int(m.group(1))

            for row in table[1:]:
                if not row or not row[0]:
                    continue
                day_match = DAY_PATTERN.search(row[0])
                if not day_match:
                    continue
                day = day_match.group(1).capitalize()

                for col_idx, slot_num in col_to_slot.items():
                    if col_idx >= len(row):
                        continue
                    cell_text = row[col_idx]
                    if not cell_text or not cell_text.strip():
                        continue
                    normalized = " ".join(cell_text.replace("\n", " ").split())
                    start, end = SLOT_TIMES.get(slot_num, (None, None))
                    schedule.append({
                        "day": day,
                        "slot_num": slot_num,
                        "start": start,
                        "end": end,
                        "text": normalized,
                        "raw": cell_text,
                    })
    return schedule


def _loose(s):
    """Lowercase + strip ALL whitespace, so 'Science 1 (Section A' matches
    the PDF's tightly-spaced 'Science 1(Section A' and similar quirks."""
    return re.sub(r"\s+", "", s).lower()


def _boundary_loose(raw_text):
    """
    Like _loose(), but first turns line breaks into commas. Some cells in
    the PDF drop the trailing comma after a course name right before a
    line wrap (a typo in the source document); the line break itself is
    still a genuine boundary between two course names, so we treat it as
    one. Internal word-wrapping that happens *without* a preceding comma
    or line-break-as-boundary (e.g. a hyphenated phrase split mid-name)
    is deliberately NOT treated as a boundary.
    """
    return _loose(raw_text.replace("\n", ","))


def find_matches(schedule, query):
    """
    Find every schedule entry containing `query`. Cells list several
    course names separated (usually) by commas, so a plain substring
    search can false-positive on a query that happens to appear *inside*
    a longer, unrelated course name (e.g. "Probability and Statistics"
    is a real course, but it's also a substring of "Maths for Computer
    Science 1-Probability and Statistics"). To avoid that, we prefer
    matches that sit on a comma boundary (start/end of the match is
    either the start/end of the cell text or a comma). If no such
    "clean" match exists anywhere (e.g. the PDF is missing a comma due
    to a typo), we fall back to a plain substring match and flag it.
    """
    # Note: only the START of the match is checked against a comma/start-of-
    # cell boundary. The PDF is inconsistent about trailing commas (some
    # rows drop them due to line-wrap typos), so requiring a clean boundary
    # at the END of the match too produces false negatives. Checking just
    # the start is enough to reject the common false-positive case where
    # the query is embedded mid-phrase inside an unrelated, longer course
    # name (e.g. "Probability and Statistics" inside "...Computer Science
    # 1-Probability and Statistics (H1)" is preceded by "1-", not a comma).
    q = _loose(query)
    strict, loose = [], []
    for entry in schedule:
        boundary_text = _boundary_loose(entry["raw"])
        found_strict = False
        for m in re.finditer(re.escape(q), boundary_text):
            before_ok = m.start() == 0 or boundary_text[m.start() - 1] == ","
            if before_ok:
                strict.append(entry)
                found_strict = True
                break
        if not found_strict and q in _loose(entry["text"]):
            loose.append(entry)
    if strict:
        return strict, False
    return loose, bool(loose)


TIME_OVERRIDE_RE = re.compile(r"\((\d{1,2})\s*-\s*(\d{1,2})\s*pm\)", re.IGNORECASE)


def detect_time_override(entry, query):
    """
    Some cells embed a custom time range right after a course name, e.g.
    'Embedded Systems Workshop (Lab) (2-5pm)'. If we find such a pattern
    within ~40 characters after the matched course name, use it instead
    of the slot's default time. Best-effort only -- always double check
    the printed report.
    """
    raw = entry["text"]
    q_pos = raw.lower().find(query.lower().strip())
    if q_pos == -1:
        return None
    window = raw[q_pos: q_pos + len(query) + 40]
    m = TIME_OVERRIDE_RE.search(window)
    if not m:
        return None
    start_h, end_h = int(m.group(1)), int(m.group(2))
    # These overrides are always afternoon ranges in this timetable.
    start_h = start_h if start_h == 12 else start_h + 12
    end_h = end_h if end_h == 12 else end_h + 12
    return (start_h, 0), (end_h, 0)


# ---------------------------------------------------------------------------
# ICS BUILDING
# ---------------------------------------------------------------------------

def first_occurrence(range_start, byday_codes):
    target = {v: k for k, v in DAY_TO_BYDAY.items()}  # unused, kept for clarity
    nums = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
    target_nums = {nums[c] for c in byday_codes}
    d = range_start
    for _ in range(8):
        if d.weekday() in target_nums:
            return d
        d += datetime.timedelta(days=1)
    raise ValueError("Could not find a first occurrence")


def fmt_local(date_, hh, mm):
    return f"{date_.strftime('%Y%m%d')}T{hh:02d}{mm:02d}00"


def build_vevent(name, byday_codes, start_hm, end_hm, range_start, range_end):
    dtstart_date = first_occurrence(range_start, byday_codes)
    dtstart = fmt_local(dtstart_date, *start_hm)
    dtend = fmt_local(dtstart_date, *end_hm)

    until_local = datetime.datetime.combine(range_end, datetime.time(23, 59, 59))
    until_utc = until_local - datetime.timedelta(hours=5, minutes=30)
    until_str = until_utc.strftime("%Y%m%dT%H%M%SZ")

    uid = f"{uuid.uuid4()}@timetable"
    now_stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    byday = ",".join(byday_codes)

    return "\n".join([
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now_stamp}",
        f"DTSTART;TZID={TIMEZONE}:{dtstart}",
        f"DTEND;TZID={TIMEZONE}:{dtend}",
        f"RRULE:FREQ=WEEKLY;BYDAY={byday};UNTIL={until_str}",
        f"SUMMARY:{name}",
        "END:VEVENT",
    ])


def build_calendar(vevents):
    body = "\n".join(vevents)
    return (
        "BEGIN:VCALENDAR\n"
        "VERSION:2.0\n"
        "PRODID:-//Timetable Generator//EN\n"
        "CALSCALE:GREGORIAN\n"
        f"{VTIMEZONE_BLOCK}\n"
        f"{body}\n"
        "END:VCALENDAR\n"
    )


# ---------------------------------------------------------------------------
# COURSE RESOLUTION (match -> grouped VEVENT specs)
# ---------------------------------------------------------------------------

def resolve_course(schedule, course_name, default_start, default_end):
    """
    Search the schedule for `course_name`, group matches by (start,end)
    time so a course meeting on several days at the same time becomes one
    recurring event, and print a report. Returns a list of vevent-building
    kwargs dicts.
    """
    matches, is_fallback = find_matches(schedule, course_name)
    events = []

    if not matches:
        print(f"  [NOT FOUND] '{course_name}' -- check spelling against the PDF.")
        return events

    if is_fallback:
        print(f"  [CAUTION] '{course_name}' only matched loosely (no comma boundary in the "
              f"source PDF around it) -- double-check the time below is right.")

    groups = {}  # (start,end) -> set of BYDAY codes
    for m in matches:
        override = detect_time_override(m, course_name)
        start_hm, end_hm = override if override else (m["start"], m["end"])
        if start_hm is None:
            continue
        key = (start_hm, end_hm)
        groups.setdefault(key, set()).add(DAY_TO_BYDAY[m["day"].lower()])

    if len(groups) > 1:
        print(f"  [AMBIGUOUS] '{course_name}' matched at {len(groups)} different times:")
    else:
        print(f"  [OK] '{course_name}':")

    for (start_hm, end_hm), days in groups.items():
        day_list = sorted(days, key=lambda c: ["MO","TU","WE","TH","FR","SA","SU"].index(c))
        print(f"       {','.join(day_list)}  {start_hm[0]:02d}:{start_hm[1]:02d}-{end_hm[0]:02d}:{end_hm[1]:02d}")
        events.append({
            "name": course_name,
            "byday_codes": day_list,
            "start_hm": start_hm,
            "end_hm": end_hm,
            "range_start": default_start,
            "range_end": default_end,
        })

    return events


# CLI

def parse_date(s):
    return datetime.datetime.strptime(s.strip(), "%Y-%m-%d").date()


def parse_course_arg(raw, global_start, global_end):
    """'Name' or 'Name|YYYY-MM-DD|YYYY-MM-DD' -> (name, start_date, end_date)"""
    parts = [p.strip() for p in raw.split("|")]
    name = parts[0]
    start = parse_date(parts[1]) if len(parts) > 1 and parts[1] else global_start
    end = parse_date(parts[2]) if len(parts) > 2 and parts[2] else global_end
    return name, start, end


def interactive_input():
    pdf_path = input("Path to timetable PDF [lecture_timetable.pdf]: ").strip() or "lecture_timetable.pdf"
    start = parse_date(input("Semester start date (YYYY-MM-DD): ").strip())
    end = parse_date(input("Semester end date (YYYY-MM-DD): ").strip())
    print("Enter course names one per line (exactly as they appear in the PDF).")
    print("Optional: 'Course Name|YYYY-MM-DD|YYYY-MM-DD' to override dates for that course.")
    print("Blank line to finish.")
    courses = []
    while True:
        line = input("  > ").strip()
        if not line:
            break
        courses.append(line)
    return pdf_path, start, end, courses


def main():
    parser = argparse.ArgumentParser(description="Convert the lecture timetable PDF into an .ics file.")
    parser.add_argument("--pdf", help="Path to the timetable PDF")
    parser.add_argument("--start", help="Semester start date YYYY-MM-DD")
    parser.add_argument("--end", help="Semester end date YYYY-MM-DD")
    parser.add_argument("--course", action="append", default=[],
                         help="Course name, or 'Name|start|end' to override dates. Repeatable.")
    parser.add_argument("--out", default="timetable.ics", help="Output .ics filename")
    args = parser.parse_args()

    if args.pdf and args.start and args.end and args.course:
        pdf_path = args.pdf
        global_start = parse_date(args.start)
        global_end = parse_date(args.end)
        course_specs = [parse_course_arg(c, global_start, global_end) for c in args.course]
    else:
        pdf_path, global_start, global_end, raw_courses = interactive_input()
        course_specs = [parse_course_arg(c, global_start, global_end) for c in raw_courses]

    print(f"\nParsing {pdf_path} ...")
    schedule = extract_schedule(pdf_path)
    print(f"Found {len(schedule)} filled timetable cells.\n")

    print("Matching courses:")
    vevent_specs = []
    for name, start, end in course_specs:
        vevent_specs.extend(resolve_course(schedule, name, start, end))

    if not vevent_specs:
        sys.exit("\nNo events could be built -- nothing to write.")

    vevents = [build_vevent(v["name"], v["byday_codes"], v["start_hm"], v["end_hm"],
                             v["range_start"], v["range_end"]) for v in vevent_specs]
    ics_content = build_calendar(vevents)

    with open(args.out, "w") as f:
        f.write(ics_content)

    print(f"\nWrote {args.out} with {len(vevents)} recurring event(s).")


if __name__ == "__main__":
    main()
