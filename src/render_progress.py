"""Progress of what the tabs are computing, for the bar at the top of the
page (user: "whenever rendering any map, display a progress bar on top, with
an estimated ETA").

Every tab's result goes through `app._stage_get`, so one scope there covers
them all: a stage that has to be computed (a cache miss -- a hit is instant
and shows nothing) opens a scope, and the bar shows its name, how far it is
and how long is left. A request usually runs several stages one after the
other (the Provinces tab needs the render, the rivers, the states, the
terrain ...), numbered as steps.

**The ETA is measured, not guessed**: every finished stage is recorded in
`cache/stage_times.json` as (megapixels, seconds), and a stage's estimate is
the median of its last `SAMPLES` runs, in seconds per megapixel, times this
view's megapixels. Before a stage has ever run here, `BASE_RATE` (measured on
the default view) is used. The bar is time-based, so it moves smoothly
without the renderers having to report anything; a stage that takes longer
than its estimate stops at 99% rather than claiming to be done.
"""
import json
import statistics
import threading
import time
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent / "cache"
TIMES_FILE = CACHE_DIR / "stage_times.json"
SAMPLES = 8                  # runs kept per stage (the median of these is the estimate)
MIN_SECONDS = 0.4            # a stage expected to be faster than this doesn't open the bar
DEFAULT_MPX = 13.0           # a view's size before the first render tells us (the default view)

# Seconds per megapixel of the view, measured on the default view with every
# dataset present. Only used until a stage has run once on this machine.
BASE_RATE = {
    "render": 0.70, "recolor": 0.05, "eez_zones": 0.65, "rivers": 0.25, "cities": 0.15,
    "heightmap": 0.30, "height_levels": 0.15, "density": 0.10, "states": 0.60,
    "terrain": 0.60, "colormap": 0.25, "province_eez": 0.40, "provinces": 6.00, "strategic": 0.30,
}
LABELS = {
    "render": "Country map", "recolor": "Country colours", "eez_zones": "Exclusive economic zones",
    "rivers": "Rivers", "cities": "Cities", "heightmap": "Heightmap", "height_levels": "Heightmap levels",
    "density": "Population density", "states": "States", "terrain": "Terrain", "colormap": "Colour map",
    "province_eez": "Sea zones", "provinces": "Provinces", "strategic": "Strategic regions",
}

_lock = threading.Lock()
_times = None                # {stage: [[megapixels, seconds], ...]}
_view = threading.local()
_active_jobs = {}            # thread_id -> active stage dict (supports parallel Generate All)
_step = 0                    # stages run since the last idle moment
_last_end = 0.0
IDLE_RESET_S = 2.0           # steps start again at 1 after this long with nothing running


def _load():
    global _times
    if _times is None:
        try:
            _times = json.loads(TIMES_FILE.read_text(encoding="utf-8"))
        except Exception:
            _times = {}
    return _times


def _save():
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        TIMES_FILE.write_text(json.dumps(_times), encoding="utf-8")
    except OSError:
        pass


def set_view_pixels(pixels):
    """The size of the view being worked on: the estimates scale with it."""
    if pixels:
        _view.mpx = max(0.1, pixels / 1e6)


def estimate(stage, mpx=None):
    """Seconds this stage is expected to take on a view of `mpx` megapixels
    (None = the current view), or None when there is nothing to go on."""
    mpx = getattr(_view, "mpx", DEFAULT_MPX) if mpx is None else mpx
    samples = _load().get(stage) or []
    rates = [s / m for m, s in samples if m > 0 and s > 0]
    rate = statistics.median(rates) if rates else BASE_RATE.get(stage)
    return None if rate is None else max(0.05, rate * mpx)


def record(stage, seconds, mpx=None):
    times = _load()
    times.setdefault(stage, []).append([round(mpx if mpx is not None else getattr(_view, "mpx", DEFAULT_MPX), 3),
                                       round(seconds, 3)])
    times[stage] = times[stage][-SAMPLES:]
    _save()


class scope:
    """`with render_progress.scope("provinces"):` around a stage's computation."""

    def __init__(self, stage, label=None):
        self.stage = stage
        self.label = label or LABELS.get(stage, stage.replace("_", " ").capitalize())

    def __enter__(self):
        global _step
        tid = threading.get_ident()
        with _lock:
            if time.time() - _last_end > IDLE_RESET_S and not _active_jobs:
                _step = 0
            _step += 1
            _active_jobs[tid] = {"stage": self.stage, "label": self.label, "note": None, "started": time.time(),
                                 "estimate": estimate(self.stage), "step": _step}
        return self

    def __exit__(self, *exc):
        global _last_end
        tid = threading.get_ident()
        with _lock:
            job = _active_jobs.pop(tid, None)
            _last_end = time.time()
            if job is not None and exc[0] is None:
                # A render may learn the size while it runs; use this thread's
                # view at completion, not another concurrent request's size.
                record(self.stage, _last_end - job["started"])
        return False


def note(message):
    """A line about what the stage is doing now (core's `progress=` callback)."""
    tid = threading.get_ident()
    with _lock:
        job = _active_jobs.get(tid)
        if job is not None:
            job["note"] = str(message).strip()[:120]


def snapshot():
    """What to show in the bar: None when nothing is being computed."""
    with _lock:
        jobs = [dict(j) for j in _active_jobs.values()]
    if not jobs:
        return {"active": False}
    now = time.time()
    jobs.sort(key=lambda j: j["step"])
    label = " + ".join(j["label"] for j in jobs)
    step = max(j["step"] for j in jobs)
    notes = [j["note"] for j in jobs if j["note"]]
    note_txt = notes[-1] if notes else None
    elapsed = max(now - j["started"] for j in jobs)
    known = [(now - j["started"], j["estimate"]) for j in jobs
             if j["estimate"] is not None and j["estimate"] >= MIN_SECONDS]
    if not known:
        return {"active": True, "label": label, "note": note_txt, "step": step,
                "progress": None, "eta_s": None, "elapsed_s": round(elapsed, 1)}
    tot_el = sum(el for el, _ in known)
    tot_est = sum(est for _, est in known)
    eta_s = max(0, round(max(est - el for el, est in known)))
    return {"active": True, "label": label, "note": note_txt, "step": step,
            "progress": round(min(0.99, tot_el / tot_est), 3),
            "eta_s": eta_s, "elapsed_s": round(elapsed, 1)}
