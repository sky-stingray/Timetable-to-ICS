# timetable_to_ics

Parse a university "Day x Time-Slot" lecture timetable PDF and generate an
`.ics` calendar containing only the courses you select, recurring weekly
between a semester start and end date.

Built for the Monsoon 2026 lecture timetable, but written to work with any
timetable PDF that follows the same table layout (see
[Assumptions about the PDF](#assumptions-about-the-pdf)).

## Table of contents

- [Why it works this way](#why-it-works-this-way)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
  - [Interactive](#interactive)
  - [Non-interactive / scriptable](#non-interactive--scriptable)
  - [CLI reference](#cli-reference)
- [Output](#output)
- [Reading the match report](#reading-the-match-report)
- [Assumptions about the PDF](#assumptions-about-the-pdf)
- [Known limitations](#known-limitations)
- [Contributing](#contributing)
- [License](#license)

## Why it works this way

The PDF's table cells are messy free text — courses are separated
inconsistently by commas and/or line breaks, some rows are missing a
trailing comma due to what looks like a line-wrap typo, and some course
names contain commas themselves (e.g. *"Networks, Signals and Systems"*).

Reliably **splitting** every cell into a clean list of discrete course
names is not possible in general from this source. Instead, the script
flips the problem around: you tell it the course names you care about,
and it searches for each one as a substring inside every timetable cell.
That sidesteps the splitting problem entirely — as long as you give the
(near-exact) course name from the PDF, the script finds which day(s) and
slot it lives in.

To avoid false positives (a query matching *inside* a longer, unrelated
course name — see [Known limitations](#known-limitations)), matches are
required to sit on a clean boundary: the start of a cell, a comma, or a
line break. If no such boundary is found anywhere for a course, the
script falls back to a plain substring match and flags it as
`[CAUTION]` in the report so you can double check it by hand.

## Requirements

- Python 3.8+
- [`pdfplumber`](https://github.com/jsvine/pdfplumber)

## Installation

```bash
git clone <this-repo>
cd <this-repo>
pip install pdfplumber --break-system-packages   # or use a virtualenv
```

## Usage

### Interactive

Run with no arguments and answer the prompts:

```bash
python3 timetable_to_ics.py
```

You'll be asked for:

- path to the PDF (default: `lecture_timetable.pdf` in the current folder)
- semester start date (`YYYY-MM-DD`)
- semester end date (`YYYY-MM-DD`)
- course names, one per line (blank line to finish)

### Non-interactive / scriptable

```bash
python3 timetable_to_ics.py \
  --pdf lecture_timetable.pdf \
  --start 2026-07-30 \
  --end 2026-11-30 \
  --course "Algorithm Analysis and Design" \
  --course "Operating Systems and Networks" \
  --course "Probability and Statistics" \
  --course "Automata Theory (H1)|2026-07-30|2026-09-19" \
  --course "Data and Applications (H2)|2026-09-25|2026-11-19" \
  --course "Science 1(Section A" \
  --course "Embedded Systems Workshop (Lecture)" \
  --course "Embedded Systems Workshop (Lab)"
```

Each `--course` value is either:

- `Course Name` — uses the global `--start` / `--end`, or
- `Course Name|YYYY-MM-DD|YYYY-MM-DD` — overrides the date range for just
  that course (handy for a course that changes partway through the
  semester, e.g. an H1/H2 split).

### CLI reference

| Flag | Required | Description |
|---|---|---|
| `--pdf` | for non-interactive mode | Path to the timetable PDF |
| `--start` | for non-interactive mode | Semester start date, `YYYY-MM-DD` |
| `--end` | for non-interactive mode | Semester end date, `YYYY-MM-DD` |
| `--course` | for non-interactive mode | Course name, repeatable. Optionally `Name\|start\|end` |
| `--out` | no | Output filename (default: `timetable.ics`) |

If `--pdf`, `--start`, `--end`, and at least one `--course` aren't all
supplied, the script drops into interactive mode instead.

## Output

An `.ics` file (default `timetable.ics`) with one `VEVENT` per matched
course/time combination, recurring weekly (`RRULE:FREQ=WEEKLY`) between
its start and end date, in the `Asia/Kolkata` timezone.

To import on iPhone: AirDrop the file to your phone, or email it to
yourself and tap the attachment, then tap **Add All**.

## Reading the match report

Every run prints a report so you can sanity-check the result before
importing:

```
Matching courses:
  [OK] 'Algorithm Analysis and Design':
       MO,TH  08:30-09:55
  [AMBIGUOUS] 'Advanced NLP' matched at 2 different times:
       MO,TH  11:40-13:05
       TU,FR  10:05-11:30
  [CAUTION] 'Embedded Systems Workshop (Lab)' only matched loosely ...
  [NOT FOUND] 'This Course Does Not Exist' -- check spelling against the PDF.
```

| Tag | Meaning |
|---|---|
| `[OK]` | Matched cleanly at one time. |
| `[AMBIGUOUS]` | Matched at more than one distinct time — both are included as separate events; verify this is actually intentional (e.g. a genuinely cross-listed course) rather than a stray duplicate in the source PDF. |
| `[CAUTION]` | No clean comma/line-break boundary was found, so a looser substring match was used. Double check the reported day/time against the PDF. |
| `[NOT FOUND]` | No match at all. Check spelling/punctuation against the PDF (try a shorter, more distinctive fragment of the name). |

## Assumptions about the PDF

- Extractable via `pdfplumber`'s `page.extract_tables()` (i.e. a real
  table, not a scanned image).
- One table per page, first row = header.
- Header cells for time-slot columns end in `(N)` (e.g. `"8:30-9:55 AM
  (1)"`) where `N` is the slot number.
- Row's first cell contains a recognizable day name (`Mon`/`Tue`/`Wed`/
  `Thu`/`Fri`/`Sat`/`Sun`).
- Slot clock times are **hardcoded** in `SLOT_TIMES` at the top of the
  script (parsing the header's time text reliably across all its format
  variations was more fragile than just hardcoding the six known slots).
  Update this dict if your institution's slot times differ.

## Known limitations

- **Embedded custom time ranges** (e.g. `"Embedded Systems Workshop (Lab)
  (2-5pm)"`) are detected with a best-effort regex
  (`TIME_OVERRIDE_RE`) that looks for a `(H-Hpm)` pattern shortly after
  the matched course name. This is heuristic — always confirm against
  the report.
- **Substring collisions**: a short/generic course name can still
  false-match inside a longer name that happens to contain it, even with
  boundary checking. Prefer copying the exact, distinctive course name
  from the PDF.
- **No OCR support**: if a timetable PDF is a scanned image rather than
  a real text table, `pdfplumber` won't be able to extract it.
- **No Support for Half-courses**: The time table generated has no idea of half
  courses.

## Contributing

Contributions are welcome, PRs that generalize it are
especially appreciated.

**Good first contributions:**

- Report a timetable PDF layout that breaks parsing (attach a sample
  page/cell of the problematic text in your issue, not the whole PDF if
  it contains other students' info).
- Add a `--interactive-confirm` flag to pause and ask before writing the
  `.ics` when any course is `[AMBIGUOUS]` or `[CAUTION]`.
- Add unit tests around `find_matches` / `_boundary_loose` using small
  synthetic cell strings (no PDF needed) — this is the trickiest part of
  the logic and would benefit most from regression coverage.
- Support half courses with input from the user of when one starts and the other ends.

**Workflow:**

1. Fork the repo and create a branch: `git checkout -b fix/short-description`.
2. Keep changes focused — one logical change per PR.
3. If you touch `find_matches`, `_loose`, or `_boundary_loose`, add a
   quick test case (a small hardcoded cell string is enough — no need
   for a real PDF) demonstrating the before/after behavior.
4. Run the script against a sample PDF and paste the console match
   report in your PR description so reviewers can see the effect.
5. Open a PR describing *what* changed and *why* (a link to the
   confusing PDF formatting that motivated it helps a lot).

**Style:**

- Stick to the standard library plus `pdfplumber` — avoid adding new
  dependencies unless there's a strong reason.
- Keep functions small and single-purpose; the current structure
  separates PDF parsing (`extract_schedule`), matching (`find_matches`,
  `resolve_course`), and ICS building (`build_vevent`, `build_calendar`)
  — please preserve that separation.
- Prefer clear inline comments over cleverness, especially around the
  boundary-matching logic — it exists to work around specific PDF
  quirks, and future contributors need to understand *why*, not just
  *what*.
