"""Runtime multi-core CPU and RAM budget controls."""
from __future__ import annotations

import ctypes
import gc
import json
import os
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SETTINGS_PATH = BASE_DIR / "data" / "runtime_limits.json"

_lock = threading.RLock()
_worker_budget = threading.local()
_DEFAULT_SETTINGS = {
    "multi_core": True,         # False -> forces single-core execution (1 core)
    "max_cores": 0,             # 0 = all available CPU cores; >= 1 = rendering worker budget
    "ram_limit_enabled": True,  # True = sizes caches and reduces parallelism under pressure
    "max_ram_mb": 0,            # 0 = automatic (~75% of physical RAM); >= 512 = cache budget in MB
}
_current: dict | None = None


def total_cpu_cores() -> int:
    return (getattr(os, "process_cpu_count", os.cpu_count)() or 1)


def total_ram_bytes() -> int:
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        return int(line.split()[1]) * 1024
        elif sys.platform == "win32":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullTotalPhys)
        elif sys.platform == "darwin":
            import subprocess as _sp
            out = _sp.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
            return int(out)
    except Exception:
        pass
    return 8 * 1024 * 1024 * 1024


def current_rss_bytes() -> int:
    """Current physical resident memory (RSS / Working Set) in bytes."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/status", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
        elif sys.platform == "win32":
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]
            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            hproc = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):
                return int(pmc.WorkingSetSize)
        elif sys.platform == "darwin":
            import subprocess
            return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) * 1024
        else:
            import resource
            return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)
    except Exception:
        pass
    return 0


def normalize_settings(raw: dict | None) -> dict:
    s = dict(_DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        if "multi_core" in raw:
            v = raw["multi_core"]
            s["multi_core"] = v if isinstance(v, bool) else str(v).strip().lower() not in ("0", "false", "no", "")
        if "max_cores" in raw and raw["max_cores"] not in ("", None):
            try:
                mc = int(raw["max_cores"])
            except (TypeError, ValueError, OverflowError):
                raise ValueError("max_cores must be a whole number (0 = all available)")
            if mc < 0:
                raise ValueError("max_cores cannot be negative")
            s["max_cores"] = 0 if mc == 0 else min(total_cpu_cores(), max(1, mc))
        if "ram_limit_enabled" in raw:
            v = raw["ram_limit_enabled"]
            s["ram_limit_enabled"] = v if isinstance(v, bool) else str(v).strip().lower() not in ("0", "false", "no", "")
        if "max_ram_mb" in raw and raw["max_ram_mb"] not in ("", None):
            try:
                rm = int(raw["max_ram_mb"])
            except (TypeError, ValueError, OverflowError):
                raise ValueError("max_ram_mb must be a whole number in MB (0 = auto)")
            if rm < 0:
                raise ValueError("max_ram_mb cannot be negative")
            s["max_ram_mb"] = 0 if rm == 0 else max(512, rm)
    return s


def load_settings() -> dict:
    global _current
    with _lock:
        if _current is not None:
            return dict(_current)
        data = {}
        try:
            if SETTINGS_PATH.exists():
                data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        try:
            data = normalize_settings(data)
        except ValueError:
            data = dict(_DEFAULT_SETTINGS)
        if os.environ.get("MAP_TOOL_CPU_CORES"):
            try:
                val = int(os.environ["MAP_TOOL_CPU_CORES"])
                data["multi_core"] = val > 1
                data["max_cores"] = max(1, val)
            except ValueError:
                pass
        if os.environ.get("MAP_TOOL_MAX_RAM_MB"):
            try:
                val = int(os.environ["MAP_TOOL_MAX_RAM_MB"])
                data["ram_limit_enabled"] = val > 0
                data["max_ram_mb"] = max(512, val) if val > 0 else 0
            except ValueError:
                pass
        _current = normalize_settings(data)
        return dict(_current)


def save_settings(raw: dict) -> dict:
    global _current
    with _lock:
        norm = normalize_settings({**load_settings(), **raw})
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(norm, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)
        _current = norm
    apply_all()
    return dict(norm)


def effective_cores() -> int:
    s = load_settings()
    total = total_cpu_cores()
    if not s["multi_core"]:
        return 1
    if s["max_cores"] and s["max_cores"] > 0:
        return min(total, max(1, s["max_cores"]))
    return total


def cpu_workers(items=None) -> int:
    """Worker count for SciPy queries; tiny batches do not amortize thread startup."""
    if items is not None and items < 4096:
        return 1
    n = effective_cores()
    return min(n, getattr(_worker_budget, "cores", n))


@contextmanager
def divide_workers(jobs):
    old = getattr(_worker_budget, "cores", None)
    _worker_budget.cores = max(1, cpu_workers() // jobs)
    try:
        yield
    finally:
        if old is None:
            del _worker_budget.cores
        else:
            _worker_budget.cores = old


def parallel_stages(pixels, count):
    """Conservative estimate, not a hard limit on a render's working memory."""
    n = min(effective_cores(), count)
    budget = effective_ram_bytes()
    if budget is not None:
        per_stage = max(256 * 1024 * 1024, pixels * 384)
        n = min(n, max(1, (budget - current_rss_bytes()) // per_stage))
    return n


def effective_ram_bytes() -> int | None:
    s = load_settings()
    if not s["ram_limit_enabled"]:
        return None
    if s["max_ram_mb"] and s["max_ram_mb"] > 0:
        return int(s["max_ram_mb"]) * 1024 * 1024
    # Auto: ~75% of physical RAM (at least 1 GB)
    return max(1024 * 1024 * 1024, int(total_ram_bytes() * 0.75))


def stage_cache_capacity(default_cap: int) -> int:
    """Adjusts in-memory stage LRU capacity when RAM budget is tight."""
    budget = effective_ram_bytes()
    if budget is None:
        return default_cap
    mb = budget / (1024 * 1024)
    if mb <= 4096:
        return 1
    if mb <= 8192:
        return min(default_cap, 2)
    return default_cap


def apply_cpu_limits() -> int:
    n = effective_cores()
    for var in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "BLIS_NUM_THREADS",
        "SCIPY_THREAD_COUNT",
    ):
        os.environ[var] = str(n)
    try:
        import threadpoolctl
        threadpoolctl.threadpool_limits(limits=n)
    except Exception:
        pass
    return n


def apply_ram_limits() -> int | None:
    """Scales tile LRU cache byte caps according to the configured RAM budget."""
    budget = effective_ram_bytes()
    if budget is None:
        topo_b, gmted_b, bathy_b, bm_b = 700_000_000, 600_000_000, 400_000_000, 600_000_000
    else:
        each = max(32 * 1024 * 1024, int(budget * 0.09))
        topo_b = min(700_000_000, each)
        gmted_b = min(600_000_000, each)
        bathy_b = min(400_000_000, each)
        bm_b = min(600_000_000, each)

    for mod_name, attr_limit, attr_memo, attr_lock, new_limit in (
        ("core", "TOPO_MEMO_BYTES", "_topo_memo", "_topo_lock", topo_b),
        ("gmted", "MEMO_BYTES", "_memo", "_lock", gmted_b),
        ("bathymetry", "MEMO_BYTES", "_memo", "_lock", bathy_b),
        ("colormap", "BM_MEMO_BYTES", "_memo", "_lock", bm_b),
    ):
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        setattr(mod, attr_limit, new_limit)
        memo = getattr(mod, attr_memo, None)
        lk = getattr(mod, attr_lock, None)
        if isinstance(memo, dict) and lk is not None:
            with lk:
                while sum(getattr(a, "nbytes", 0) for a in memo.values()) > new_limit and len(memo) > 0:
                    memo.popitem(last=False)
    return budget


def enforce_ram_budget(stage_caches=()):
    """Trim caches under memory pressure. The caller locks any stage caches passed in."""
    budget = effective_ram_bytes()
    if budget is None:
        return
    rss = current_rss_bytes()
    if rss <= int(budget * 0.75):
        return

    for mod_name, attr_limit, attr_memo, attr_lock in (
        ("core", "TOPO_MEMO_BYTES", "_topo_memo", "_topo_lock"),
        ("gmted", "MEMO_BYTES", "_memo", "_lock"),
        ("bathymetry", "MEMO_BYTES", "_memo", "_lock"),
        ("colormap", "BM_MEMO_BYTES", "_memo", "_lock"),
    ):
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        lim = max(16 * 1024 * 1024, int(getattr(mod, attr_limit, 64 * 1024 * 1024) * 0.25))
        memo = getattr(mod, attr_memo, None)
        lk = getattr(mod, attr_lock, None)
        if isinstance(memo, dict) and lk is not None:
            with lk:
                while sum(getattr(a, "nbytes", 0) for a in memo.values()) > lim and len(memo) > 0:
                    memo.popitem(last=False)
    gc.collect()

    if current_rss_bytes() > int(budget * 0.85):
        for cache_dict in stage_caches:
            cache_dict.clear()
        gc.collect()


def apply_all():
    apply_cpu_limits()
    apply_ram_limits()


def status() -> dict:
    s = load_settings()
    tot_ram = total_ram_bytes()
    eff_ram = effective_ram_bytes()
    rss = current_rss_bytes()
    return {
        "settings": s,
        "total_cores": total_cpu_cores(),
        "effective_cores": effective_cores(),
        "total_ram_mb": round(tot_ram / (1024 * 1024)),
        "effective_ram_mb": round(eff_ram / (1024 * 1024)) if eff_ram is not None else None,
        "rss_mb": round(rss / (1024 * 1024)),
    }
