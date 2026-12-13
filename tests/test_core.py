import base64
import json
import tempfile
import unittest
from pathlib import Path

from sp_ai_view_tools.gateway import Client, endpoint
from sp_ai_view_tools.geometry import compensate, valid_samples


PNG = b"\x89PNG\r\n\x1a\n" + b"offline-test"
B64 = base64.b64encode(PNG).decode()


class Core(unittest.TestCase):
    def test_apimart_both_families(self):
        for model, resolution in [("gpt-image-2", "2k"), ("gemini-3-pro-image-preview", "2K")]:
            requests = []
            def mock(url, headers, data=None, binary=False):
                requests.append(url)
                if data:
                    payload = json.loads(data)
                    self.assertEqual(payload["resolution"], resolution)
                    self.assertEqual(payload["image_urls"], ["data:image/png;base64," + B64] * 2)
                    return {"data": [{"task_id": "view/a"}]}
                if binary:
                    self.assertFalse(headers)
                    return PNG
                return {"data": {"status": "completed", "result": {"images": [{"url": ["https://cdn.example/r"]}]}}}
            c = Client("APIMart", "https://example.com/v1/", "test", mock)
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "image.png"
                path.write_bytes(PNG)
                self.assertEqual(c.generate_from_images([path, path], "p", model, image_size="2K"), PNG)
            self.assertEqual(requests, ["https://example.com/v1/images/generations",
                                         "https://example.com/v1/tasks/view%2Fa", "https://cdn.example/r"])

    def test_openai_edit(self):
        def mock(url, headers, data):
            self.assertTrue(url.endswith("/images/edits"))
            self.assertIn("multipart/form-data", headers["Content-Type"])
            self.assertIn(b'name="image[]"', data)
            self.assertIn(PNG, data)
            return {"data": [{"b64_json": B64}]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.png"
            path.write_bytes(PNG)
            c = Client("OpenAI", "https://example.org/v1", "sample", mock)
            self.assertEqual(c.generate_from_image(path, prompt="p", model="custom"), PNG)

    def test_gemini(self):
        def mock(url, headers, data):
            self.assertTrue(url.endswith("/models/custom:generateContent"))
            self.assertEqual(headers["x-goog-api-key"], "sample")
            self.assertNotIn("Authorization", headers)
            return {"candidates": [{"content": {"parts": [{"text": "ok"}, {"inlineData": {"data": B64}}]}}]}
        c = Client("Gemini", "https://example.org", "sample", mock)
        self.assertEqual(c.generate_from_prompt(prompt="p", model="custom"), PNG)

    def test_cancellation_and_failure(self):
        calls = []
        def mock(url, headers, data=None):
            calls.append(url)
            if data:
                return {"data": [{"task_id": "x"}]}
            return {"data": {"status": "failed"}}
        c = Client("APIMart", "https://example.org", "sample", mock)
        with self.assertRaises(RuntimeError):
            c.generate_from_images([], "p", "m", cancel_cb=lambda: True)
        self.assertEqual(calls, [])
        with self.assertRaises(RuntimeError):
            c.generate_from_images([], "p", "m")
        self.assertEqual(len(calls), 2)

    def test_url(self):
        for addr in ["http://plain", "https://u:p@site.com", "https://x?k=test", "ftp://a", ""]:
            with self.assertRaises(ValueError):
                endpoint(addr)

    def test_pan(self):
        for z, expected in [([0,0,1], [.3,0,0]), ([1,0,0], [0,0,4])]:
            anchor = dict(gizmo_axes=[None, None, z], offset=[0,0,0], target=[0,0,1])
            cam = dict(position=[.3,0,5], projection_type="Orthographic")
            self.assertEqual(compensate(anchor, cam)["offset"], expected)
            cam["projection_type"] = "Perspective"
            self.assertEqual(compensate(anchor, cam), anchor)

    def test_bad_frames(self):
        for shade in (0, 51, 255):
            self.assertFalse(valid_samples([shade] * 2000 + [12]))
        self.assertTrue(valid_samples([0, 255] * 500))
