"""Tests for multi-core CPU/RAM limits and Generate All (excluding HOI4 mod export)."""
import sys
import tempfile
import threading
import time
import unittest
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import app
import render_progress
import runtime_limits


class RuntimeLimitsAndGenerateAllTests(unittest.TestCase):
    def test_station_download_uses_the_catalogue_loader_path(self):
        stations = app.antarctic_bases
        resource = next(r for r in app.DOWNLOAD_RESOURCES if r["id"] == stations.COMNAP_RESOURCE)
        entry, = resource["files"]
        self.assertEqual(app._local_path(resource["id"], entry["filename"]), stations.COMNAP_CSV_PATH)
        self.assertEqual(entry["url"], stations.COMNAP_CSV_URL)

    def test_runtime_limits_normalization_and_cores(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_file = Path(tmp) / "runtime_limits.json"
            with patch.object(runtime_limits, "SETTINGS_PATH", settings_file), \
                 patch.object(runtime_limits, "_current", None), \
                 patch.object(runtime_limits, "apply_all"), \
                 patch.object(runtime_limits, "total_cpu_cores", return_value=16):
                st = runtime_limits.save_settings({
                    "multi_core": False,
                    "max_cores": 8,
                    "ram_limit_enabled": True,
                    "max_ram_mb": 4096,
                })
                self.assertFalse(st["multi_core"])
                self.assertEqual(runtime_limits.effective_cores(), 1)
                self.assertEqual(runtime_limits.cpu_workers(), 1)
                self.assertEqual(runtime_limits.effective_ram_bytes(), 4096 * 1024 * 1024)
                self.assertEqual(runtime_limits.stage_cache_capacity(4), 1)

                st2 = runtime_limits.save_settings({
                    "multi_core": True,
                    "max_cores": 6,
                    "ram_limit_enabled": False,
                    "max_ram_mb": 0,
                })
                self.assertTrue(st2["multi_core"])
                self.assertEqual(runtime_limits.effective_cores(), 6)
                self.assertIsNone(runtime_limits.effective_ram_bytes())
                self.assertEqual(runtime_limits.stage_cache_capacity(4), 4)
                with runtime_limits.divide_workers(3):
                    self.assertEqual(runtime_limits.cpu_workers(), 2)
                self.assertEqual(runtime_limits.cpu_workers(500), 1)

    def test_memory_pressure_reduces_parallel_layers(self):
        gb = 1024 ** 3
        with patch.object(runtime_limits, "effective_cores", return_value=8), \
             patch.object(runtime_limits, "effective_ram_bytes", return_value=4 * gb), \
             patch.object(runtime_limits, "current_rss_bytes", return_value=gb):
            self.assertEqual(runtime_limits.parallel_stages(4096 * 3072, 4), 1)
            self.assertEqual(runtime_limits.parallel_stages(1024 * 512, 4), 4)

    def test_api_runtime_get_and_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_file = Path(tmp) / "runtime_limits.json"
            with patch.object(runtime_limits, "SETTINGS_PATH", settings_file), \
                 patch.object(runtime_limits, "_current", None), \
                 patch.object(runtime_limits, "apply_all"), \
                 patch.object(runtime_limits, "total_cpu_cores", return_value=12):
                client = app.app.test_client()
                r0 = client.get("/api/runtime")
                self.assertEqual(r0.status_code, 200)
                data0 = r0.get_json()
                self.assertEqual(data0["total_cores"], 12)
                self.assertEqual(data0["effective_cores"], 12)

                r1 = client.post("/api/runtime", json={
                    "multi_core": True,
                    "max_cores": 4,
                    "ram_limit_enabled": True,
                    "max_ram_mb": 6144,
                })
                self.assertEqual(r1.status_code, 200)
                data1 = r1.get_json()
                self.assertEqual(data1["effective_cores"], 4)
                self.assertEqual(data1["effective_ram_mb"], 6144)
                self.assertEqual(client.post("/api/runtime", json=[]).status_code, 400)
                self.assertEqual(client.post("/api/runtime", json={"max_cores": 0}).get_json()["effective_ram_mb"], 6144)

    def test_parallel_render_progress_scopes(self):
        barrier = threading.Barrier(2)
        snapshots = []

        def worker(stage):
            with render_progress.scope(stage):
                barrier.wait(timeout=2.0)
                snapshots.append(render_progress.snapshot())
                barrier.wait(timeout=2.0)

        t1 = threading.Thread(target=worker, args=("rivers",))
        t2 = threading.Thread(target=worker, args=("heightmap",))
        with patch.object(render_progress, "_save"):
            t1.start()
            t2.start()
            t1.join(timeout=3.0)
            t2.join(timeout=3.0)

        self.assertEqual(len(snapshots), 2)
        for snap in snapshots:
            self.assertTrue(snap["active"])
            self.assertIn("Rivers", snap["label"])
            self.assertIn("Heightmap", snap["label"])
        self.assertFalse(render_progress.snapshot()["active"])

    def test_requests_share_a_stage_failure_and_can_retry(self):
        wait_started, compute_started, finish = threading.Event(), threading.Event(), threading.Event()
        mem = OrderedDict()

        class TrackedFuture(Future):
            def result(self, *args, **kwargs):
                wait_started.set()
                return super().result(*args, **kwargs)

        def failing():
            compute_started.set()
            if not finish.wait(2):
                raise AssertionError("second request never arrived")
            raise ValueError("failed render")

        def get(compute):
            with app._render_lock:
                return app._stage_get(mem, 2, "test_stage", "key", compute)

        with patch.object(app, "Future", TrackedFuture), \
             patch.object(app.result_cache, "load", return_value=None), \
             patch.object(app.result_cache, "save"), \
             patch.object(render_progress, "_save"), \
             ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(get, failing)
            self.assertTrue(compute_started.wait(2))
            second = pool.submit(get, lambda: self.fail("duplicate render"))
            self.assertTrue(wait_started.wait(2))
            finish.set()
            for job in (first, second):
                with self.assertRaisesRegex(ValueError, "failed render"):
                    job.result(timeout=2)
            self.assertEqual(get(lambda: "success"), "success")
            self.assertNotIn(("test_stage", "key"), app._inflight_stages)

    def test_independent_stage_computations_can_overlap(self):
        concurrent = threading.Barrier(2)

        def get(k):
            def compute():
                concurrent.wait(timeout=3)
                return k

            with app._render_lock:
                return app._stage_get(OrderedDict(), 2, "test_stage", k, compute)

        with patch.object(app.result_cache, "load", return_value=None), \
             patch.object(app.result_cache, "save"), patch.object(render_progress, "_save"), \
             ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(get, k) for k in ("a", "b")]
            self.assertEqual([job.result(timeout=4) for job in jobs], ["a", "b"])

    def test_generate_all_runs_all_map_stages_except_hoi4_mod(self):
        called = []

        def stub(name, ret=None):
            def _fn(*args, **kwargs):
                called.append(name)
                return ret
            return _fn

        client = app.app.test_client()
        with patch.object(app, "_render_detailed_from_args", side_effect=stub("countries", (None, {}, {}))), \
             patch.object(app, "_eez_overlay", side_effect=stub("eez", (None, {"available": False}))), \
             patch.object(app, "_rivers_from_args", side_effect=stub("rivers", (None, {"available": True}, {}, None))), \
             patch.object(app.core, "elevation_available", return_value=True), \
             patch.object(app, "_heightmap_from_args", side_effect=stub("heightmap", (None, {"available": True}, {}, None, None, None))), \
             patch.object(app.cities, "available", return_value=True), \
             patch.object(app, "_cities_from_args", side_effect=stub("cities", (None, {}, {}))), \
             patch.object(app.landcover, "available", return_value=True), \
             patch.object(app.landcover, "pyramid_ready", return_value=True), \
             patch.object(app, "_terrain_from_args", side_effect=stub("terrain", (None, {}, {}, None))), \
             patch.object(app.colormap, "available", return_value=True), \
             patch.object(app, "_colormap_from_args", side_effect=stub("colormap", (None, {}))), \
             patch.object(app.states, "level_index", return_value={}), \
             patch.object(app, "_states_from_args", side_effect=stub("states", (None, {}, {}))), \
             patch.object(app, "_provinces_from_args", side_effect=stub("provinces", (None, {}, "", {}, "", {}, None))), \
             patch.object(app, "_strategic_from_args", side_effect=stub(
                 "strategic", ({}, {"check": {"ok": False, "sea_regions_fractioned": [(1, 2)]}}, None, None, None, 1))), \
             patch.object(app.hoi4mod, "build_mod", side_effect=AssertionError("build_mod must NOT be called")):

            resp = client.post("/api/generate_all?tags=CHL&eez=1")
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.get_json()["started"])

            deadline = time.time() + 5.0
            status = None
            while time.time() < deadline:
                status = client.get("/api/generate_all/status").get_json()
                if status["state"] in ("done", "error"):
                    break
                time.sleep(0.05)

            self.assertIsNotNone(status)
            self.assertEqual(status["state"], "done", msg=status.get("error"))
            self.assertEqual(
                set(status["completed"]),
                {"countries", "rivers", "heightmap", "cities", "terrain", "colormap", "states", "provinces", "strategic"},
            )
            self.assertIn("eez", called)
            self.assertIn("EEZ overlay (EEZ data missing)", status["skipped"])
            self.assertEqual(status["warnings"], ["Strategic region validation: sea regions fractioned: 1"])

    def test_generate_all_cannot_run_during_export(self):
        with patch.object(app, "_export_job", {"state": "running"}):
            self.assertEqual(app.app.test_client().post("/api/generate_all").status_code, 409)


if __name__ == "__main__":
    unittest.main()
