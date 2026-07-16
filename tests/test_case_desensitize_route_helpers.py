import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


def _case():
    return SimpleNamespace(
        id="CASE-TEST",
        title="张三交通事故",
        location="浙江省杭州市西湖区文三路88号",
        description="张三驾驶浙A12345发生事故。",
        content="联系人张三，手机号13800138000，车牌浙A12345。",
        type="traffic",
        type_name="交通事故",
        date="2026-06-08",
    )


class CaseDesensitizeRouteHelperTests(unittest.TestCase):
    def test_resolve_desensitized_file_path_supports_attachment_assets(self):
        from cases import _resolve_desensitized_file_path

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "_desensitized_attachments" / "CASE-TEST" / "case_assets" / "desensitized" / "image1.png"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"image")

            resolved = _resolve_desensitized_file_path(
                tmpdir,
                "CASE-TEST",
                "case_assets/desensitized/image1.png",
            )

            self.assertEqual(resolved, str(target))

    def test_resolve_desensitized_file_path_rejects_parent_traversal(self):
        from cases import _resolve_desensitized_file_path

        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertEqual(
                _resolve_desensitized_file_path(tmpdir, "CASE-TEST", "../secret.txt"),
                "",
            )

    def test_preview_payload_uses_unified_replacement_context(self):
        from cases import build_desensitize_preview_payload

        raw_entities = [
            {"type": "name", "text": "张三", "field": "title"},
            {"type": "name", "text": "张三", "field": "content"},
            {"type": "phone", "text": "13800138000", "field": "content"},
        ]

        payload = build_desensitize_preview_payload(
            _case(),
            {"maskName": True, "maskPhone": True, "maskAttachment": False},
            raw_entities,
            attachment_files=[],
            upload_folder="/tmp/uploads",
            attachment_service=None,
            seed=5,
        )

        title_name = payload["replacements"][0]["replacement"]
        content_name = [r for r in payload["replacements"] if r["field"] == "content" and r["original"] == "张三"][0]["replacement"]
        self.assertEqual(title_name, content_name)
        self.assertEqual(payload["attachmentResults"], [])
        self.assertEqual(payload["imageResults"], [])
        self.assertEqual(payload["attachmentErrors"], [])

    def test_preview_payload_reuses_known_replacements_when_provided(self):
        from cases import build_desensitize_preview_payload

        payload = build_desensitize_preview_payload(
            _case(),
            {"maskName": True, "maskPhone": False, "maskAttachment": False},
            [{"type": "name", "text": "张三", "field": "content"}],
            attachment_files=[],
            upload_folder="/tmp/uploads",
            attachment_service=None,
            known_replacements=[
                {"type": "name", "original": "张三", "replacement": "李某", "field": "attachment:2", "count": 1}
            ],
            seed=11,
        )

        self.assertEqual(payload["content"], "联系人李某，手机号13800138000，车牌浙A12345。")
        self.assertEqual(payload["replacements"][0]["replacement"], "李某")

    def test_preview_payload_merges_attachment_results_when_enabled(self):
        from cases import build_desensitize_preview_payload

        calls = []

        def attachment_service(case_id, attachment_files, context, upload_folder, **kwargs):
            calls.append((case_id, attachment_files, context, upload_folder))
            return {
                "attachmentResults": [{"fileId": 1, "replaceCount": 2}],
                "imageResults": [{"fileId": 2, "processMethod": "local_blur"}],
                "errors": [],
            }

        payload = build_desensitize_preview_payload(
            _case(),
            {"maskName": True, "maskAttachment": True},
            [{"type": "name", "text": "张三", "field": "content"}],
            attachment_files=["file-a"],
            upload_folder="/tmp/uploads",
            attachment_service=attachment_service,
            seed=6,
        )

        self.assertEqual(calls[0][0], "CASE-TEST")
        self.assertEqual(payload["attachmentResults"][0]["replaceCount"], 2)
        self.assertEqual(payload["imageResults"], [])

    def test_preview_payload_does_not_send_image_files_to_attachment_service(self):
        from cases import build_desensitize_preview_payload

        calls = []
        image_file = SimpleNamespace(id=1, original_name="car.jpg", file_type="JPG")
        docx_file = SimpleNamespace(id=2, original_name="case.docx", file_type="DOCX")

        def attachment_service(case_id, attachment_files, context, upload_folder, **kwargs):
            calls.append((case_id, attachment_files, context, upload_folder))
            return {
                "attachmentResults": [{"fileId": 2, "replaceCount": 1}],
                "imageResults": [{"fileId": 1, "processMethod": "comfyui_replace"}],
                "errors": [],
            }

        payload = build_desensitize_preview_payload(
            _case(),
            {"maskName": True, "maskAttachment": True},
            [{"type": "name", "text": "张三", "field": "content"}],
            attachment_files=[image_file, docx_file],
            upload_folder="/tmp/uploads",
            attachment_service=attachment_service,
            seed=8,
        )

        self.assertEqual([f.original_name for f in calls[0][1]], ["case.docx"])
        self.assertEqual(payload["attachmentResults"][0]["fileId"], 2)
        self.assertEqual(payload["imageResults"], [])

    def test_preview_payload_keeps_text_result_when_attachment_service_fails(self):
        from cases import build_desensitize_preview_payload

        def attachment_service(*args, **kwargs):
            raise RuntimeError("attachment failed")

        payload = build_desensitize_preview_payload(
            _case(),
            {"maskName": True, "maskAttachment": True},
            [{"type": "name", "text": "张三", "field": "content"}],
            attachment_files=["file-a"],
            upload_folder="/tmp/uploads",
            attachment_service=attachment_service,
            seed=7,
        )

        self.assertIn("attachmentErrors", payload)
        self.assertEqual(payload["attachmentResults"], [])
        self.assertEqual(payload["imageResults"], [])
        self.assertNotIn("张三", payload["content"])

    def test_attachment_payload_reuses_known_replacements(self):
        from cases import build_attachment_desensitize_payload

        docx_file = SimpleNamespace(id=2, original_name="case.docx", file_type="DOCX")
        captured = {}

        def attachment_service(case_id, attachment_files, context, upload_folder, **kwargs):
            captured["case_id"] = case_id
            captured["files"] = [f.original_name for f in attachment_files]
            captured["name"] = context.replacement_for("name", "张三")
            captured["plate"] = context.replacement_for("license_plate", "浙A12345")
            return {
                "attachmentResults": [{"fileId": 2, "replaceCount": 1}],
                "errors": [],
            }

        payload = build_attachment_desensitize_payload(
            _case(),
            {"maskName": True, "maskPlate": True, "maskAttachment": True},
            known_replacements=[
                {"type": "name", "original": "张三", "replacement": "李某", "field": "content", "count": 1},
                {"type": "plate", "original": "浙A12345", "replacement": "沪B·88888", "field": "content", "count": 1},
            ],
            attachment_files=[docx_file],
            upload_folder="/tmp/uploads",
            attachment_service=attachment_service,
            seed=12,
        )

        self.assertEqual(captured["case_id"], "CASE-TEST")
        self.assertEqual(captured["files"], ["case.docx"])
        self.assertEqual(captured["name"], "李某")
        self.assertEqual(captured["plate"], "沪B·88888")
        self.assertEqual(payload["attachmentResults"][0]["fileId"], 2)

    def test_single_ai_generate_payload_calls_comfyui_with_known_replacements(self):
        from cases import build_single_ai_generate_payload

        image_file = SimpleNamespace(
            id=1,
            case_id="CASE-TEST",
            original_name="car.jpg",
            file_path="/tmp/uploads/CASE-TEST/car.jpg",
            file_type="JPG",
        )
        calls = []

        def comfyui_func(prompt, base_image_path, save_path):
            calls.append((prompt, base_image_path, save_path))
            return {
                "outputPath": "/tmp/uploads/CASE-TEST/car_ai.png",
                "outputUrl": "/api/cases/comfy-images/CASE-TEST/car_ai.png",
                "filename": "car_ai.png",
            }

        def image_analyzer(_file_obj):
            return {
                "image_type": "vehicle",
                "requires_comfyui": True,
                "sensitive_targets": [
                    {"type": "license_plate", "text": "浙A12345", "action": "comfyui_replace"}
                ],
            }

        payload = build_single_ai_generate_payload(
            image_file,
            "/tmp/uploads",
            known_replacements=[
                {
                    "type": "plate",
                    "original": "浙A12345",
                    "replacement": "沪B·88888",
                    "field": "content",
                    "count": 1,
                }
            ],
            comfyui_func=comfyui_func,
            image_analyzer=image_analyzer,
        )

        self.assertEqual(payload["result"]["processMethod"], "comfyui_edit")
        self.assertEqual(payload["result"]["desensitizedUrl"], "/api/cases/comfy-images/CASE-TEST/car_ai.png")
        self.assertIn("浙A12345", calls[0][0])
        self.assertIn("沪B·88888", calls[0][0])
        self.assertEqual(calls[0][1], "/tmp/uploads/CASE-TEST/car.jpg")
        self.assertEqual(payload["result"]["analysis"]["imageType"], "vehicle")
        self.assertEqual(payload["result"]["analysis"]["matchedReplacementsCount"], 1)

    def test_single_ai_generate_payload_only_uses_replacements_matched_by_image_llm(self):
        from cases import build_single_ai_generate_payload

        image_file = SimpleNamespace(
            id=2,
            case_id="CASE-TEST",
            original_name="id-card.jpg",
            file_path="/tmp/uploads/CASE-TEST/id-card.jpg",
            file_type="JPG",
        )
        calls = []

        def comfyui_func(prompt, base_image_path, save_path):
            calls.append((prompt, base_image_path, save_path))
            return {
                "outputPath": "/tmp/uploads/CASE-TEST/id-card_ai.png",
                "outputUrl": "/api/cases/comfy-images/CASE-TEST/id-card_ai.png",
                "filename": "id-card_ai.png",
            }

        def image_analyzer(_file_obj):
            return {
                "image_type": "id_card",
                "requires_comfyui": True,
                "sensitive_targets": [
                    {"type": "name", "text": "张三", "action": "comfyui_edit"}
                ],
            }

        payload = build_single_ai_generate_payload(
            image_file,
            "/tmp/uploads",
            known_replacements=[
                {"type": "name", "original": "张三", "replacement": "李某", "field": "content", "count": 1},
                {"type": "id", "original": "110101199001011234", "replacement": "110101199902023456", "field": "content", "count": 1},
            ],
            comfyui_func=comfyui_func,
            image_analyzer=image_analyzer,
        )

        self.assertIn("张三", calls[0][0])
        self.assertIn("李某", calls[0][0])
        self.assertNotIn("110101199001011234", calls[0][0])
        self.assertEqual(payload["result"]["analysis"]["matchedReplacementsCount"], 1)

    def test_single_ai_generate_payload_supports_fuzzy_match_for_plate_spacing(self):
        from cases import build_single_ai_generate_payload

        image_file = SimpleNamespace(
            id=4,
            case_id="CASE-TEST",
            original_name="vehicle.jpg",
            file_path="/tmp/uploads/CASE-TEST/vehicle.jpg",
            file_type="JPG",
        )
        calls = []

        def comfyui_func(prompt, base_image_path, save_path):
            calls.append((prompt, base_image_path, save_path))
            return {
                "outputPath": "/tmp/uploads/CASE-TEST/vehicle_ai.png",
                "outputUrl": "/api/cases/comfy-images/CASE-TEST/vehicle_ai.png",
                "filename": "vehicle_ai.png",
            }

        def image_analyzer(_file_obj):
            return {
                "image_type": "vehicle",
                "requires_comfyui": True,
                "sensitive_targets": [
                    {"type": "license_plate", "text": "浙A 12345", "action": "comfyui_replace"}
                ],
            }

        payload = build_single_ai_generate_payload(
            image_file,
            "/tmp/uploads",
            known_replacements=[
                {"type": "plate", "original": "浙A12345", "replacement": "沪B·88888", "field": "content", "count": 1},
            ],
            comfyui_func=comfyui_func,
            image_analyzer=image_analyzer,
        )

        self.assertIn("浙A12345", calls[0][0])
        self.assertIn("沪B·88888", calls[0][0])
        self.assertEqual(payload["result"]["analysis"]["matchedReplacementsCount"], 1)

    def test_single_ai_generate_payload_rejects_portrait_without_text_replacement_match(self):
        from cases import build_single_ai_generate_payload

        image_file = SimpleNamespace(
            id=5,
            case_id="CASE-TEST",
            original_name="portrait.jpg",
            file_path="/tmp/uploads/CASE-TEST/portrait.jpg",
            file_type="JPG",
        )

        def image_analyzer(_file_obj):
            return {
                "image_type": "portrait",
                "requires_comfyui": False,
                "sensitive_targets": [
                    {"type": "face", "description": "人脸", "action": "local_blur"}
                ],
            }

        with self.assertRaisesRegex(ValueError, "更适合模糊处理"):
            build_single_ai_generate_payload(
                image_file,
                "/tmp/uploads",
                known_replacements=[
                    {"type": "plate", "original": "浙A12345", "replacement": "沪B·88888", "field": "content", "count": 1}
                ],
                image_analyzer=image_analyzer,
            )

    def test_comfy_image_path_can_resolve_from_comfy_output_attachment_upload(self):
        from cases import resolve_comfy_image_file_path

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "ComfyUI" / "output" / "attachment" / "upload"
            image_path = root / "test" / "edited.jpg"
            image_path.parent.mkdir(parents=True)
            image_path.write_bytes(b"image")

            resolved = resolve_comfy_image_file_path("test/edited.jpg", [str(root)])

        self.assertEqual(resolved, str(image_path))


if __name__ == "__main__":
    unittest.main()
