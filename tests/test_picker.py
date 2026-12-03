import io
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app_runtime import picker


def jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, "JPEG")
    return buffer.getvalue()


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        app = FastAPI()
        picker.register(app, picker.PickerStore(clock=lambda: self.now))
        self.client = TestClient(app)
        self.token = self.client.post("/api/picker").json()["token"]

    def upload(self, data, token=None, name="foto-1.jpg"):
        return self.client.post(f"/pick/{token or self.token}/file", params={"name": name}, content=data)

    def test_upload_and_collect(self):
        self.assertEqual(self.upload(jpeg(), name="../a/b.jpg").status_code, 200)
        self.assertEqual(self.client.post(f"/pick/{self.token}/done").status_code, 200)
        status = self.client.get(f"/api/picker/{self.token}").json()
        self.assertEqual(status["state"], "done")
        self.assertNotIn("/", status["files"][0]["name"])
        self.assertEqual(self.client.get(f"/api/picker/{self.token}/files/0").content, jpeg())
        self.assertEqual(self.upload(jpeg()).status_code, 404)  # single use

    def test_rejects_unknown_expired_and_non_images(self):
        self.assertEqual(self.upload(jpeg(), token="nope").status_code, 404)
        self.assertEqual(self.upload(b"hello").status_code, 422)
        self.now = picker.TTL_SECONDS + 1
        self.assertEqual(self.upload(jpeg()).status_code, 404)

    def test_page_chooses_the_token(self):
        token = "a" * 43
        self.assertEqual(self.client.post("/api/picker", json={"token": token}).json(), {"token": token})
        self.assertEqual(self.client.post("/api/picker", json={"token": token}).status_code, 409)
        self.assertEqual(self.client.post("/api/picker", json={"token": "short"}).status_code, 422)

    def test_cancel(self):
        self.upload(jpeg())
        self.client.post(f"/pick/{self.token}/cancel")
        self.assertEqual(self.client.get(f"/api/picker/{self.token}").json(), {"state": "cancelled", "files": []})


if __name__ == "__main__":
    unittest.main()
