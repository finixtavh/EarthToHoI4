"""The tool's own version number.

A code hash and a git commit say *which* code ran, but nothing about *when*:
reading a user's crash report, the first question is whether the bug behind it
is one already fixed. So the tool carries a plain version number, bumped
whenever a fix or a change a user could notice goes in, and it is written
everywhere a run is recorded:

- `run_params.collect` stamps it into every saved parameter file
  (`tool.version`), so `runs/*.json`, the mod's `earthtohoi4_params.json` and
  the UI's "Save parameters" all carry it; `run_params.check` says when a
  replayed file was made by an older or a newer tool than this one.
- `hoi4mod.write_about` prints it in `ABOUT_EarthToHoI4.txt`.
- `/api/version` returns it and the web UI's header shows it.

MAJOR.MINOR.PATCH: MAJOR for a change that breaks existing maps or saved
settings, MINOR for a new setting / tab / dataset, PATCH for a fix.
"""

__version__ = "1.2.0"

VERSION = __version__


def as_tuple(text=None):
    """(1, 1, 0) for "1.1.0" -- for comparing two versions. Non-numeric parts
    (a "1.2.0-dev" suffix) compare as 0, so they never order after the release."""
    out = []
    for part in str(text or __version__).split("."):
        digits = ""
        for ch in part:
            if not ch.isdigit():
                break
            digits += ch
        out.append(int(digits) if digits else 0)
    return tuple(out)


if __name__ == "__main__":
    print(__version__)
