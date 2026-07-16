import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


def _case_file(file_id, name, path, file_type):
    return SimpleNamespace(
        id=file_id,
        case_id="CASE-TEST",
        original_name=name,
        saved_name=os.path.basename(path),
        file_path=path,
        file_type=file_type,
        file_size=os.path.getsize(path) if os.path.exists(path) else 0,
    )


class AttachmentDesensitizerTests(unittest.TestCase):
    def test_direct_image_local_blur_returns_preview_result(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "face.jpg")
            Path(image_path).write_bytes(b"fake-image")
            file_obj = _case_file(1, "face.jpg", image_path, "JPG")
            calls = []

            def image_analyzer(_file_obj):
                return {
                    "image_type": "portrait",
                    "requires_comfyui": False,
                    "sensitive_targets": [{"type": "face", "action": "local_blur"}],
                }

            def local_blur_func(path, output_dir, options):
                calls.append((path, output_dir, options))
                out = os.path.join(output_dir, "face_blur.jpg")
                Path(out).write_bytes(b"blurred")
                return {"desensitized_path": out, "regions_count": 1, "detected_regions": [{"type": "face"}]}

            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                ReplacementContext(seed=1),
                tmpdir,
                image_analyzer=image_analyzer,
                local_blur_func=local_blur_func,
            )

            self.assertEqual(len(result["imageResults"]), 1)
            self.assertEqual(result["imageResults"][0]["processMethod"], "local_blur")
            self.assertFalse(result["imageResults"][0]["fallbackUsed"])
            self.assertEqual(calls[0][0], image_path)

    def test_direct_image_comfyui_replace_records_plate_mapping(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "vehicle.jpg")
            Path(image_path).write_bytes(b"fake-image")
            file_obj = _case_file(2, "vehicle.jpg", image_path, "JPG")
            prompts = []

            def image_analyzer(_file_obj):
                return {
                    "image_type": "vehicle",
                    "requires_comfyui": True,
                    "sensitive_targets": [
                        {"type": "license_plate", "text": "浙A12345", "action": "comfyui_replace"}
                    ],
                }

            def comfyui_func(prompt, base_image_path, save_path):
                prompts.append((prompt, base_image_path, save_path))
                out = os.path.join(tmpdir, "vehicle_comfy.png")
                Path(out).write_bytes(b"edited")
                return {"taskId": 9, "filename": "vehicle_comfy.png", "outputPath": out}

            context = ReplacementContext(seed=2)
            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                context,
                tmpdir,
                image_analyzer=image_analyzer,
                comfyui_func=comfyui_func,
            )

            self.assertEqual(result["imageResults"][0]["processMethod"], "comfyui_replace")
            self.assertIn(context.replacement_for("license_plate", "浙A12345"), prompts[0][0])
            self.assertEqual(context.replacements[0]["original"], "浙A12345")
            self.assertEqual(context.replacements[0]["field"], "image:2")

    def test_direct_image_comfyui_replace_uses_output_path_base_image(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext

        with tempfile.TemporaryDirectory() as tmpdir:
            upload_dir = os.path.join(tmpdir, "attachment", "upload")
            case_dir = os.path.join(upload_dir, "CASE-TEST")
            os.makedirs(case_dir)
            image_path = os.path.join(case_dir, "uuid-saved-name.jpg")
            Path(image_path).write_bytes(b"fake-image")
            file_obj = _case_file(6, "car_images.jpg", image_path, "JPG")
            prompts = []

            def image_analyzer(_file_obj):
                return {
                    "image_type": "vehicle",
                    "requires_comfyui": True,
                    "sensitive_targets": [
                        {"type": "license_plate", "text": "浙A12345", "action": "comfyui_replace"}
                    ],
                }

            def comfyui_func(prompt, base_image_path, save_path):
                prompts.append((prompt, base_image_path, save_path))
                out = os.path.join(case_dir, "vehicle_comfy.png")
                Path(out).write_bytes(b"edited")
                return {
                    "taskId": 9,
                    "filename": "vehicle_comfy.png",
                    "outputPath": out,
                    "outputUrl": "/api/cases/comfy-images/CASE-TEST/vehicle_comfy.png",
                }

            with patch.dict(os.environ, {
                "SHARED_UPLOAD_ROOT": upload_dir,
                "COMFYUI_BASE_IMAGE_PREFIX": "output_bind/attachment/upload",
                "COMFYUI_SAVE_SUBDIR": "attachment/upload",
            }, clear=False):
                context = ReplacementContext(seed=2)
                result = desensitize_case_attachments(
                    "CASE-TEST",
                    [file_obj],
                    context,
                    upload_dir,
                    image_analyzer=image_analyzer,
                    comfyui_func=comfyui_func,
                )

            self.assertEqual(prompts[0][1], "output_bind/attachment/upload/CASE-TEST/uuid-saved-name.jpg")
            self.assertEqual(prompts[0][2], "attachment/upload/CASE-TEST/uuid-saved-name_comfy.png")
            self.assertEqual(result["imageResults"][0]["desensitizedUrl"], "/api/cases/comfy-images/CASE-TEST/vehicle_comfy.png")
            self.assertIn(context.replacement_for("license_plate", "浙A12345"), prompts[0][0])

    def test_comfyui_failure_falls_back_to_local_blur(self):
        from attachment_desensitizer import desensitize_case_attachments
        from comfyui_client import ComfyUIServiceError
        from desensitization_replacements import ReplacementContext

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "vehicle.jpg")
            Path(image_path).write_bytes(b"fake-image")
            file_obj = _case_file(3, "vehicle.jpg", image_path, "JPG")

            def image_analyzer(_file_obj):
                return {
                    "image_type": "vehicle",
                    "requires_comfyui": True,
                    "sensitive_targets": [
                        {"type": "license_plate", "text": "浙A12345", "action": "comfyui_replace"}
                    ],
                }

            def comfyui_func(prompt, base_image_path, save_path):
                raise ComfyUIServiceError("down")

            def local_blur_func(path, output_dir, options):
                out = os.path.join(output_dir, "fallback.jpg")
                Path(out).write_bytes(b"blurred")
                return {"desensitized_path": out, "regions_count": 1, "detected_regions": [{"type": "plate"}]}

            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                ReplacementContext(seed=3),
                tmpdir,
                image_analyzer=image_analyzer,
                comfyui_func=comfyui_func,
                local_blur_func=local_blur_func,
            )

            self.assertEqual(result["imageResults"][0]["processMethod"], "local_blur")
            self.assertTrue(result["imageResults"][0]["fallbackUsed"])
            self.assertEqual(result["errors"], [])

    def test_docx_text_is_saved_as_desensitized_copy(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext
        from docx import Document

        with tempfile.TemporaryDirectory() as tmpdir:
            docx_path = os.path.join(tmpdir, "case.docx")
            doc = Document()
            doc.add_paragraph("联系人张三，手机号13800138000。")
            doc.save(docx_path)
            file_obj = _case_file(4, "case.docx", docx_path, "DOCX")

            def text_entity_provider(_file_obj, text, field):
                return [
                    {"type": "name", "text": "张三", "field": field},
                    {"type": "phone", "text": "13800138000", "field": field},
                ]

            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                ReplacementContext(seed=4),
                tmpdir,
                text_entity_provider=text_entity_provider,
            )

            self.assertEqual(len(result["attachmentResults"]), 1)
            out_path = result["attachmentResults"][0]["desensitizedPath"]
            self.assertNotEqual(out_path, docx_path)
            self.assertTrue(os.path.exists(out_path))
            new_doc = Document(out_path)
            text = "\n".join(p.text for p in new_doc.paragraphs)
            self.assertNotIn("张三", text)
            self.assertNotIn("13800138000", text)

    def test_docx_embedded_images_are_processed_and_written_back(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext
        from docx import Document
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "embedded.png")
            Image.new("RGB", (12, 12), color=(255, 0, 0)).save(image_path)

            docx_path = os.path.join(tmpdir, "embedded_only.docx")
            doc = Document()
            doc.add_picture(image_path)
            doc.save(docx_path)
            file_obj = _case_file(7, "embedded_only.docx", docx_path, "DOCX")

            def text_entity_provider(_file_obj, _text, _field):
                return []

            def image_analyzer(_file_obj):
                return {
                    "image_type": "portrait",
                    "requires_comfyui": False,
                    "sensitive_targets": [{"type": "face", "action": "local_blur"}],
                }

            def local_blur_func(_path, output_dir, _options):
                out = os.path.join(output_dir, "embedded_blur.png")
                Image.new("RGB", (12, 12), color=(0, 0, 255)).save(out)
                return {
                    "desensitized_path": out,
                    "regions_count": 1,
                    "detected_regions": [{"type": "face"}],
                }

            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                ReplacementContext(seed=9),
                tmpdir,
                text_entity_provider=text_entity_provider,
                image_analyzer=image_analyzer,
                local_blur_func=local_blur_func,
            )

            self.assertEqual(len(result["attachmentResults"]), 1)
            attachment_result = result["attachmentResults"][0]
            self.assertEqual(attachment_result["processMethod"], "docx_embedded_images")
            self.assertEqual(attachment_result["replaceCount"], 0)
            self.assertEqual(len(attachment_result["embeddedImages"]), 1)
            embedded = attachment_result["embeddedImages"][0]
            self.assertEqual(embedded["processMethod"], "local_blur")
            self.assertEqual(embedded["status"], "processed")
            self.assertTrue(os.path.exists(embedded["originalPath"]))
            self.assertTrue(os.path.exists(embedded["desensitizedPath"]))

            out_path = attachment_result["desensitizedPath"]
            self.assertTrue(os.path.exists(out_path))
            with ZipFile(out_path) as archive:
                media_names = [name for name in archive.namelist() if name.startswith("word/media/")]
                self.assertEqual(len(media_names), 1)
                media_bytes = archive.read(media_names[0])
            self.assertEqual(media_bytes, Path(embedded["desensitizedPath"]).read_bytes())

    def test_image_result_normalizes_numpy_region_values(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext
        import numpy as np

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "plate.jpg")
            Path(image_path).write_bytes(b"fake-image")
            file_obj = _case_file(8, "plate.jpg", image_path, "JPG")

            def image_analyzer(_file_obj):
                return {
                    "image_type": "vehicle",
                    "requires_comfyui": False,
                    "sensitive_targets": [{"type": "license_plate", "action": "local_blur"}],
                }

            def local_blur_func(_path, output_dir, _options):
                out = os.path.join(output_dir, "plate_blur.jpg")
                Path(out).write_bytes(b"blurred")
                return {
                    "desensitized_path": out,
                    "regions_count": np.int32(1),
                    "detected_regions": [{"x": np.int32(3), "y": np.int32(4), "w": np.int32(5), "h": np.int32(6)}],
                }

            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                ReplacementContext(seed=10),
                tmpdir,
                image_analyzer=image_analyzer,
                local_blur_func=local_blur_func,
            )

            region = result["imageResults"][0]["detectedRegions"][0]
            self.assertIsInstance(result["imageResults"][0]["regionsCount"], int)
            self.assertIsInstance(region["x"], int)
            self.assertIsInstance(region["y"], int)
            self.assertIsInstance(region["w"], int)
            self.assertIsInstance(region["h"], int)

    def test_single_image_analysis_error_is_reported_without_raising(self):
        from attachment_desensitizer import desensitize_case_attachments
        from desensitization_replacements import ReplacementContext

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "bad.jpg")
            Path(image_path).write_bytes(b"fake-image")
            file_obj = _case_file(5, "bad.jpg", image_path, "JPG")

            def image_analyzer(_file_obj):
                raise RuntimeError("model failed")

            result = desensitize_case_attachments(
                "CASE-TEST",
                [file_obj],
                ReplacementContext(seed=5),
                tmpdir,
                image_analyzer=image_analyzer,
            )

            self.assertEqual(result["imageResults"], [])
            self.assertEqual(result["errors"][0]["fileId"], 5)
            self.assertEqual(result["errors"][0]["fileName"], "bad.jpg")


if __name__ == "__main__":
    unittest.main()
