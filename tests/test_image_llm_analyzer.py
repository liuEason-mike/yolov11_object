import sys
import unittest
import io
import json
import os
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


class ImageLLMAnalyzerTests(unittest.TestCase):
    def test_extracts_json_object_from_markdown_response(self):
        from image_llm_analyzer import extract_image_analysis_json

        content = """
        识别结果如下：
        ```json
        {
          "image_type": "vehicle",
          "requires_comfyui": true,
          "sensitive_targets": [
            {"type": "plate", "text": "浙A12345", "action": "comfyui_replace"}
          ]
        }
        ```
        """

        result = extract_image_analysis_json(content)

        self.assertEqual(result["image_type"], "vehicle")
        self.assertEqual(result["sensitive_targets"][0]["text"], "浙A12345")

    def test_normalize_requires_sensitive_targets_array(self):
        from image_llm_analyzer import ImageLLMResponseError, normalize_image_analysis

        with self.assertRaises(ImageLLMResponseError):
            normalize_image_analysis({"image_type": "vehicle"})

    def test_normalize_maps_target_type_aliases_and_actions(self):
        from image_llm_analyzer import normalize_image_analysis

        result = normalize_image_analysis({
            "image_type": "id_card",
            "requires_comfyui": False,
            "sensitive_targets": [
                {"type": "plate", "text": "粤B12345", "action": "comfyui_replace"},
                {"type": "id_number", "text": "110101199001011234", "action": "local_blur"},
                {"type": "person_face", "description": "证件照人脸", "action": "local_blur"},
            ],
        })

        self.assertEqual([t["type"] for t in result["sensitive_targets"]], [
            "license_plate",
            "id_card_number",
            "face",
        ])
        self.assertTrue(result["requires_comfyui"])

    def test_build_prompt_requires_json_only_output(self):
        from image_llm_analyzer import build_image_analysis_prompt

        prompt = build_image_analysis_prompt({
            "case_id": "CASE-2026-001",
            "file_name": "vehicle.jpg",
            "known_replacements": [{"original": "浙A12345", "replacement": "沪B·88888"}],
        })

        self.assertIn("只能返回一个合法 JSON 对象", prompt)
        self.assertIn("vehicle.jpg", prompt)
        self.assertIn("沪B·88888", prompt)

    def test_call_image_analysis_posts_multimodal_payload(self):
        from image_llm_analyzer import call_image_analysis
        from llm_desensitizer import LLMConfig

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "vehicle.jpg")
            Path(image_path).write_bytes(b"fake-image-bytes")
            calls = []

            class FakeResponse:
                def __enter__(self):
                    payload = {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps({
                                        "image_type": "vehicle",
                                        "requires_comfyui": True,
                                        "sensitive_targets": [
                                            {"type": "plate", "text": "浙A12345", "action": "comfyui_replace"}
                                        ],
                                    }, ensure_ascii=False)
                                }
                            }
                        ]
                    }
                    return io.BytesIO(json.dumps(payload).encode("utf-8"))

                def __exit__(self, exc_type, exc, tb):
                    return False

            def fake_urlopen(request, timeout=None):
                calls.append((request, timeout, json.loads(request.data.decode("utf-8"))))
                return FakeResponse()

            result = call_image_analysis(
                image_path,
                {"case_id": "CASE-TEST", "file_name": "vehicle.jpg"},
                config=LLMConfig(endpoint="http://127.0.0.1:8101/v1/chat/completions", model="qwen", timeout_seconds=8),
                urlopen=fake_urlopen,
            )

            self.assertEqual(calls[0][1], 8)
            self.assertEqual(calls[0][2]["messages"][0]["role"], "user")
            content = calls[0][2]["messages"][0]["content"]
            self.assertEqual(content[1]["type"], "image_url")
            self.assertIn("data:image/jpeg;base64,", content[1]["image_url"]["url"])
            self.assertEqual(result["sensitive_targets"][0]["type"], "license_plate")


if __name__ == "__main__":
    unittest.main()
