#!/usr/bin/env python3
"""Write text into one year of a GitHub contribution graph with backdated commits.

    python draw.py preview                       # every year in drawings.txt, no network, no git
    python draw.py preview --year 2024 --text "HI"   # try a text without touching drawings.txt
    python draw.py publish                       # build every drawing and force-push the history
    python draw.py publish --dry-run             # build it in .build/ but don't push
    python draw.py reset                         # delete + recreate the repo, then publish

What to draw lives in drawings.txt; the token and repo in .env (see .env.example).
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / ".build"
# Only these files go into the public repo. .env never does.
PUBLISHED_FILES = ["draw.py", "drawings.txt", "test_draw.py", "README.md", ".gitignore", ".env.example"]

# 5 rows tall, variable width. '#' = lit, '.' = off.
FONT: dict[str, list[str]] = {
    "A": [".#.", "#.#", "###", "#.#", "#.#"],
    "B": ["##.", "#.#", "##.", "#.#", "##."],
    "C": ["###", "#..", "#..", "#..", "###"],
    "D": ["##.", "#.#", "#.#", "#.#", "##."],
    "E": ["###", "#..", "##.", "#..", "###"],
    "F": ["###", "#..", "##.", "#..", "#.."],
    "G": ["###", "#..", "#.#", "#.#", "###"],
    "H": ["#.#", "#.#", "###", "#.#", "#.#"],
    "I": ["###", ".#.", ".#.", ".#.", "###"],
    "J": ["..#", "..#", "..#", "#.#", "###"],
    "K": ["#.#", "#.#", "##.", "#.#", "#.#"],
    "L": ["#..", "#..", "#..", "#..", "###"],
    "M": ["#...#", "##.##", "#.#.#", "#...#", "#...#"],
    "N": ["#..#", "##.#", "#.##", "#..#", "#..#"],
    "O": ["###", "#.#", "#.#", "#.#", "###"],
    "P": ["###", "#.#", "###", "#..", "#.."],
    "Q": ["###", "#.#", "#.#", "###", "..#"],
    "R": ["##.", "#.#", "##.", "#.#", "#.#"],
    "S": ["###", "#..", "###", "..#", "###"],
    "T": ["###", ".#.", ".#.", ".#.", ".#."],
    "U": ["#.#", "#.#", "#.#", "#.#", "###"],
    "V": ["#.#", "#.#", "#.#", "#.#", ".#."],
    "W": ["#...#", "#...#", "#.#.#", "##.##", "#...#"],
    "X": ["#.#", "#.#", ".#.", "#.#", "#.#"],
    "Y": ["#.#", "#.#", ".#.", ".#.", ".#."],
    "Z": ["###", "..#", ".#.", "#..", "###"],
    "0": ["###", "#.#", "#.#", "#.#", "###"],
    "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"],
    "3": ["###", "..#", "###", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"],
    "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"],
    "7": ["###", "..#", ".#.", ".#.", ".#."],
    "8": ["###", "#.#", "###", "#.#", "###"],
    "9": ["###", "#.#", "###", "..#", "###"],
    "!": ["#", "#", "#", ".", "#"],
    "?": ["###", "..#", ".##", "...", ".#."],
    ".": [".", ".", ".", ".", "#"],
    "-": ["...", "...", "###", "...", "..."],
    "+": ["...", ".#.", "###", ".#.", "..."],
    "<": ["..#", ".#.", "#..", ".#.", "..#"],
    ">": ["#..", ".#.", "..#", ".#.", "#.."],
    "♥": [".#.#.", "#####", "#####", ".###.", "..#.."],
    " ": [".", ".", ".", ".", "."],
}
GLYPH_HEIGHT = 5
# GitHub counts at most the newest 1,000 commits of one push; stay well under that.
PUSH_BATCH = 500


def render(text: str) -> list[str]:
    """Return the text as GLYPH_HEIGHT rows of '#'/'.', glyphs one column apart."""
    glyphs = []
    for ch in text.upper():
        if ch not in FONT:
            raise SystemExit(f"No glyph for {ch!r}. Available: {''.join(sorted(FONT))}")
        glyphs.append(FONT[ch])
    return [".".join(g[r] for g in glyphs) for r in range(GLYPH_HEIGHT)]


def grid_start(year: int) -> dt.date:
    """GitHub's year view starts on the Sunday on or before 1 January."""
    jan1 = dt.date(year, 1, 1)
    return jan1 - dt.timedelta(days=(jan1.weekday() + 1) % 7)  # weekday(): Mon=0 .. Sun=6


def grid_columns(year: int) -> int:
    return (dt.date(year, 12, 31) - grid_start(year)).days // 7 + 1


def pixels(text: str, year: int, top_row: int = 1, start_col: int | None = None,
           today: dt.date | None = None) -> list[dt.date]:
    """Dates to light up. Rows are weekdays (0 = Sunday), columns are weeks.

    Every date must lie inside `year` and not after `today` (future days would only
    fill in later, if at all). Without start_col the text is centred, or moved as
    little as possible (left first) until it fits, e.g. in the current year.
    """
    if not 0 <= top_row <= 7 - GLYPH_HEIGHT:
        raise SystemExit(f"--row must be 0..{7 - GLYPH_HEIGHT}")
    today = today or dt.date.today()
    rows = render(text)
    width = len(rows[0])
    cols = grid_columns(year)
    first = grid_start(year)

    def place(col: int) -> list[dt.date] | None:
        dates = [first + dt.timedelta(weeks=col + c, days=top_row + r)
                 for r, line in enumerate(rows) for c, cell in enumerate(line) if cell == "#"]
        return sorted(dates) if all(d.year == year and d <= today for d in dates) else None

    if start_col is not None:
        candidates = [start_col]
    else:
        centre = (cols - width) // 2
        candidates = list(range(centre, -1, -1)) + list(range(centre + 1, cols))
    for col in candidates:
        if (dates := place(col)) is not None:
            return dates
    raise SystemExit(
        f"{text!r} is {width} columns wide and doesn't fit inside {year} up to {today} "
        f"({cols} columns, the first/last week is partial)"
        + (f" at column {start_col}." if start_col is not None else ". Shorten it.")
    )


def preview(dates: list[dt.date], year: int) -> str:
    lit = set(dates)
    first = grid_start(year)
    out = []
    for wd, label in enumerate(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]):
        line = []
        for c in range(grid_columns(year)):
            d = first + dt.timedelta(weeks=c, days=wd)
            line.append(" " if d.year != year or d > dt.date.today() else ("█" if d in lit else "·"))
        out.append(f"{label} {''.join(line)}")
    return "\n".join(out)


def fast_import_stream(dates: list[dt.date], per_pixel: int, name: str, email: str,
                       files: dict[str, bytes]) -> bytes:
    """A `git fast-import` stream: per_pixel commits per date at 12:00 UTC.

    Noon UTC lands on the same calendar day in every timezone GitHub might use.
    The first commit also adds the project files, so the repo isn't just noise.
    """
    def data(b: bytes) -> bytes:
        return b"data %d\n" % len(b) + b + b"\n"

    out = bytearray()
    first_commit = True
    for d in dates:
        noon = int(dt.datetime(d.year, d.month, d.day, 12, tzinfo=dt.timezone.utc).timestamp())
        for i in range(per_pixel):
            ts = noon + i
            who = f"{name} <{email}> {ts} +0000".encode()
            out += b"commit refs/heads/main\n"
            out += b"author " + who + b"\n" + b"committer " + who + b"\n"
            out += data(f"pixel {d.isoformat()} #{i + 1}".encode())
            if first_commit:
                for path, content in files.items():
                    out += f"M 100644 inline {path}\n".encode() + data(content)
                first_commit = False
            out += b"M 100644 inline canvas.log\n" + data(f"{d.isoformat()} #{i + 1}\n".encode())
    out += b"done\n"
    return bytes(out)


def batch_stops(total: int, size: int = PUSH_BATCH) -> list[int]:
    """0-based indexes (oldest first) of the commit each push ends at."""
    return list(range(size - 1, total - 1, size)) + [total - 1]


def load_env() -> None:
    env = HERE / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def github_user(login: str) -> tuple[str, str]:
    """(login, no-reply email). The no-reply address always counts as the account's."""
    req = urllib.request.Request(f"https://api.github.com/users/{login}",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": "contribution-graph-text"})
    with urllib.request.urlopen(req, timeout=20) as r:
        user = json.load(r)
    return user["login"], f"{user['id']}+{user['login']}@users.noreply.github.com"


def api(method: str, path: str, token: str, body: dict | None = None) -> int:
    """Authenticated GitHub REST call; returns the HTTP status."""
    req = urllib.request.Request(
        f"https://api.github.com{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "contribution-graph-text",
                 "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code in (403, 404) and method != "GET":
            raise SystemExit(
                f"{method} {path} refused ({e.code}): {detail}\nThe token needs repository access "
                "'All repositories' and 'Administration: Read and write' to delete and create repos.")
        if e.code == 404:
            return 404
        raise SystemExit(f"{method} {path} failed ({e.code}): {detail}")


def reset(dates: list[dt.date], args: argparse.Namespace) -> None:
    """Delete the repo, wait until the graph has dropped its counts, create it again, publish."""
    token = os.environ.get("GITHUB_TOKEN") or sys.exit("GITHUB_TOKEN is not set (put it in .env).")
    login, repo_name = args.repo.split("/", 1)
    years = sorted({d.year for d in dates})
    if not args.yes:
        answer = input(f"This permanently deletes {args.repo} and all its commits. "
                       f"Type the repo name ({repo_name}) to go on: ")
        if answer.strip() != repo_name:
            sys.exit("Not confirmed; nothing deleted.")

    if api("GET", f"/repos/{args.repo}", token) != 404:
        api("DELETE", f"/repos/{args.repo}", token)
        print(f"Deleted {args.repo}.")
    else:
        print(f"{args.repo} doesn't exist; nothing to delete.")

    start = time.monotonic()
    while (seen := graph_total(login, years)) > 20:
        if time.monotonic() - start > 900:
            sys.exit(f"The graph still shows {seen} after 15 min. Run `reset` again later "
                     "(it skips the delete if the repo is already gone).")
        print(f"  waiting for the graph to drop the old counts (shows {seen})")
        time.sleep(30)
    print(f"Graph is clear ({seen}).")

    api("POST", "/user/repos", token,
        {"name": repo_name, "private": False, "auto_init": False,
         "description": "Text in the GitHub contribution graph, made with backdated commits."})
    print(f"Created {args.repo} again.")
    publish(dates, args)


def graph_total(login: str, years: list[int]) -> int:
    """Sum of contributions GitHub's public graph shows for these years (free, no token)."""
    total = 0
    for year in years:
        req = urllib.request.Request(
            f"https://github.com/users/{login}/contributions?from={year}-01-01&to={year}-12-31",
            headers={"User-Agent": "Mozilla/5.0 (contribution-graph-text)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
        total += sum(int(n) for n in re.findall(r"(\d+) contributions? on ", html))
    return total


def wait_until_counted(login: str, years: list[int], expected: int, n: int, of: int,
                       timeout: int = 300, every: int = 15) -> None:
    start = time.monotonic()
    while True:
        seen = graph_total(login, years)
        if seen >= expected:
            print(f"  counted: graph shows {seen} ({time.monotonic() - start:.0f}s)")
            return
        if time.monotonic() - start > timeout:
            raise SystemExit(
                f"\nBatch {n}/{of} wasn't counted within {timeout // 60} min "
                f"(graph shows {seen}, expected {expected}). GitHub dropped it, and pushing the "
                "same commits again won't count them. Stopped before the next batch.\n"
                "Delete the repo, create it again empty, then run publish again.")
        time.sleep(every)


def git(*args: str, cwd: Path, env: dict | None = None, stdin: bytes | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=env, input=stdin, check=True)


def rmtree(path: Path) -> None:
    def unlock(func, p, _exc):  # git marks objects read-only, which Windows refuses to delete
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if path.exists():
        shutil.rmtree(path, onexc=unlock) if sys.version_info >= (3, 12) else shutil.rmtree(path, onerror=unlock)


def publish(dates: list[dt.date], args: argparse.Namespace) -> None:
    login, repo_name = args.repo.split("/", 1)
    name, email = github_user(login)
    files = {f: (HERE / f).read_bytes() for f in PUBLISHED_FILES if (HERE / f).exists()}

    rmtree(BUILD)
    BUILD.mkdir()
    git("init", "-q", "-b", "main", cwd=BUILD)
    stream = fast_import_stream(dates, args.per_pixel, name, email, files)
    git("fast-import", "--quiet", cwd=BUILD, stdin=stream)
    git("reset", "-q", "--hard", "main", cwd=BUILD)
    print(f"Built {len(dates) * args.per_pixel} commits as {name} <{email}> in {BUILD}")

    if args.dry_run:
        print("Dry run: nothing pushed.")
        return
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("GITHUB_TOKEN is not set (put it in .env).")
    # Pass the token as an HTTP header through env-based git config:
    # it stays out of the command line and out of .build/.git/config.
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {**os.environ,
           "GIT_CONFIG_COUNT": "1",
           "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
           "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
           "GIT_TERMINAL_PROMPT": "0"}
    url = f"https://github.com/{login}/{repo_name}.git"

    # GitHub keeps contribution counts from earlier pushes even after a force-push,
    # so publishing over an existing history counts days twice. Start from an empty repo.
    remote = subprocess.run(["git", "ls-remote", "--heads", url], cwd=BUILD, env=env,
                            capture_output=True, text=True)
    if remote.returncode == 0 and remote.stdout.strip() and not args.over_existing:
        raise SystemExit(
            f"\n{login}/{repo_name} already has commits. GitHub keeps the counts of earlier "
            "pushes, so publishing over them counts days twice.\nDelete the repo, create it "
            "again empty (same name), then run publish. (--over-existing pushes anyway.)")

    # GitHub only counts the newest 1,000 commits of a single push, so push in
    # batches, oldest first. Each batch is a fast-forward of the previous one.
    revs = subprocess.run(["git", "rev-list", "--reverse", "main"], cwd=BUILD,
                          capture_output=True, text=True, check=True).stdout.split()
    stops = batch_stops(len(revs))

    # GitHub also silently drops pushes that arrive while earlier ones are still being
    # counted (6 pushes within a minute: batches 3 and 4 never showed up). So after each
    # batch, wait until the public graph has counted it before sending the next one.
    years = sorted({d.year for d in dates})
    baseline = graph_total(login, years)
    print(f"Graph total for {', '.join(map(str, years))} before pushing: {baseline}")
    if baseline > 20 and not args.no_wait:
        raise SystemExit(
            "The graph still shows contributions from before (a deleted repo takes a few "
            "minutes to drop out). Wait until it's (nearly) empty, then run publish again.")
    try:
        for n, i in enumerate(stops, 1):
            print(f"Push {n}/{len(stops)}: commits up to {i + 1} of {len(revs)}")
            git("push", "--quiet", "--force", url, f"{revs[i]}:refs/heads/main", cwd=BUILD, env=env)
            if not args.no_wait:
                wait_until_counted(login, years, baseline + i + 1, n, len(stops))
    except subprocess.CalledProcessError:
        raise SystemExit(
            "\nPush failed. A 403 'Permission ... denied' means the token can't write to the repo: "
            f"edit the fine-grained token so it includes {login}/{repo_name} and has "
            "'Contents: Read and write' (the token value stays the same)."
        ) from None
    print(f"Pushed. Pick a year next to the graph on https://github.com/{login} ({', '.join(map(str, years))}).")


def load_drawings(path: Path) -> list[tuple[int, str, int | None]]:
    """drawings.txt: one `YEAR TEXT` or `YEAR@COL TEXT` per line, '#' starts a comment.

    One drawing per year. COL pins the first week column; without it the text is centred
    (and, in the current year, moves as the date moves).
    """
    drawings: dict[int, tuple[str, int | None]] = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        head, _, text = line.partition(" ")
        year, _, col = head.partition("@")
        if not year.isdigit() or (col and not col.isdigit()) or not text.strip():
            raise SystemExit(f"{path.name}:{n}: expected 'YEAR TEXT' or 'YEAR@COL TEXT', got {line!r}")
        if int(year) in drawings:
            raise SystemExit(f"{path.name}:{n}: {year} is listed twice")
        drawings[int(year)] = (text.strip(), int(col) if col else None)
    return [(year, text, col) for year, (text, col) in sorted(drawings.items())]


def main() -> None:
    load_env()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["preview", "publish", "reset"])
    p.add_argument("--text", help="preview only: try a text instead of drawings.txt (needs --year)")
    p.add_argument("--year", type=int, help="preview only: show just this year")
    p.add_argument("--row", type=int, default=1, help="top weekday row, 0 = Sunday (default 1)")
    p.add_argument("--col", type=int, default=None, help="first week column (default: centred)")
    p.add_argument("--per-pixel", type=int, default=int(os.environ.get("PER_PIXEL", "13")),
                   help="commits per lit day (default 13)")
    p.add_argument("--repo", default=os.environ.get("GITHUB_REPO", "pillobillo13/1337-forever"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true", help="reset: skip the typed confirmation")
    p.add_argument("--no-wait", action="store_true",
                   help="push all batches without waiting for the graph to count each one")
    p.add_argument("--over-existing", action="store_true",
                   help="publish even if the repo already has commits (counts days twice)")
    args = p.parse_args()

    if args.text:
        if args.command != "preview":
            raise SystemExit("publish always uses drawings.txt (it replaces the whole history). "
                             "Add the text there.")
        if not args.year:
            raise SystemExit("--text needs --year")
        drawings = [(args.year, args.text, None)]
    else:
        drawings = load_drawings(HERE / "drawings.txt")
        if args.year:
            if args.command != "preview":
                raise SystemExit("publish always uses every year in drawings.txt; drop --year.")
            drawings = [d for d in drawings if d[0] == args.year]

    sys.stdout.reconfigure(encoding="utf-8")
    all_dates: list[dt.date] = []
    for year, text, col in drawings:
        dates = pixels(text, year, args.row, args.col if args.col is not None else col)
        all_dates += dates
        print(f"{text!r} in {year}: {len(dates)} days x {args.per_pixel} = "
              f"{len(dates) * args.per_pixel} commits\n")
        print(preview(dates, year), "\n")
    if args.command == "publish":
        publish(sorted(all_dates), args)
    elif args.command == "reset":
        reset(sorted(all_dates), args)


if __name__ == "__main__":
    main()
