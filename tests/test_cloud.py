import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image

from app_runtime.cloud_server import create_app
from app_runtime import cloud_server, core, server


class CloudFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name)
        import modal_app
        self.spend = {}
        self.patches = [patch.object(cloud_server, "OUTPUTS_DIR", self.output),
                        patch.object(server, "OUTPUTS_DIR", self.output),
                        # Thumbnails of test images must never land in the real outputs/thumbs folder.
                        patch.object(cloud_server, "THUMBS_DIR", self.output / "thumbs"),
                        patch.object(server, "THUMBS_DIR", self.output / "thumbs"),
                        patch.object(modal_app, "spend", self.spend)]
        for p in self.patches:
            p.start()
        self.jobs, self.usage, self.submissions = {}, {}, []
        self.commits = []
        self.app = self.make_app(lambda key, payload: self.submissions.append((key, payload)))
        self.client = TestClient(self.app)
        self.client.auth = ("studio", "test-password")
        buffer = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(buffer, format="PNG")
        self.payload = {"image_base64": base64.b64encode(buffer.getvalue()).decode(),
                        "model_id": "tuymans_sdxl", "lora_id": "none", "num_images": 1}

    def make_app(self, submit, monthly_limit=2, **options):
        return create_app(jobs=self.jobs, usage=self.usage, submit=submit,
                          refresh=lambda: None, commit=lambda: self.commits.append(True),
                          username="studio", password="test-password", monthly_limit=monthly_limit, **options)

    def test_picker_upload_needs_only_the_ticket(self):
        token = "t" * 43
        public = TestClient(self.app)
        self.assertEqual(public.post("/api/picker", json={"token": token}).status_code, 401)
        self.assertEqual(self.client.post("/api/picker", json={"token": token}).status_code, 200)
        image = base64.b64decode(self.payload["image_base64"])
        self.assertEqual(public.post(f"/pick/{token}/file", content=image).status_code, 200)
        self.assertEqual(public.post(f"/pick/{token}/done").status_code, 200)
        self.assertEqual(public.get(f"/api/picker/{token}").status_code, 401)
        self.assertEqual(public.get(f"/pick/{token}/file").status_code, 401)  # only POST is open
        self.assertEqual(public.post("/pick/x/other").status_code, 401)
        self.assertEqual(self.client.get(f"/api/picker/{token}/files/0").content, image)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp.cleanup()

    def test_auth_protects_generation_and_gallery(self):
        client = TestClient(self.app)
        for method, path in [("get", "/api/library"), ("post", "/api/generate"), ("get", "/library/x.png")]:
            self.assertEqual(getattr(client, method)(path).status_code, 401)
        self.assertEqual(len(self.submissions), 0)

    def test_unauthenticated_writes_are_rejected_but_health_and_login_stay_public(self):
        client = TestClient(self.app)
        source = {"image_base64": self.payload["image_base64"]}
        writes = [("post", "/api/generate-batch", {"json": {"inputs": [source]}}),
                  ("post", "/api/atelier-batch", {"json": {"model_ids": ["hofmann_sdxl"], "count": 1}}),
                  ("post", "/api/library/x", {}), ("delete", "/api/library/x", {}),
                  ("put", "/api/library/order", {"json": {"ids": []}})]
        for method, path, kwargs in writes:
            self.assertEqual(getattr(client, method)(path, **kwargs).status_code, 401, path)
        client.auth = ("studio", "wrong")
        self.assertEqual(client.post("/api/generate-batch", json={"inputs": [source]}).status_code, 401)
        self.assertEqual(self.submissions, [])
        self.assertEqual(self.usage, {})
        public = TestClient(self.app)
        self.assertEqual(public.get("/health").status_code, 200)
        self.assertEqual(public.get("/login").status_code, 200)

    def test_enabled_auth_refuses_to_start_without_credentials(self):
        for username, password in ((None, None), ("studio", ""), ("", "secret")):
            with self.assertRaises(ValueError):
                create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=lambda: None,
                           commit=lambda: None, username=username, password=password)

    def test_monthly_limit_and_job_cap_come_from_optional_env(self):
        from app_runtime.cloud_server import optional_int_env
        with patch.dict("os.environ", {"MONTHLY_IMAGE_LIMIT": ""}):
            self.assertIsNone(optional_int_env("MONTHLY_IMAGE_LIMIT"))
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(optional_int_env("MAX_JOBS_PER_REQUEST", 64), 64)
        with patch.dict("os.environ", {"MONTHLY_IMAGE_LIMIT": "300"}):
            self.assertEqual(optional_int_env("MONTHLY_IMAGE_LIMIT"), 300)
        for bad in ("0", "-5", "many"):
            with patch.dict("os.environ", {"MONTHLY_IMAGE_LIMIT": bad}), self.assertRaises(ValueError):
                optional_int_env("MONTHLY_IMAGE_LIMIT")

    def test_monthly_limit_returns_429_for_atelier_without_submitting(self):
        response = self.client.post("/api/atelier-batch", json={"model_ids": ["hofmann_sdxl"], "count": 3,
            "settings": {"atelier_mode": "subject", "atelier_theme": "face", "seed": 1}})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.submissions, [])
        self.assertEqual(self.usage, {})

    def test_per_request_job_cap_rejects_oversized_batches_before_gpu(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)),
                                          monthly_limit=None, max_jobs_per_request=4))
        client.auth = self.client.auth
        source = {"image_base64": self.payload["image_base64"]}
        self.assertEqual(client.post("/api/generate-batch", json={"inputs": [source] * 5}).status_code, 413)
        self.assertEqual(client.post("/api/generate-batch", json={"inputs": [source] * 2, "settings": {"num_images": 3}}).status_code, 413)
        atelier = {"atelier_mode": "subject", "atelier_theme": "face", "seed": 1}
        self.assertEqual(client.post("/api/atelier-batch", json={"model_ids": ["hofmann_sdxl", "tuymans_modal_2400"],
                                                                  "count": 3, "settings": atelier}).status_code, 413)
        self.assertEqual(self.submissions, [])
        self.assertEqual(self.usage, {})
        self.assertEqual(client.post("/api/generate-batch", json={"inputs": [source] * 2, "settings": {"num_images": 2}}).status_code, 200)
        self.assertEqual(len(self.submissions), 4)

    def test_reimagine_batch_stores_the_source_and_queues_one_job_per_variation(self):
        response = self.client.post("/api/generate-batch", json={
            "inputs": [{"image_base64": self.payload["image_base64"], "name": "photo.png"}],
            "settings": {"generation_type": "reimagine", "num_images": 2, "noise_level": 150, "steps": 20, "cfg": 10, "seed": 5}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.submissions), 2)
        for index, (_, payload) in enumerate(self.submissions):
            self.assertEqual((payload["generation_type"], payload["model_id"], payload["noise_level"], payload["seed"]),
                             ("reimagine", "sd21_unclip", 150, 5 + index))
            self.assertTrue((self.output / payload["source_file"]).is_file())
            self.assertEqual(payload["image_base64"], "")
        self.assertTrue(all(job["generation_type"] == "reimagine" for job in self.jobs.values() if "generation_type" in job))

    def test_options_report_the_nano_models_known_to_the_job_function(self):
        models = [{"id": "nano-pro", "title": "Nano Pro", "available": True, "missing": None}]
        client = TestClient(self.make_app(lambda key, payload: None, nano_models=lambda: models))
        client.auth = self.client.auth
        self.assertEqual(client.get("/api/options").json()["nano_models"], models)
        def broken():
            raise RuntimeError("job function unreachable")
        client = TestClient(self.make_app(lambda key, payload: None, nano_models=broken))
        client.auth = self.client.auth
        response = client.get("/api/options")
        self.assertEqual(response.status_code, 200)  # a dead job function must not take the studio's options down
        self.assertTrue(all(not item["available"] for item in response.json()["nano_models"]))

    def test_vari_and_collage_batches_are_one_job_per_model_run(self):
        for kind in ("vari", "collage"):
            self.submissions.clear()
            response = self.client.post("/api/generate-batch", json={
                "inputs": [{"image_base64": self.payload["image_base64"], "name": "photo.png"}],
                "settings": {"generation_type": kind, "nano_model": "gpt", "nano_distance": "far", "num_images": 1, "prompt": "x"}})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(self.submissions), 1)  # one model run, one job (variants are made inside it)
            _, payload = self.submissions[0]
            self.assertEqual((payload["generation_type"], payload["nano_model"], payload["nano_distance"], payload["num_images"]), (kind, "gpt", "far", 1))
            self.assertTrue((self.output / payload["source_file"]).is_file())

    def test_login_cookie_and_tamper_rejection(self):
        client = TestClient(self.app, base_url="https://studio.test")
        self.assertEqual(client.get("/login").status_code, 200)
        bad = client.post("/login", data={"username": "studio", "password": "wrong"})
        self.assertEqual(bad.status_code, 401)
        good = client.post("/login", data={"username": "studio", "password": "test-password"}, follow_redirects=False)
        self.assertEqual(good.status_code, 303)
        self.assertIn("HttpOnly", good.headers["set-cookie"])
        self.assertIn("Secure", good.headers["set-cookie"])
        self.assertEqual(client.get("/api/options").status_code, 200)
        client.cookies.set("studio_session", "0.tampered")
        self.assertEqual(client.get("/api/options").status_code, 401)

    def test_monthly_usage_persists_independently_of_job_dict(self):
        from app_runtime.cloud_server import VolumeUsage
        from unittest.mock import Mock
        path = self.output / "usage.json"
        ledger = VolumeUsage(path, Mock())
        ledger["2026-10"] = 100
        self.assertEqual(VolumeUsage(path, Mock()).get("2026-10"), 100)

    def test_usage_reads_come_from_memory_but_writes_reload_first(self):
        from app_runtime.cloud_server import VolumeUsage
        from unittest.mock import Mock
        volume = Mock()
        ledger = VolumeUsage(self.output / "usage-cache.json", volume)
        for _ in range(5):
            ledger.get("2026-11")
        self.assertEqual(volume.reload.call_count, 1)
        ledger["2026-11"] = 3
        self.assertEqual(volume.reload.call_count, 2)
        self.assertEqual(ledger.get("2026-11"), 3)
        self.assertEqual(volume.reload.call_count, 2)

    def test_background_commit_answers_first_and_commits_once_shortly_after(self):
        import time as _time
        from app_runtime.cloud_server import create_app
        commits = []
        app = create_app(jobs={}, usage={}, submit=lambda *a, **k: None, refresh=lambda: None,
                         commit=lambda: (_time.sleep(0.3), commits.append(True)),
                         username=None, password=None, auth_enabled=False, background_commit=True)
        client = TestClient(app)
        started = _time.monotonic()
        client.put("/api/library/order", json={"ids": []})
        client.put("/api/library/order", json={"ids": []})
        self.assertLess(_time.monotonic() - started, 0.3)
        _time.sleep(1.5)
        self.assertEqual(len(commits), 1)

    def test_public_frontend_refresh_never_reuses_equal_size_build(self):
        import os
        frontend = self.output / "frontend"
        frontend.mkdir()
        index = frontend / "index.html"
        index.write_text('<html>build-one</html>')
        os.utime(index, (1000, 1000))
        app = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=lambda: None,
                         commit=lambda: None, username=None, password=None,
                         auth_enabled=False, frontend_dir=str(frontend))
        client = TestClient(app)
        first = client.get("/")
        self.assertEqual(first.headers["cache-control"], "no-store")
        index.write_text('<html>build-two</html>')
        os.utime(index, (1000, 1000))
        second = client.get("/", headers={"if-none-match": "*", "if-modified-since": "Wed, 21 Oct 2037 07:28:00 GMT"})
        self.assertEqual(second.status_code, 200)
        self.assertIn('build-two', second.text)
        self.assertNotIn('etag', second.headers)

    def test_options_and_polling_do_not_submit_gpu(self):
        data = self.client.get("/api/options").json()
        self.assertTrue({"tuymans_sdxl", "tuy_small", "hofmann_sdxl", "sdxl_base", "hofmann_sdxl", "tuymans_sdxl", "tuymans_modal_2400"}.issubset({item["id"] for item in data["models"]}))
        self.assertEqual(len(data["loras"]), 3)
        self.assertEqual(self.client.get("/api/jobs/missing").status_code, 404)
        self.assertEqual(len(self.submissions), 0)

    def test_multiple_checkpoints_keep_inputs_separate_and_seeds_comparable(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None))
        client.auth = ("studio", "test-password")
        for model in ("hofmann_sdxl", "tuymans_sdxl", "tuymans_modal_2400"):
            response = client.post("/api/generate-batch", json={
                "inputs": [{"name": name, "image_base64": self.payload["image_base64"]} for name in ("first.png", "second.png")],
                "settings": {"model_id": model, "num_images": 2, "seed": 4294967295},
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.json()["jobs"]), 4)
        self.assertEqual(len(self.submissions), 12)
        for model in ("hofmann_sdxl", "tuymans_sdxl", "tuymans_modal_2400"):
            for name in ("first.png", "second.png"):
                payloads = [payload for _, payload in self.submissions if payload["model_id"] == model and payload["source_name"] == name]
                self.assertEqual([payload["seed"] for payload in payloads], [4294967295, 0])
                self.assertTrue(all(payload["num_images"] == 1 for payload in payloads))

    def test_atelier_queues_independent_reproducible_model_streams(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None))
        client.auth = ("studio", "test-password")
        response = client.post("/api/atelier-batch", json={"model_ids": ["hofmann_sdxl", "tuymans_modal_2400"], "count": 3,
            "settings": {"atelier_mode": "subject", "atelier_theme": "face", "seed": 231020, "cfg": .5, "steps": 28}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["jobs"]), 6)
        self.assertEqual(list(self.output.glob('source_*')), [])
        payloads = [payload for _, payload in self.submissions]
        self.assertEqual(len({p["seed"] for p in payloads}), 6)
        from app_runtime.atelier import subject_for
        for payload in payloads:
            self.assertEqual(payload["source_name"], subject_for(payload["seed"], "face")[1])
            self.assertEqual(payload["cfg"], .5)
            self.assertFalse(payload["image_base64"])
        # A later transport chunk must continue each model's stream independently.
        response = client.post("/api/atelier-batch", json={"model_ids": ["tuymans_modal_2400", "hofmann_sdxl"], "count": 1,
            "settings": {"atelier_mode": "subject", "atelier_theme": "face", "seed": 231022}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual({p["model_id"]: p["seed"] for _, p in self.submissions[-2:]},
                         {p["model_id"]: p["seed"] for p in payloads[-2:]})
        for invalid in ({"model_ids":["sdxl_base"]}, {"count":9}, {"settings":{"atelier_mode":"missing"}}):
            rejected = client.post("/api/atelier-batch", json={"model_ids":["hofmann_sdxl"], "count":1, **invalid})
            self.assertEqual(rejected.status_code,422)
        self.assertEqual(len(self.submissions),8)
        # Every study of one click shares one batch id (sent or generated), so siblings can be compared later.
        self.assertEqual(len({p["batch_id"] for p in payloads}), 1)
        client.post("/api/atelier-batch", json={"model_ids": ["hofmann_sdxl"], "count": 2, "batch_id": "ab<c>-1",
            "settings": {"atelier_mode": "subject", "atelier_theme": "face", "seed": 5}})
        self.assertEqual({p["batch_id"] for _, p in self.submissions[-2:]}, {"abc-1"})

    def test_archive_fusion_validates_source_before_submitting_and_keeps_models_independent(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None))
        client.auth = ("studio", "test-password")
        request = {"model_ids": ["tuymans_modal_2400", "hofmann_sdxl"], "count": 1,
                   "settings": {"atelier_mode": "archive", "atelier_archive": "hofmann", "seed": 123,
                                "denoise": .55, "cfg": .5, "steps": 28}}
        with patch("app_runtime.archives.reference_for", side_effect=ValueError("Missing reference")):
            self.assertEqual(client.post("/api/atelier-batch", json=request).status_code, 422)
        self.assertEqual(self.submissions, [])
        with patch("app_runtime.archives.reference_for", return_value=({"name":"Julius Hofmann"}, {"filename":"painting.png"}, Path("painting.png"))), \
             patch("app_runtime.archives.pick_reference", return_value=({"name":"Julius Hofmann"}, {"filename":"painting.png"})) as picked:
            response = client.post("/api/atelier-batch", json=request)
        self.assertEqual(picked.call_count, 2)  # one title per planned study, without reading or hashing the files
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.submissions), 2)
        pair = [payload for _, payload in self.submissions]
        self.assertEqual([p["model_id"] for p in pair], request["model_ids"])
        self.assertTrue(all(p["atelier_archive"] == "hofmann" and p["steps"] == 28 and p["denoise"] == .55 for p in pair))
        self.assertNotEqual(pair[0]["seed"], pair[1]["seed"])

    def test_random_ratios_are_varied_reproducible_and_independent(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None))
        client.auth = ("studio", "test-password")
        request = {"model_ids": ["tuymans_modal_2400", "hofmann_sdxl"], "count": 8,
                   "settings": {"atelier_mode":"noise", "atelier_ratio":"random", "seed":20261020}}
        self.assertEqual(client.post("/api/atelier-batch", json=request).status_code, 200)
        first = [p for _,p in self.submissions]
        self.assertGreater(len({(p["width"],p["height"]) for p in first}), 1)
        self.assertEqual(len({p["seed"] for p in first}), 16)
        self.assertEqual(client.post("/api/atelier-batch", json=request).status_code, 200)
        self.assertEqual([(p["width"],p["height"]) for p in first], [(p["width"],p["height"]) for _,p in self.submissions[16:]])
        request["settings"]["atelier_ratio"] = "bad"
        self.assertEqual(client.post("/api/atelier-batch", json=request).status_code, 422)

    def test_batch_variant_seeds_and_engine_options_survive_gateway(self):
        settings = {**self.payload, "num_images": 3, "seed": 4294967295,
                    "render_mode": "detail", "detail_steps": 8, "scale": 2}
        self.app = self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None)
        self.client = TestClient(self.app); self.client.auth = ("studio", "test-password")
        response = self.client.post("/api/generate-batch", json={
            "inputs": [{"image_base64": self.payload["image_base64"], "name": "test.png"}], "settings": settings})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["seed"] for _, p in self.submissions], [4294967295, 0, 1])
        self.assertTrue(all(p["render_mode"] == "detail" and p["detail_steps"] == 8 for _, p in self.submissions))

    def test_invalid_input_does_not_allocate_gpu_or_quota(self):
        for payload in [{}, {**self.payload, "model_id": "missing"}, {**self.payload, "image_base64": "invalid"}]:
            self.assertEqual(self.client.post("/api/generate", json=payload).status_code, 422)
        self.assertEqual(self.usage, {})
        self.assertEqual(self.submissions, [])

    def test_modes_reject_mixed_checkpoint_lora_before_gpu(self):
        invalid = [
            {**self.payload, "lora_id": "lora_tuymans_sdxl"},
            {**self.payload, "model_id": "sdxl_base", "lora_id": "none"},
        ]
        for payload in invalid:
            self.assertEqual(self.client.post("/api/generate", json=payload).status_code, 422)
        self.assertEqual(self.submissions, [])
        valid = {**self.payload, "model_id": "sdxl_base", "lora_id": "lora_hofmann_sdxl"}
        self.assertEqual(self.client.post("/api/generate", json=valid).status_code, 200)
        self.assertEqual(self.submissions[0][1]["model_id"], "sdxl_base")
        self.assertEqual(self.submissions[0][1]["lora_id"], "lora_hofmann_sdxl")

    def test_quota_and_shared_job_survive_new_gateway(self):
        first = self.client.post("/api/generate", json={**self.payload, "num_images": 2})
        self.assertEqual(first.status_code, 200)
        job_id = first.json()["job_id"]
        client = TestClient(self.make_app(lambda *_: None))
        client.auth = self.client.auth
        self.assertEqual(client.get(f"/api/jobs/{job_id}").json()["status"], "queued")
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 429)
        self.assertEqual(len(self.submissions), 1)

    def test_submission_failure_rolls_back_quota(self):
        def fail(*_):
            raise RuntimeError("offline")
        client = TestClient(self.make_app(fail)); client.auth = self.client.auth
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 503)
        self.assertEqual(sum(self.usage.values()), 0)
        self.assertEqual(self.jobs, {})

    def test_worker_persists_gallery_without_inline_base64(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["test-job"] = {"id": "test-job", "status": "queued", "logs": []}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch.dict("os.environ", {"IMG2IMG_DEMO_MODE": "true"}):
            modal_app.generate_job("test-job", self.payload)
        job = self.jobs["test-job"]
        self.assertEqual(job["status"], "completed")
        image = job["result"]["images"][0]
        self.assertNotIn("image_base64", image)
        self.assertEqual(self.client.get(image["url"]).status_code, 200)
        self.assertEqual(len(self.client.get("/api/history").json()["items"]), 1)
        # New outputs start on the canvas only; they enter the library after an explicit save.
        self.assertEqual(len(self.client.get("/api/library").json()["items"]), 0)
        self.assertEqual(self.client.post(f'/api/library/{image["id"]}').status_code, 200)
        self.assertEqual(len(self.client.get("/api/library").json()["items"]), 1)
        self.assertEqual(self.client.delete(f'/api/library/{image["id"]}').status_code, 200)
        self.assertEqual(self.client.get("/api/history").json()["items"], [])
        self.assertEqual(self.client.get("/api/library").json()["items"], [])
        self.assertEqual(self.client.post(f'/api/library/{image["id"]}').status_code, 200)
        self.assertEqual(len(self.client.get("/api/history").json()["items"]), 1)
        self.assertEqual(len(self.client.get("/api/library").json()["items"]), 1)
        self.assertEqual(len(self.commits), 3)

    def test_worker_failure_visible_after_gateway_restart(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["test-job"] = {"id": "test-job", "status": "queued", "logs": []}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch("app_runtime.core.generate", side_effect=RuntimeError("model unavailable")):
            with self.assertRaisesRegex(RuntimeError, "model unavailable"):
                modal_app.generate_job("test-job", self.payload)
        self.assertEqual(self.jobs["test-job"]["status"], "failed")
        self.assertIn("model unavailable", self.jobs["test-job"]["error"]["detail"])

    def test_incremental_images_visible_while_running_without_duplicate_saves(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["stream-job"] = {"id": "stream-job", "status": "queued", "logs": []}
        image = {"image_base64": self.payload["image_base64"], "width": 64, "height": 64, "format": "png"}
        meta = {"model_id": "tuymans_sdxl", "lora_id": "none", "demo_mode": False}
        volume = Mock()
        committed_files = set()
        def commit_files():
            self.assertNotEqual(self.jobs["stream-job"]["status"], "completed")
            committed_files.update(path.name for path in self.output.glob("*"))
        volume.commit.side_effect = commit_files
        def fake_generate(payload, progress_callback, image_callback):
            for count in (1, 2):
                image_callback(image, meta)
                live = self.jobs["stream-job"]
                self.assertEqual(live["status"], "running")
                self.assertEqual(len(live["partial_images"]), count)
                self.assertEqual(volume.commit.call_count, count)
                self.assertIn(live["partial_images"][-1]["filename"], committed_files)
                # Each saved image carries a real elapsed-time figure for the cost readout.
                # A stubbed generator finishes instantly, so only the type is asserted here.
                self.assertIsInstance(live["partial_images"][-1]["settings"]["worker_seconds"], float)
                self.assertEqual(self.client.get(live["partial_images"][-1]["url"]).status_code, 200)
            return {"images": [image, image], "meta": meta}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", volume), patch("app_runtime.core.generate", side_effect=fake_generate):
            modal_app.generate_job("stream-job", self.payload)
        self.assertEqual(self.jobs["stream-job"]["status"], "completed")
        self.assertEqual(len(self.jobs["stream-job"]["result"]["images"]), 2)
        self.assertEqual(len(self.client.get("/api/history").json()["items"]), 2)
        self.assertEqual(len(self.client.get("/api/library").json()["items"]), 0)

    def test_source_is_committed_before_submission_and_commit_failure_does_not_enqueue(self):
        from unittest.mock import Mock
        committed_sources = set()
        def commit_sources():
            committed_sources.update(path.name for path in self.output.glob("source_*.png"))
        def submit(job_id, payload):
            self.assertIn(Path(payload["source_url"]).name, committed_sources)
            self.submissions.append((job_id, payload))
        commit = Mock(side_effect=commit_sources)
        app = create_app(jobs=self.jobs, usage=self.usage, submit=submit, refresh=lambda: None,
                         commit=commit, username=None, password=None, auth_enabled=False)
        client = TestClient(app)
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 200)
        self.assertEqual(commit.call_count, 1)
        self.assertEqual(len(self.submissions), 1)
        # Reused sources are confirmed too, including retries after a failed commit.
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 200)
        self.assertEqual(commit.call_count, 2)
        self.jobs.clear(); self.usage.clear(); self.submissions.clear()
        commit.side_effect = RuntimeError("storage unavailable")
        failed = TestClient(app, raise_server_exceptions=False).post("/api/generate", json=self.payload)
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(self.jobs, {})
        self.assertEqual(sum(self.usage.values()), 0)  # the reservation was handed back
        self.assertEqual(self.submissions, [])
        commit.side_effect = commit_sources
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 200)
        self.assertEqual(commit.call_count, 4)
        self.assertEqual(len(self.submissions), 1)

    def test_worker_never_publishes_images_when_volume_commit_fails(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["failed-commit"] = {"id": "failed-commit", "status": "queued", "logs": []}
        image = {"image_base64": self.payload["image_base64"], "format": "png"}
        meta = {"model_id": "tuymans_sdxl"}
        volume = Mock()
        volume.commit.side_effect = RuntimeError("storage unavailable")
        for incremental in (True, False):
            self.jobs["failed-commit"] = {"id": "failed-commit", "status": "queued", "logs": []}
            def generate(payload, progress_callback, image_callback):
                if incremental:
                    image_callback(image, meta)
                return {"images": [image], "meta": meta}
            with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", volume), patch("app_runtime.core.generate", side_effect=generate):
                with self.assertRaisesRegex(RuntimeError, "storage unavailable"):
                    modal_app.generate_job("failed-commit", self.payload)
            self.assertEqual(self.jobs["failed-commit"]["status"], "failed")
            self.assertNotIn("partial_images", self.jobs["failed-commit"])
            self.assertNotIn("result", self.jobs["failed-commit"])

    def test_missing_cloud_asset_refreshes_even_within_polling_cache_interval(self):
        from unittest.mock import Mock
        def reveal_file():
            Image.new("RGB", (64, 64), "blue").save(self.output / "new.png")
        refresh = Mock()
        app = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=refresh,
                         commit=lambda: None, username=None, password=None, auth_enabled=False)
        client = TestClient(app)
        client.get("/api/history")
        refresh.side_effect = reveal_file
        self.assertEqual(client.get("/library/new.png").status_code, 200)
        self.assertEqual(refresh.call_count, 2)

    def test_local_thumbnail_route_returns_real_webp_and_supports_head(self):
        Image.new("RGB", (1200, 800), "red").save(self.output / "local.png")
        with patch.object(server, "THUMBS_DIR", self.output / "thumbs"):
            client = TestClient(server.app)
            response = client.get("/thumb/local.webp")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "image/webp")
            with Image.open(io.BytesIO(response.content)) as image:
                self.assertEqual(image.size, (server.THUMB_WIDTH, round(800 * server.THUMB_WIDTH / 1200)))
            head = client.head("/thumb/local.webp")
            self.assertEqual(head.status_code, 200)
            self.assertEqual(head.content, b"")
            self.assertEqual(int(head.headers["content-length"]), len(response.content))
            self.assertEqual(client.get("/thumb/missing.webp").status_code, 404)
            self.assertEqual(client.get("/thumb/local.png").status_code, 404)
            with patch("app_runtime.archives.archive_options", return_value=[]):
                self.assertEqual(client.get("/api/options").json()["archives"], [])

    def test_img2img_progress_uses_actual_denoising_steps(self):
        from app_runtime.core import build_step_callback
        from types import SimpleNamespace
        updates = []
        callback = build_step_callback(lambda value, message: updates.append((value, message)), 0.35, 2, 0, 25)
        state = {}
        self.assertIs(callback(SimpleNamespace(num_timesteps=11), 10, None, state), state)
        self.assertAlmostEqual(updates[-1][0], 0.625)
        self.assertEqual(updates[-1][1], "Image 1/2: step 11/11")

    def test_batch_ten_inputs_remain_independent_and_reserve_twenty_outputs(self):
        inputs = [{"name": f"source-{i}.png", "image_base64": self.payload["image_base64"]} for i in range(10)]
        buffer = io.BytesIO(); Image.new("RGB", (80, 64), "blue").save(buffer, format="PNG")
        inputs[1]["image_base64"] = base64.b64encode(buffer.getvalue()).decode()
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=20))
        client.auth = self.client.auth
        settings = {"model_id": "tuymans_sdxl", "num_images": 2}
        response = client.post("/api/generate-batch", json={"inputs": inputs, "settings": settings})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["jobs"]), 20)
        self.assertEqual(len(self.submissions), 20)
        for index, (_, payload) in enumerate(self.submissions):
            # Slim payload: the worker gets the stored source's name, not the bytes.
            self.assertEqual(payload["image_base64"], "")
            stored = server.materialize_source(payload)["image_base64"]
            self.assertEqual(core.decode_image(stored).size, core.decode_image(inputs[index // 2]["image_base64"]).size)
            self.assertEqual(payload["source_name"], inputs[index // 2]["name"])
            self.assertEqual(payload["num_images"], 1)
        self.assertEqual(sum(self.usage.values()), 20)

    def test_batch_rejects_invalid_count_input_and_total_quota_before_gpu(self):
        source = {"image_base64": self.payload["image_base64"]}
        for inputs in ([], [source, {"image_base64": "invalid"}]):
            self.assertEqual(self.client.post("/api/generate-batch", json={"inputs": inputs}).status_code, 422)
        self.assertEqual(self.client.post("/api/generate-batch", json={"inputs": [source] * 2, "settings": {"num_images": 2}}).status_code, 429)
        self.assertEqual(self.submissions, [])
        self.assertEqual(self.usage, {})

    def test_unlimited_counts_split_variants_and_no_monthly_cap(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)),
                                          monthly_limit=None, max_jobs_per_request=None))
        client.auth = self.client.auth
        response = client.post("/api/generate-batch", json={"inputs": [
            {"name": f"source-{i}", "image_base64": self.payload["image_base64"]} for i in range(12)],
            "settings": {"num_images": 21}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["jobs"]), 252)
        self.assertEqual(sum(self.usage.values()), 252)
        self.assertIsNone(client.get("/api/usage").json()["limit"])
        self.assertTrue(all(payload["num_images"] == 1 for _, payload in self.submissions))
        self.assertEqual({j["source_index"] for j in response.json()["jobs"]}, set(range(12)))

    def test_retained_source_is_private_and_survives_gateway_restart(self):
        response = self.client.post("/api/generate-batch", json={"inputs": [
            {"name": "original.png", "image_base64": self.payload["image_base64"]}]})
        job = self.jobs[response.json()["jobs"][0]["job_id"]]
        self.assertTrue(job["source_url"].startswith("/library/source_"))
        self.assertEqual(TestClient(self.app).get(job["source_url"]).status_code, 401)
        self.assertEqual(self.client.get(job["source_url"]).status_code, 200)
        client = TestClient(self.make_app(lambda *_: None)); client.auth = self.client.auth
        self.assertEqual(client.get(job["source_url"]).status_code, 200)
        self.assertEqual(client.get("/api/library").json()["items"], [])

    def test_waiting_queue_does_not_expire_based_on_submission_age(self):
        response = self.client.post("/api/generate", json=self.payload)
        job_id = response.json()["job_id"]
        self.jobs[job_id]["created_at"] = "2020-01-01T00:00:00+00:00"
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}").json()["status"], "queued")

    def test_non_positive_and_fractional_variant_counts_are_rejected(self):
        for count in (0, -1, 1.5, True):
            self.assertEqual(self.client.post("/api/generate", json={**self.payload, "num_images": count}).status_code, 422)
        self.assertFalse(self.submissions)

    def test_batch_partial_submission_failure_keeps_successful_job_and_refunds_failed(self):
        def submit(key, payload):
            if payload["source_name"] == "bad": raise RuntimeError("offline")
            self.submissions.append((key, payload))
        client = TestClient(self.make_app(submit)); client.auth = self.client.auth
        response = client.post("/api/generate-batch", json={"inputs": [
            {"name": name, "image_base64": self.payload["image_base64"]} for name in ("bad", "good")]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["jobs"]), 1)
        self.assertEqual(response.json()["jobs"][0]["source_index"], 1)
        self.assertEqual(len(response.json()["errors"]), 1)
        self.assertEqual(sum(self.usage.values()), 1)
        self.assertEqual(len(self.jobs), 1)

    def test_legacy_records_without_saved_flag_stay_in_library_but_unsaved_ones_leave(self):
        from app_runtime import server
        import json
        def write(stem, saved):
            record = {"id": stem, "filename": f"{stem}.png", "url": f"/library/{stem}.png",
                      "width": 8, "height": 8, "format": "png", "created_at": "2026-10-19T00:00:00+00:00",
                      "model_id": "tuymans_sdxl", "lora_id": "none", "settings": {}}
            if saved is not None:
                record["saved_to_library"] = saved
            (self.output / f"{stem}.png").write_bytes(b"stub")
            (self.output / f"{stem}.json").write_text(json.dumps(record))
        write("legacy-no-flag", None)
        write("explicitly-saved", True)
        write("explicitly-unsaved", False)
        ids = {item["id"] for item in server.load_library_items()}
        self.assertEqual(ids, {"legacy-no-flag", "explicitly-saved"})
        self.assertEqual({item["id"] for item in server.load_history_items()}, {"legacy-no-flag", "explicitly-saved", "explicitly-unsaved"})

    def test_thumbnails_are_generated_small_cached_and_served_with_cache_headers(self):
        from app_runtime import server
        from PIL import Image
        Image.new("RGB", (1200, 800), (10, 20, 30)).save(self.output / "big.png")
        target = server.ensure_thumbnail("big.png")
        self.assertIsNotNone(target)
        with Image.open(target) as thumb:
            self.assertEqual(thumb.width, server.THUMB_WIDTH)
            self.assertEqual(thumb.format, "WEBP")
        self.assertLess(target.stat().st_size, (self.output / "big.png").stat().st_size)
        again = server.ensure_thumbnail("big.png")
        self.assertEqual(again, target)

    def test_narrow_sources_keep_their_size_and_missing_sources_return_none(self):
        from app_runtime import server
        from PIL import Image
        Image.new("RGB", (120, 90), (5, 5, 5)).save(self.output / "small.png")
        target = server.ensure_thumbnail("small.png")
        with Image.open(target) as thumb:
            self.assertEqual(thumb.size, (120, 90))
        self.assertIsNone(server.ensure_thumbnail("does-not-exist.png"))

    def test_image_assets_support_head_and_immutable_caching(self):
        from PIL import Image
        Image.new("RGB", (32, 32), (1, 2, 3)).save(self.output / "asset.png")
        head = self.client.head("/library/asset.png")
        self.assertEqual(head.status_code, 200)
        self.assertEqual(int(head.headers["content-length"]), (self.output / "asset.png").stat().st_size)
        self.assertIn("immutable", head.headers["cache-control"])
        get = self.client.get("/library/asset.png")
        self.assertEqual(get.status_code, 200)
        self.assertIn("immutable", get.headers["cache-control"])
        self.assertEqual(self.client.head("/library/missing.png").status_code, 404)

    def test_bulk_status_returns_many_jobs_in_one_request_and_null_for_unknown(self):
        self.jobs["aaa"] = {"id": "aaa", "status": "queued", "progress": 0}
        self.jobs["bbb"] = {"id": "bbb", "status": "completed", "progress": 1}
        data = self.client.get("/api/jobs", params={"ids": "aaa,bbb,missing,bad id!"}).json()
        self.assertEqual(data["jobs"]["aaa"]["status"], "queued")
        self.assertEqual(data["jobs"]["bbb"]["status"], "completed")
        self.assertIsNone(data["jobs"]["missing"])
        self.assertNotIn("bad id!", data["jobs"])
        self.assertEqual(self.client.get("/api/jobs").status_code, 422)
        self.assertEqual(self.client.get("/api/jobs", params={"ids": ",".join(f"j{i}" for i in range(201))}).status_code, 422)

    def test_cancel_stops_the_cloud_call_and_keeps_finished_jobs_untouched(self):
        cancelled = []
        app = self.make_app(lambda key, payload: f"fc-{key}", monthly_limit=None, cancel=cancelled.append)
        client = TestClient(app)
        client.auth = ("studio", "test-password")
        job_id = client.post("/api/generate", json=self.payload).json()["job_id"]
        self.assertEqual(self.jobs[f"call:{job_id}"], f"fc-{job_id}")
        result = client.post(f"/api/jobs/{job_id}/cancel").json()
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(cancelled, [f"fc-{job_id}"])
        self.jobs["done"] = {"id": "done", "status": "completed"}
        self.assertEqual(client.post("/api/jobs/done/cancel").json()["status"], "completed")
        self.assertEqual(cancelled, [f"fc-{job_id}"])
        self.assertEqual(client.post("/api/jobs/missing/cancel").status_code, 404)
        self.assertEqual(self.client.post(f"/api/jobs/{job_id}/cancel").status_code, 501)

    def test_cancelling_a_job_also_cancels_the_job_it_queued(self):
        cancelled = []
        app = self.make_app(lambda key, payload: f"fc-{key}", monthly_limit=None, cancel=cancelled.append)
        client = TestClient(app)
        client.auth = ("studio", "test-password")
        job_id = client.post("/api/generate", json=self.payload).json()["job_id"]
        child = f"{job_id}-unclip"
        self.jobs.update({child: {"id": child, "status": "running"}, f"call:{child}": "fc-child", f"children:{job_id}": [child]})
        client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(cancelled, [f"fc-{job_id}", "fc-child"])
        self.assertEqual(self.jobs[child]["status"], "cancelled")
        self.assertTrue(self.jobs[f"cancelled:{child}"])
        client.post(f"/api/jobs/{job_id}/cancel")  # again: nothing left to stop
        self.assertEqual(len(cancelled), 2)

    def test_dispatcher_drops_a_job_that_only_carries_the_cancel_flag(self):
        jobs = {"a": {"status": "queued"}, "cancelled:a": True, "b": {"status": "queued"}}
        self.assertTrue(cloud_server.is_job_cancelled(jobs, "a"))
        self.assertFalse(cloud_server.is_job_cancelled(jobs, "b"))
        self.assertTrue(cloud_server.is_job_cancelled(jobs, "missing"))

    def test_a_fresh_image_can_be_deleted_before_this_container_has_seen_it(self):
        def appear():
            if not (self.output / "fresh.json").exists() and state["calls"] >= 1:
                Image.new("RGB", (8, 8)).save(self.output / "fresh.png")
                (self.output / "fresh.json").write_text(json.dumps({"id": "fresh", "filename": "fresh.png"}))
            state["calls"] += 1
        state = {"calls": 0}
        app = create_app(jobs=self.jobs, usage=self.usage, submit=lambda *a: None, refresh=appear,
                         commit=lambda: None, username="studio", password="test-password")
        client = TestClient(app)
        client.auth = ("studio", "test-password")
        self.assertEqual(client.delete("/api/library/fresh").status_code, 200)

    def test_source_uploaded_once_can_back_many_batches_without_resending_bytes(self):
        app = self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None)
        client = TestClient(app)
        client.auth = ("studio", "test-password")
        upload = client.post("/api/sources", json={"image_base64": self.payload["image_base64"]})
        self.assertEqual(upload.status_code, 200)
        source_id = upload.json()["source_id"]
        self.assertEqual(len(list(self.output.glob("source_*.png"))), 1)
        for model_id in ("tuymans_sdxl", "tuy_small"):
            response = client.post("/api/generate-batch", json={
                "inputs": [{"name": "a.png", "source_id": source_id}], "settings": {"model_id": model_id}})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.submissions), 2)
        # The stored file is reused; no duplicate source is written per batch.
        self.assertEqual(len(list(self.output.glob("source_*.png"))), 1)
        self.assertTrue(all(p["source_url"] == f"/library/source_{source_id}.png" for _, p in self.submissions))
        for bad in ("../x", "0" * 64, None):
            response = client.post("/api/generate-batch", json={"inputs": [{"source_id": bad}], "settings": {}})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(client.post("/api/sources", json={"image_base64": "invalid"}).status_code, 422)
        self.assertEqual(TestClient(app).post("/api/sources", json={}).status_code, 401)

    def test_worker_does_not_overwrite_a_cancelled_job(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["test-job"] = {"id": "test-job", "status": "cancelled", "logs": []}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch.dict("os.environ", {"IMG2IMG_DEMO_MODE": "true"}):
            modal_app.generate_job("test-job", self.payload)
        self.assertEqual(self.jobs["test-job"]["status"], "cancelled")

    def test_record_cache_sees_same_size_same_mtime_rewrites(self):
        import json, os
        path = self.output / "rec.json"
        path.write_text(json.dumps({"state": "aaaa"}))
        before = path.stat()
        self.assertEqual(server.read_record(path), {"state": "aaaa"})
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"state": "bbbb"}))
        os.utime(temporary, ns=(before.st_atime_ns, before.st_mtime_ns))
        temporary.replace(path)
        self.assertEqual(path.stat().st_size, before.st_size)
        self.assertEqual(server.read_record(path), {"state": "bbbb"})

    def drain(self, pending, payloads, slots, spawned, cancelled=(), cap=3, now=1000, ttl=1500):
        import modal_app
        failed, started = [], []

        def spawn(job_id, payload):
            if payload.get("boom"):
                raise RuntimeError("offline")
            spawned.append((job_id, payload["model_id"]))
            return f"fc-{job_id}"
        count = modal_app.drain_pending(pending, payloads, slots, spawn, lambda job_id: job_id in cancelled,
                                        lambda job_id, call_id: started.append((job_id, call_id)),
                                        lambda job_id, exc: failed.append(job_id), cap=cap, now=now, ttl=ttl)
        return count, started, failed

    def test_dispatcher_runs_at_most_cap_jobs_across_models_in_fifo_order(self):
        pending = {f"j{i}": i for i in range(5)}
        payloads = {f"j{i}": {"model_id": "a" if i % 2 else "b"} for i in range(5)}
        slots, spawned = {}, []
        count, started, failed = self.drain(pending, payloads, slots, spawned)
        self.assertEqual((count, [job for job, _ in spawned]), (3, ["j0", "j1", "j2"]))
        self.assertEqual({payloads_model for _, payloads_model in spawned}, {"a", "b"})
        self.assertEqual(sorted(pending), ["j3", "j4"])  # the rest keep waiting
        self.assertEqual(slots["j1"]["call_id"], "fc-j1")
        self.assertEqual(self.drain(pending, payloads, slots, spawned)[0], 0)  # full: nothing more starts
        import modal_app
        modal_app.release_slot(slots, "j0")
        self.assertEqual(self.drain(pending, payloads, slots, spawned)[0], 1)
        self.assertEqual(spawned[-1][0], "j3")

    def test_dispatcher_skips_cancelled_reclaims_leaked_slots_and_reports_spawn_failures(self):
        pending = {"j0": 0, "j1": 1, "j2": 2}
        payloads = {"j0": {"model_id": "a"}, "j1": {"model_id": "a", "boom": True}, "j2": {"model_id": "a"}}
        slots, spawned = {"old": {"ts": 1, "call_id": "x"}}, []
        count, started, failed = self.drain(pending, payloads, slots, spawned, cancelled={"j0"}, cap=1, now=5000)
        self.assertEqual((spawned, failed, count), ([("j2", "a")], ["j1"], 1))
        self.assertEqual((pending, payloads), ({}, {}))
        self.assertEqual(list(slots), ["j2"])  # leaked "old" reclaimed, failed j1 released

    def test_gateway_queues_without_a_call_id_and_cancel_releases_slot_and_wakes_dispatcher(self):
        import modal_app
        from unittest.mock import Mock
        pending, payloads, slots, dispatch = {}, {}, {"job": {"ts": 1, "call_id": "fc-1"}}, Mock()
        with patch.object(modal_app, "pending", pending), patch.object(modal_app, "payloads", payloads), \
                patch.object(modal_app, "slots", slots), patch.object(modal_app, "dispatch", dispatch), \
                patch.object(modal_app.modal.FunctionCall, "from_id") as from_id:
            self.assertIsNone(modal_app.spawn_job("new", {"model_id": "hofmann_sdxl"}))
            self.assertIn("new", pending); self.assertEqual(payloads["new"]["model_id"], "hofmann_sdxl")
            dispatch.spawn.assert_called_once()
            modal_app.cancel_call("fc-1")
            from_id.assert_called_once_with("fc-1")
            from_id.return_value.cancel.assert_called_once()
            self.assertEqual(dispatch.spawn.call_count, 2)
        self.assertEqual(slots, {})

    def test_gateway_rolls_back_queue_entry_and_enforces_backlog_guard(self):
        import modal_app
        from unittest.mock import Mock
        pending, payloads, dispatch = {}, {}, Mock()
        dispatch.spawn.side_effect = RuntimeError("offline")
        with patch.object(modal_app, "pending", pending), patch.object(modal_app, "payloads", payloads), patch.object(modal_app, "dispatch", dispatch):
            with self.assertRaises(RuntimeError):
                modal_app.spawn_job("job", {"model_id": "tuymans_sdxl"})
            self.assertEqual((pending, payloads), ({}, {}))
            with patch.object(modal_app, "MAX_BACKLOG_JOBS", 1):
                pending["x"] = 1
                with self.assertRaisesRegex(RuntimeError, "backlog"):
                    modal_app.spawn_job("job", {"model_id": "tuymans_sdxl"})

    def test_worker_is_parameterized_by_model_and_releases_slot_and_wakes_dispatcher(self):
        import modal_app
        from unittest.mock import Mock
        slots, dispatch = {"test-job": {"ts": 1, "call_id": None}}, Mock()
        self.jobs["test-job"] = {"id": "test-job", "status": "queued", "logs": []}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "slots", slots), patch.object(modal_app, "dispatch", dispatch), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch.dict("os.environ", {"IMG2IMG_DEMO_MODE": "true"}):
            modal_app.ImageWorker(model_id="tuymans_sdxl").run.local("test-job", self.payload)
        self.assertEqual(self.jobs["test-job"]["status"], "completed")
        self.assertEqual(slots, {})
        dispatch.spawn.assert_called_once()

    def test_store_size_works_with_a_modal_style_dict_without_len(self):
        import modal_app

        class ModalLikeDict(dict):
            __len__ = None  # modal.Dict raises TypeError on len(); it offers .len()

            def len(self):
                return sum(1 for _ in self.keys())

        self.assertEqual(modal_app.store_size(ModalLikeDict(a=1, b=2)), 2)

    def test_gpu_rate_matches_torch_device_names(self):
        import modal_app, sys, types
        for name, expected in (("NVIDIA L4", ("L4", 0.80)), ("NVIDIA A10", ("A10", 1.10)), ("NVIDIA A10G", ("A10", 1.10)), ("NVIDIA H100", ("NVIDIA H100", None))):
            fake = types.SimpleNamespace(cuda=types.SimpleNamespace(get_device_name=lambda _i, n=name: n))
            with patch.dict(sys.modules, {"torch": fake}):
                self.assertEqual(modal_app.gpu_rate(), expected)

    def test_history_listing_is_cached_until_the_directory_changes_and_purge_removes_old_deletions(self):
        import json, os, time
        from datetime import datetime, UTC
        def write(stem, **extra):
            (self.output / f"{stem}.png").write_bytes(b"x")
            (self.output / f"{stem}.json").write_text(json.dumps({"id": stem, "filename": f"{stem}.png", **extra}))
        write("a"); write("b", deleted=True, deleted_at=datetime.fromtimestamp(time.time() - 40 * 86400, UTC).isoformat())
        write("c", deleted=True, deleted_at=datetime.now(UTC).isoformat())
        server._LISTING_CACHE.clear()
        self.assertEqual([i["id"] for i in server.load_history_items()], ["a"])
        self.assertEqual(sorted(server.load_deleted_ids()), ["b", "c"])
        reads = []
        original = server.read_record
        with patch.object(server, "read_record", side_effect=lambda p: reads.append(p) or original(p)):
            server.load_history_items(); server.load_deleted_ids()
        self.assertEqual(reads, [])  # second call served from the cache
        write("d")
        self.assertIn("d", [i["id"] for i in server.load_history_items()])
        self.assertEqual(server.purge_deleted(30), 1)
        self.assertFalse((self.output / "b.png").exists() or (self.output / "b.json").exists())
        self.assertTrue((self.output / "c.png").exists())
        self.assertEqual(sorted(server.load_deleted_ids()), ["c"])

    def test_monthly_dollar_budget_blocks_new_jobs_and_is_reported(self):
        import modal_app
        modal_app.record_spend("j1", 1800, 1.10)  # half an hour at A10 rates
        month = __import__("time").strftime("%Y-%m", __import__("time").gmtime())
        self.assertAlmostEqual(modal_app.month_spend(month), 0.55, places=2)
        self.spend["2000-01:old"] = 99  # other months do not count
        self.assertAlmostEqual(modal_app.month_spend(month), 0.55, places=2)
        client = TestClient(self.make_app(lambda *_: None, spend=modal_app.month_spend, monthly_budget_usd=0.5, monthly_limit=None))
        client.auth = self.client.auth
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 429)
        usage = client.get("/api/usage").json()
        self.assertEqual((usage["spent_usd"], usage["budget_usd"]), (0.55, 0.5))
        under = TestClient(self.make_app(lambda *_: None, spend=modal_app.month_spend, monthly_budget_usd=5, monthly_limit=None))
        under.auth = self.client.auth
        self.assertEqual(under.post("/api/generate", json=self.payload).status_code, 200)

    def test_worker_records_estimated_spend(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["test-job"] = {"id": "test-job", "status": "queued", "logs": []}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch.dict("os.environ", {"IMG2IMG_DEMO_MODE": "true"}):
            modal_app.generate_job("test-job", self.payload)
        self.assertEqual(len(self.spend), 1)

    def test_print_export_upscales_tags_dpi_and_rejects_oversize_or_bad_scale(self):
        import json
        saved = self.client.post("/api/generate", json=self.payload)
        self.assertEqual(saved.status_code, 200)
        Image.new("RGB", (100, 50), "blue").save(self.output / "pic.png")
        (self.output / "pic.json").write_text(json.dumps({"id": "pic", "filename": "pic.png"}))
        response = self.client.get("/api/library/pic/export?scale=3")
        self.assertEqual(response.status_code, 200)
        self.assertIn("pic_print_3x.png", response.headers["content-disposition"])
        exported = Image.open(io.BytesIO(response.content))
        self.assertEqual(exported.size, (300, 150))
        self.assertAlmostEqual(exported.info["dpi"][0], 300, places=0)
        self.assertEqual(self.client.get("/api/library/pic/export?scale=9").status_code, 404)
        self.assertEqual(self.client.get("/api/library/missing/export").status_code, 404)
        with patch.object(cloud_server, "MAX_EXPORT_PIXELS", 1000):
            self.assertEqual(self.client.get("/api/library/pic/export?scale=2").status_code, 413)

    def test_small_requests_get_queue_priority_over_large_batches(self):
        import modal_app
        from unittest.mock import Mock
        pending, payloads, dispatch = {}, {}, Mock()
        with patch.object(modal_app, "pending", pending), patch.object(modal_app, "payloads", payloads), patch.object(modal_app, "dispatch", dispatch):
            modal_app.spawn_job("batch", {"model_id": "a", "queue_priority": 1})
            modal_app.spawn_job("single", {"model_id": "a", "queue_priority": 0})
        slots, spawned = {}, []
        payloads["batch"], payloads["single"] = {"model_id": "a"}, {"model_id": "a"}
        self.drain(pending, payloads, slots, spawned, cap=1)
        self.assertEqual([job for job, _ in spawned], ["single"])
        sent = []
        small = TestClient(self.make_app(lambda key, payload: sent.append(payload["queue_priority"]), monthly_limit=None)); small.auth = self.client.auth
        self.assertEqual(small.post("/api/generate", json=self.payload).status_code, 200)
        self.assertEqual(sent, [0])

    def test_assets_survive_volume_reload_conflicts_and_late_visibility(self):
        calls = []
        def reload():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("there are open files preventing the operation: path x.json is open")
            if len(calls) == 2:  # the worker's file becomes visible after the second reload
                Image.new("RGB", (64, 32), "green").save(self.output / "late_01_a.png")
        app = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=reload, commit=lambda: None,
                         username="studio", password="test-password", monthly_limit=None)
        client = TestClient(app); client.auth = ("studio", "test-password")
        with patch("time.sleep"):
            self.assertEqual(client.get("/library/late_01_a.png").status_code, 200)
            self.assertEqual(client.get("/thumb/late_01_a.webp").status_code, 200)
            self.assertEqual(client.get("/library/never_01_a.png").status_code, 404)  # still 404, not 500
        self.assertGreaterEqual(len(calls), 3)

    def test_unrelated_volume_errors_still_surface(self):
        def reload():
            raise RuntimeError("volume exploded")
        app = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=reload, commit=lambda: None,
                         username="studio", password="test-password", monthly_limit=None)
        client = TestClient(app, raise_server_exceptions=False); client.auth = ("studio", "test-password")
        self.assertEqual(client.get("/library/missing_01_a.png").status_code, 500)

    def test_assets_support_conditional_requests_and_workers_create_thumbnails(self):
        import modal_app
        from unittest.mock import Mock
        Image.new("RGB", (64, 32), "green").save(self.output / "pic_01_a.png")
        first = self.client.get("/library/pic_01_a.png")
        self.assertEqual(first.status_code, 200)
        self.assertIn("immutable", first.headers["cache-control"])
        again = self.client.get("/library/pic_01_a.png", headers={"If-None-Match": first.headers["etag"]})
        self.assertEqual((again.status_code, again.content), (304, b""))
        self.assertEqual(self.client.head("/library/pic_01_a.png").status_code, 200)
        # A generated image gets its thumbnail in the worker, before the gateway ever asks for it.
        self.jobs["thumb-job"] = {"id": "thumb-job", "status": "queued", "logs": []}
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch.dict("os.environ", {"IMG2IMG_DEMO_MODE": "true"}):
            modal_app.generate_job("thumb-job", self.payload)
        filename = self.jobs["thumb-job"]["result"]["images"][0]["filename"]
        self.assertTrue(server.thumb_path(filename).is_file())

    def test_images_of_a_checkpoint_mix_get_url_safe_names(self):
        result = {"images": [{"image_base64": self.payload["image_base64"], "format": "png", "width": 64, "height": 64}],
                  "meta": {"model_id": "mix:tuymans_sdxl=50,tuymans_modal_2400=50"}}
        item = server.persist_generated_images(result)[0]
        import re
        self.assertRegex(item["filename"], r"^[A-Za-z0-9_.-]+$")
        self.assertRegex(item["id"], r"^[A-Za-z0-9_-]+$")
        self.assertIn("tuymans_sdxl_50_tuymans_modal_2400_50", item["filename"])
        self.assertEqual(self.client.get(item["url"]).status_code, 200)
        self.assertEqual(self.client.get(item["thumb_url"]).status_code, 200)

    def test_variant_siblings_carry_their_own_seed_settings_fusion_weights_and_prompt(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None))
        client.auth = ("studio", "test-password")
        siblings = [
            {"model_id": "mix:tuymans_sdxl=64,hofmann_sdxl=36", "seed": 100, "denoise": 0.36, "cfg": 4.6, "prompt": "same pose, camera a few degrees to the left", "negative_prompt": "text"},
            {"model_id": "mix:tuymans_sdxl=55,hofmann_sdxl=45", "seed": 101, "denoise": 0.41, "cfg": 5.4, "prompt": "same pose, slightly tighter crop", "negative_prompt": "text"},
        ]
        for sibling in siblings:
            response = client.post("/api/generate-batch", json={"inputs": [{"name": "a.png", "image_base64": self.payload["image_base64"]}],
                "settings": {"num_images": 1, "steps": 28, **sibling}})
            self.assertEqual(response.status_code, 200, response.text)
        sent = [payload for _, payload in self.submissions]
        self.assertEqual([(p["model_id"], p["seed"], p["denoise"], p["cfg"], p["prompt"], p["negative_prompt"]) for p in sent],
                         [(s["model_id"], s["seed"], s["denoise"], s["cfg"], s["prompt"], s["negative_prompt"]) for s in siblings])
        bad = client.post("/api/generate-batch", json={"inputs": [{"name": "a.png", "image_base64": self.payload["image_base64"]}],
            "settings": {"model_id": "mix:tuymans_sdxl=60,hofmann_sdxl=30"}})
        self.assertEqual(bad.status_code, 422)  # weights must still sum to 100

    def test_cold_listing_reads_records_concurrently_and_listing_does_not_take_the_write_lock(self):
        import json, threading, time
        for index in range(40):
            Image.new("RGB", (8, 8), "red").save(self.output / f"img_{index:02d}.png")
            (self.output / f"img_{index:02d}.json").write_text(json.dumps({"id": f"img_{index:02d}", "filename": f"img_{index:02d}.png"}))
        server._RECORD_CACHE.clear(); server._LISTING_CACHE.clear()
        threads_seen, original = set(), server.read_record

        def slow_read(path):
            if str(path) not in server._RECORD_CACHE:  # only a cold read is slow, like a network round trip
                threads_seen.add(threading.get_ident()); time.sleep(0.02)
            return original(path)
        with patch.object(server, "read_record", side_effect=slow_read):
            self.assertEqual(len(server.load_history_items()), 40)
        # Concurrency is asserted by how many threads did cold reads, not by wall-clock time (flaky on CI).
        self.assertGreater(len(threads_seen), 4)
        # /api/history and /api/usage answer while another request holds the write lock
        import modal_app
        done = {}
        def get(name, path):
            done[name] = self.client.get(path).status_code
        with patch.object(modal_app, "month_spend", return_value=0.0):
            workers = [threading.Thread(target=get, args=(n, p)) for n, p in (("history", "/api/history"), ("library", "/api/library"), ("usage", "/api/usage"))]
            for w in workers: w.start()
            for w in workers: w.join(5)
        self.assertFalse(any(w.is_alive() for w in workers))
        self.assertEqual(done, {"history": 200, "library": 200, "usage": 200})

    def test_session_cookie_is_bound_to_username_and_not_signed_with_the_password(self):
        import hashlib, hmac, time
        client = TestClient(self.app, base_url="https://studio.test")
        client.post("/login", data={"username": "studio", "password": "test-password"})
        stamp, signature = client.cookies["studio_session"].split(".", 1)
        # The old scheme (HMAC keyed by the password over the timestamp alone) must no longer verify.
        legacy = hmac.new(b"test-password", stamp.encode(), hashlib.sha256).hexdigest()
        client.cookies.set("studio_session", f"{stamp}.{legacy}")
        self.assertEqual(client.get("/api/options").status_code, 401)
        # A cookie issued for a different username is rejected by an app configured with another username.
        other = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=lambda: None, commit=lambda: None,
                           username="someone-else", password="test-password")
        stolen = TestClient(other, base_url="https://studio.test")
        stolen.cookies.set("studio_session", f"{stamp}.{signature}")
        self.assertEqual(stolen.get("/api/options").status_code, 401)

    def test_repeated_wrong_credentials_are_throttled_and_a_good_login_resets_the_counter(self):
        client = TestClient(self.app, base_url="https://studio.test")
        for _ in range(cloud_server.LOGIN_MAX_FAILURES - 1):
            self.assertEqual(client.post("/login", data={"username": "studio", "password": "x"}).status_code, 401)
        self.assertEqual(client.post("/login", data={"username": "studio", "password": "test-password"}, follow_redirects=False).status_code, 303)
        for _ in range(cloud_server.LOGIN_MAX_FAILURES):
            client.post("/login", data={"username": "studio", "password": "x"})
        blocked = client.post("/login", data={"username": "studio", "password": "test-password"})
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("retry-after", blocked.headers)
        # Basic-auth guessing hits the same wall, and the lockout also blocks valid credentials briefly.
        self.assertEqual(client.get("/api/options", auth=("studio", "test-password")).status_code, 429)

    def test_missing_credentials_do_not_count_as_failures(self):
        client = TestClient(self.app, base_url="https://studio.test")
        for _ in range(cloud_server.LOGIN_MAX_FAILURES + 3):
            self.assertEqual(client.get("/api/options").status_code, 401)
        self.assertEqual(client.get("/api/options", auth=("studio", "test-password")).status_code, 200)

    def test_logout_clears_cookie_and_site_data_and_is_reachable_without_a_session(self):
        client = TestClient(self.app, base_url="https://studio.test")
        client.post("/login", data={"username": "studio", "password": "test-password"})
        response = client.post("/logout")
        self.assertEqual(response.status_code, 204)
        self.assertIn("storage", response.headers["clear-site-data"])
        self.assertIn("studio_session", response.headers["set-cookie"])
        self.assertEqual(TestClient(self.app).post("/logout").status_code, 204)
        self.assertEqual(client.get("/api/options").status_code, 401)

    def test_private_media_is_never_marked_public_for_shared_caches(self):
        Image.new("RGB", (32, 32), (1, 2, 3)).save(self.output / "asset.png")
        header = self.client.get("/library/asset.png").headers["cache-control"]
        self.assertIn("private", header)
        self.assertNotIn("public", header)

    def test_non_finite_numbers_are_rejected_instead_of_poisoning_the_pipeline(self):
        base = {"image_base64": self.payload["image_base64"], "model_id": "tuymans_sdxl", "lora_id": "none"}
        for key in ("denoise", "cfg", "scale", "lora_strength", "input_scale"):
            for bad in (float("nan"), float("inf"), "nan", "-Infinity"):
                with self.assertRaises(ValueError, msg=f"{key}={bad}"):
                    core.parse_input({**base, key: bad})

    def test_single_job_size_is_capped_but_batches_still_split_unbounded_counts(self):
        client = TestClient(self.make_app(lambda key, payload: self.submissions.append((key, payload)), monthly_limit=None))
        client.auth = self.client.auth
        self.assertEqual(client.post("/api/generate", json={**self.payload, "num_images": core.MAX_IMAGES_PER_JOB + 1}).status_code, 422)
        self.assertEqual(client.post("/api/generate", json={**self.payload, "num_images": core.MAX_IMAGES_PER_JOB}).status_code, 200)

    def test_absurd_batch_count_is_refused_before_it_is_expanded(self):
        response = self.client.post("/api/generate-batch", json={"inputs": [{"image_base64": self.payload["image_base64"]}],
                                                                  "settings": {"num_images": 10_000_000}})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.submissions, [])

    def test_cancel_flag_wins_even_when_the_record_still_says_running(self):
        import modal_app
        from unittest.mock import Mock
        self.jobs["test-job"] = {"id": "test-job", "status": "running", "logs": []}
        self.jobs["cancelled:test-job"] = True  # the gateway sets this before it rewrites the record
        with patch.object(modal_app, "jobs", self.jobs), patch.object(modal_app, "models", Mock()), patch.object(modal_app, "outputs", Mock()), patch.dict("os.environ", {"IMG2IMG_DEMO_MODE": "true"}):
            modal_app.generate_job("test-job", self.payload)
        self.assertEqual(self.jobs["test-job"]["status"], "running")  # untouched: the worker never wrote over it

    def test_on_demand_thumbnail_is_made_durable_and_gateway_cancel_sets_the_flag(self):
        Image.new("RGB", (64, 64), "green").save(self.output / "t.png")
        before = len(self.commits)
        with patch.object(cloud_server, "THUMBS_DIR", self.output / "thumbs"), patch.object(server, "THUMBS_DIR", self.output / "thumbs"):
            self.assertEqual(self.client.get("/thumb/t.webp").status_code, 200)
        self.assertGreater(len(self.commits), before)
        app = self.make_app(lambda key, payload: f"fc-{key}", monthly_limit=None, cancel=lambda call_id: None)
        client = TestClient(app); client.auth = self.client.auth
        job_id = client.post("/api/generate", json=self.payload).json()["job_id"]
        client.post(f"/api/jobs/{job_id}/cancel")
        self.assertTrue(self.jobs[f"cancelled:{job_id}"])

    def test_usage_is_reserved_before_the_slow_work_and_refunded_when_nothing_is_submitted(self):
        seen = []
        def failing_submit(key, payload):
            seen.append(sum(self.usage.values()))  # the reservation is already in the ledger while we submit
            raise RuntimeError("offline")
        client = TestClient(self.make_app(failing_submit, monthly_limit=None)); client.auth = self.client.auth
        self.assertEqual(client.post("/api/generate", json=self.payload).status_code, 503)
        self.assertEqual(seen, [1])
        self.assertEqual(sum(self.usage.values()), 0)

    def test_lost_queued_job_and_stalled_running_job_are_failed_and_the_failure_is_stored(self):
        from datetime import datetime, timedelta, UTC
        long_ago = (datetime.now(UTC) - timedelta(hours=5)).isoformat()
        self.jobs["q"] = {"id": "q", "status": "queued", "updated_at": long_ago}
        self.jobs["r"] = {"id": "r", "status": "running", "updated_at": long_ago}
        self.jobs["fresh"] = {"id": "fresh", "status": "queued", "updated_at": datetime.now(UTC).isoformat()}
        found = self.client.get("/api/jobs", params={"ids": "q,r,fresh"}).json()["jobs"]
        self.assertEqual((found["q"]["status"], found["r"]["status"], found["fresh"]["status"]), ("failed", "failed", "queued"))
        self.assertEqual(self.jobs["q"]["status"], "failed")  # persisted, not just reported
        self.assertEqual(self.jobs["fresh"]["status"], "queued")

    def test_warm_starts_artist_workers_once_per_minute_and_ignores_everything_else(self):
        started = []
        client = TestClient(self.make_app(lambda key, payload: None, monthly_limit=None, warm=started.append))
        client.auth = ("studio", "test-password")
        self.assertEqual(TestClient(self.make_app(lambda k, p: None, warm=started.append)).post("/api/warm", json={"model_ids": ["hofmann_sdxl"]}).status_code, 401)
        r = client.post("/api/warm", json={"model_ids": ["hofmann_sdxl", "sdxl_base", "mix:a:50,b:50", 7, "hofmann_sdxl"]})
        self.assertEqual(r.json(), {"warmed": ["hofmann_sdxl"]})
        self.assertEqual(client.post("/api/warm", json={"model_ids": ["hofmann_sdxl"]}).json(), {"warmed": []})  # throttled
        self.assertEqual(client.post("/api/warm", json={"model_ids": "x"}).json(), {"warmed": []})
        self.assertEqual(started, ["hofmann_sdxl"])


if __name__ == "__main__":
    unittest.main()
