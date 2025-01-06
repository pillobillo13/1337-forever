# 1337 forever

Writes text into the GitHub contribution graph using backdated commits, one
drawing per calendar year. What's drawn is listed in `drawings.txt`
(now: 2025 `I ♥ ROCKNROLL`, 2026 `1337 FOREVER`).

```
Mon  ····█··███·███·███···███·███·██··███·█·█·███·██·····
Tue  ···██····█···█···█···█···█·█·█·█·█···█·█·█···█·█····
Wed ·····█··███·███··█····██··█·█·██··██··█·█·██··██·····
Thu ·····█····█···█··█····█···█·█·█·█·█···█·█·█···█·█···
Fri ····███·███·███··█····█···███·█·█·███··█··███·█·█···
```

Each drawing shows on the profile when its year is selected (right side of the graph).

## Use

Python 3.10+ and git, standard library only.

1. Copy `.env.example` to `.env` and set `GITHUB_TOKEN`. Use a fine-grained token
   with repository access **All repositories** and permissions **Contents: Read and
   write** and **Administration: Read and write**. Administration and "all" are only
   needed for `reset`, because a recreated repo is a new repo that a "selected
   repositories" token doesn't include. `publish` alone needs only Contents on this repo.
2. List the drawings in `drawings.txt`, one `YEAR TEXT` per line.
3. `python draw.py preview` shows them all (`--year 2024` for one). No network, no git.
   Try a text without editing the file: `python draw.py preview --year 2024 --text "HI"`.
4. `python draw.py publish --dry-run` builds the history in `.build/` without pushing.
5. `python draw.py publish` builds **every** drawing and pushes it in batches. The repo must be empty (see Gotchas).
6. To change a drawing later: `python draw.py reset`. It asks you to type the repo
   name, deletes the repo, waits until the graph has dropped the old counts (up to
   15 min), creates the repo again (public, empty) and runs `publish`.

Publishing always replaces the whole history, so a year left out of
`drawings.txt` disappears from the graph. That's why `publish` refuses `--text`
and `--year`. `--row` (top weekday, 0 = Sunday), `--col` (first week column) and
`--per-pixel` apply to all drawings.
The font is 5 rows tall: A–Z, 0–9, `! ? . - + < >`, space and `♥`. M, N, W and ♥
are wider. About 50 columns fit in a year, with one column between glyphs. Too
wide is refused with a message. `I LOVE ♥ ROCKNROLL` (68) didn't fit, so 2025 uses
the heart as the word.

Tests: `python -m unittest test_draw`

## How it works

- Every publish rebuilds the whole history from scratch with `git fast-import`
  (thousands of commits in under a second) and pushes it in batches into an
  empty repo (see Gotchas). The first commit also holds the project files.
  `.env` is never published: only the files in `PUBLISHED_FILES` go in.
- Commits are authored as `<id>+<login>@users.noreply.github.com`. GitHub links
  that address to the account automatically, so the commits count no matter which
  email settings the account has. The id is looked up from the public API.
- Each lit day gets 13 commits at 12:00 UTC. Noon UTC is the same calendar day in
  every timezone. GitHub colours days in quartiles of your own counts, so equal
  counts all show up in the brightest green.
- No day after today is ever lit. For the current year, the text is moved left
  from the centre until it ends before today. Future-dated commits would only
  fill in on their day, if at all. `--col` that reaches the future is refused.
  So the current year's drawing also shows in the default "last year" view, for
  now; it slides off that view week by week.
- The account's own "joined GitHub" contribution (2026-07-09) falls on a lit day
  of the 2026 text (inside the O), so it doesn't leave a stray dot. Any other real
  contribution in a drawn year shows up as a dot in the background.
- GitHub's year view starts on the Sunday on or before 1 January. 2025 has 53 week
  columns, and the first and last are partial, so text is centred in the full
  columns in between and kept on Monday–Friday.
- The token is passed to `git push` as an HTTP header through env-based git
  config (`GIT_CONFIG_*`), so it doesn't end up in the command line or in
  `.build/.git/config`.

## Gotchas

- **GitHub counts at most the newest 1,000 commits of a single push.** One push
  of 2,860 commits counted only from 3 April 2026 on; the older drawing never
  showed up. `publish` therefore pushes in batches of 500, oldest first.
- **GitHub silently drops pushes that come too fast.** Six batches pushed within
  a minute: batches 1, 2, 5 and 6 were counted, 3 and 4 never were. So after each
  batch, `publish` reads the public graph and waits until that batch is counted.
  It stops after 5 minutes without progress, because the same commits never count
  on a second push (`--no-wait` skips the check). It also refuses to start while
  the graph still shows more than 20 contributions in the drawn years, e.g. from
  a repo deleted moments ago.
- Creating the repo counts as one contribution on that day. That square can't be
  moved by the script.
- **Counts from earlier pushes stay after a force-push.** Re-publishing counted
  days twice (26 instead of 13) and left old days lit. So `publish` refuses if
  the repo already has commits. To change a drawing: delete the repo on GitHub,
  create it again empty with the same name, run `publish`.

- `Permission to … denied` / 403 on push: the fine-grained token can read the
  public repo but not write. Edit the token so it includes the repo and has
  **Contents: Read and write**; the token value doesn't change. Check without
  pushing: `git ls-remote` works with read access only, while
  `curl -u x-access-token:<token> "https://github.com/<repo>.git/info/refs?service=git-receive-pack"`
  answers 200 only when the token may push.

- Contributions only count on the **default branch** of a repo that is **not a
  fork**. A private repo shows them only with "Include private contributions" on.
- After a push, GitHub can take a few minutes to update the graph.
- To remove the drawing, delete the repository.
- Rolling "last year" view: a one-off drawing there slides off the left edge week
  by week. Keeping it in place would need a weekly job (a GitHub Action) that
  rebuilds and force-pushes. That isn't built. It would also need the token's
  **Workflows** permission to push the workflow file.
