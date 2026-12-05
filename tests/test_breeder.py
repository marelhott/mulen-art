import base64
import io
import random
import unittest
from PIL import Image
from pathlib import Path
from fastapi.testclient import TestClient
from app_runtime.breeder import parse_request, plan_mix
from app_runtime.cloud_server import create_app

W = [[0.5] * 512 for _ in range(14)]


class BreederTests(unittest.TestCase):
    def test_each_parent_supplies_only_what_it_was_picked_for(self):
        request = parse_request({'count': 4, 'parents': [
            {'latent': W, 'take': 'composition'}, {'latent': W, 'take': 'colors'}]})
        for child in plan_mix(request, random.Random(5)):
            self.assertEqual(child, {'composition': [(0, 1.0)], 'shapes': [], 'colors': [(1, 1.0)]})

    def test_children_of_two_parents_get_their_own_proportions(self):
        request = parse_request({'count': 4, 'parents': [{'latent': W}, {'latent': W, 'weight': 0.5}]})
        plan = plan_mix(request, random.Random(5))
        self.assertEqual(len({round(child['shapes'][0][1], 6) for child in plan}), 4)
        for child in plan:
            self.assertAlmostEqual(sum(share for _, share in child['shapes']), 1)
            self.assertEqual(child['composition'], child['colors'])

    def test_zero_share_and_no_parents_leave_the_child_random(self):
        for parents in ([], [{'latent': W, 'weight': 0}]):
            child = plan_mix(parse_request({'count': 1, 'parents': parents}))[0]
            self.assertEqual(child, {'composition': [], 'shapes': [], 'colors': []})

    def test_latents_of_the_first_version_are_still_accepted(self):
        self.assertEqual(parse_request({'parents': [{'latent': [0] * 512}]})['parents'][0]['latent']['space'], 'z')
        self.assertEqual(parse_request({'parents': [{'latent': W}]})['parents'][0]['latent']['space'], 'w')

    def test_invalid_inputs_are_rejected(self):
        for payload in ({'count': True}, {'count': 1.0}, {'variation': float('nan')}, {'variation': 2},
                        {'parents': [{'latent': [1] * 511}]}, {'parents': [{'latent': W[:13]}]},
                        {'parents': [{'latent': W, 'take': 'everything'}]},
                        {'genes': [{'id': 'a', 'strength': 3}]}, {'genes': [{'id': 'a'}, {'id': 'a'}]},
                        {'genes': [{'id': 'MALBA/RAW EROS/NUDE', 'strength': 1}]}):
            with self.subTest(payload=str(payload)[:80]):
                with self.assertRaises(ValueError):
                    parse_request(payload)

    def test_new_images_and_parents_stay_out_of_the_library(self):
        import tempfile
        from unittest.mock import patch
        from app_runtime import server
        from app_runtime.breeder import store_results, load_parent_latent
        buffer = io.BytesIO()
        Image.new('RGB', (16, 16)).save(buffer, format='PNG')
        image = {'image': base64.b64encode(buffer.getvalue()).decode(), 'latent': W}
        with tempfile.TemporaryDirectory() as output, patch.object(server, 'OUTPUTS_DIR', Path(output)):
            saved = store_results({'images': [image]}, 'generate', Path(output), {'variation': 0.2})['images'][0]
            self.assertNotIn('latent', saved)
            self.assertEqual(load_parent_latent(Path(output), saved['id']), W)
            record = server.read_record(Path(output) / (saved['id'] + '.json'))
            self.assertFalse(record['saved_to_library'])
            self.assertEqual(record['settings']['recipe'], {'variation': 0.2})
            self.assertEqual(server.load_library_items(), [])
            with self.assertRaises(ValueError):
                load_parent_latent(Path(output), '../secret')

    def test_browser_cannot_send_its_own_latent(self):
        app = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=lambda: None,
                         commit=lambda: None, username=None, password=None, auth_enabled=False)
        response = TestClient(app).post('/api/breeder/generate', json={'parents': [{'latent': W}]})
        self.assertEqual(response.status_code, 422)

    def test_image_survives_vanishing_during_a_parallel_volume_reload(self):
        import tempfile
        from unittest.mock import patch
        from app_runtime import cloud_server
        with tempfile.TemporaryDirectory() as output, patch.object(cloud_server, 'OUTPUTS_DIR', Path(output)):
            (Path(output) / 'a.png').write_bytes(b'picture')
            app = create_app(jobs={}, usage={}, submit=lambda *_: None, refresh=lambda: None,
                             commit=lambda: None, username=None, password=None, auth_enabled=False)
            original, failures = Path.read_bytes, []

            def flaky(path):
                if path.name == 'a.png' and not failures:
                    failures.append(path)
                    raise FileNotFoundError(path)
                return original(path)

            with patch.object(Path, 'read_bytes', flaky):
                response = TestClient(app).get('/library/a.png')
            self.assertEqual((response.status_code, response.content, len(failures)), (200, b'picture', 1))

    def test_cancel_stops_breeder_child_before_dispatcher(self):
        jobs = {'job': {'id': 'job', 'status': 'running', 'generation_type': 'breeder'},
                'call:job': 'dispatcher', 'breeder-call:job': 'gpu'}
        stopped, parents = [], []
        app = create_app(jobs=jobs, usage={}, submit=lambda *_: None, refresh=lambda: None,
                         commit=lambda: None, username=None, password=None, auth_enabled=False, cancel=parents.append, cancel_breeder=stopped.append)
        response = TestClient(app).post('/api/jobs/job/cancel')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(stopped, ['gpu'])
        self.assertEqual(parents, ['dispatcher'])
        self.assertTrue(jobs['cancelled:job'])
        self.assertEqual(jobs['job']['status'], 'cancelled')

    def test_only_one_breeder_occupies_a_gpu_slot(self):
        from modal_app import drain_pending
        pending = {'b1': 1, 'b2': 2, 'other': 3}
        payloads = {'b1': {'generation_type': 'breeder'}, 'b2': {'generation_type': 'breeder'},
                    'other': {'generation_type': 'atelier'}}
        slots = {}
        started = []
        count = drain_pending(pending, payloads, slots,
                              lambda job_id, payload: started.append(job_id) or 'fc-' + job_id,
                              lambda _: False, lambda *_: None, lambda *_: None, now=4)
        self.assertEqual(count, 2)
        self.assertEqual(started, ['b1', 'other'])
        self.assertIn('b2', pending)
        self.assertEqual(slots['b1']['kind'], 'breeder')

    def test_http_auth_quota_and_project(self):
        import tempfile
        from unittest.mock import patch
        from app_runtime import cloud_server
        called = []
        usage, jobs = {}, {}
        def submit(job_id, payload):
            called.append(payload)
            result = {'images': []} if payload['operation'] == 'generate' else {'image': 'ok'}
            jobs[job_id] = {**jobs[job_id], 'status': 'completed', 'result': result}
        with tempfile.TemporaryDirectory() as output, patch.object(cloud_server, 'OUTPUTS_DIR', Path(output)):
            app = create_app(jobs=jobs, usage=usage, submit=submit, refresh=lambda: None,
                             commit=lambda: None, username='u', password='p', monthly_limit=5,
                             breeder_genes=lambda: [{'id': 'album'}])
            client = TestClient(app)
            self.assertEqual(client.get('/api/breeder/genes').status_code, 401)
            client.auth = ('u', 'p')
            self.assertEqual(client.get('/api/breeder/genes').json()['genes'][0]['id'], 'album')
            self.assertEqual(client.post('/api/breeder/generate', json={'count': 3}).status_code, 422)
            buffer = io.BytesIO()
            Image.new('RGB', (16, 16)).save(buffer, format='PNG')
            source = base64.b64encode(buffer.getvalue()).decode('ascii')
            projected = client.post('/api/breeder/project', json={'image_base64': source})
            self.assertEqual(projected.status_code, 200)
            self.assertEqual(client.get('/api/jobs/' + projected.json()['job_id']).json()['result'], {'image': 'ok'})
            self.assertEqual(client.post('/api/breeder/project', json={'image_base64': 'invalid'}).status_code, 422)
            generated = client.post('/api/breeder/generate', json={'count': 4})
            self.assertEqual(generated.status_code, 200)
            self.assertEqual(client.get('/api/jobs/' + generated.json()['job_id']).json()['result'], {'images': []})
            self.assertEqual(client.post('/api/breeder/generate', json={'count': 1}).status_code, 429)
            self.assertEqual(len(called), 2)


if __name__ == '__main__':
    unittest.main()
