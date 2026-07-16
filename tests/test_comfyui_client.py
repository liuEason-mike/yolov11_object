import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


class _FakeResponse:
    task_id = 42
    message = "edited_vehicle.png"


class _FakeStub:
    def __init__(self):
        self.calls = []

    def RunEditFlow(self, request, timeout=None):
        self.calls.append((request, timeout))
        return _FakeResponse()


class _FailingStub:
    def RunEditFlow(self, request, timeout=None):
        raise RuntimeError("grpc unavailable")


class ComfyUIClientTests(unittest.TestCase):
    def test_config_reads_grpc_env(self):
        from comfyui_client import ComfyUIConfig

        env = {
            "COMFYUI_GRPC_HOST": "192.168.1.20",
            "COMFYUI_GRPC_PORT": "50052",
            "COMFYUI_GRPC_TIMEOUT_SECONDS": "90",
            "COMFYUI_OUTPUT_PATH": "/tmp/comfy-output",
            "COMFYUI_SAVE_SUBDIR": "casebase",
            "COMFYUI_BASE_IMAGE_PREFIX": "output_bind/attachment/upload",
            "SHARED_UPLOAD_ROOT": "/data/attachment/upload",
        }
        with patch.dict(os.environ, env, clear=True):
            config = ComfyUIConfig.from_env()

        self.assertEqual(config.target, "192.168.1.20:50052")
        self.assertEqual(config.timeout_seconds, 90)
        self.assertEqual(config.output_path, "/tmp/comfy-output")
        self.assertEqual(config.save_subdir, "casebase")
        self.assertEqual(config.base_image_prefix, "output_bind/attachment/upload")
        self.assertEqual(config.shared_upload_root, "/data/attachment/upload")

    def test_grpc_channel_options_disable_http_proxy(self):
        from comfyui_client import grpc_channel_options

        self.assertIn(("grpc.enable_http_proxy", 0), grpc_channel_options())

    def test_plate_prompt_contains_original_and_replacement_plate(self):
        from comfyui_client import build_plate_replace_prompt

        prompt = build_plate_replace_prompt("浙A12345", "沪B·88888")

        self.assertIn("浙A12345", prompt)
        self.assertIn("沪B·88888", prompt)
        self.assertIn("最清晰或最大的一个车牌", prompt)

    def test_run_edit_flow_uses_injected_stub(self):
        from comfyui_client import ComfyUIConfig, run_edit_flow

        stub = _FakeStub()
        config = ComfyUIConfig(
            host="127.0.0.1",
            port=50051,
            timeout_seconds=12,
            output_path="/app/ComfyUI/output",
            save_subdir="attachment/upload",
            base_image_prefix="output_bind/attachment/upload",
            shared_upload_root="/data/attachment/upload",
        )

        result = run_edit_flow(
            prompts="replace plate",
            base_image_path="/data/attachment/upload/CASE-TEST/input.png",
            save_path="attachment/upload/CASE-TEST/output.png",
            config=config,
            stub=stub,
        )

        self.assertEqual(result["taskId"], 42)
        self.assertEqual(result["filename"], "edited_vehicle.png")
        self.assertEqual(stub.calls[0][0].prompts, "replace plate")
        self.assertEqual(stub.calls[0][0].base_image_path, "output_bind/attachment/upload/CASE-TEST/input.png")
        self.assertEqual(stub.calls[0][0].save_path, "attachment/upload/CASE-TEST/output.png")
        self.assertEqual(stub.calls[0][1], 12)
        self.assertEqual(result["outputPath"], "/data/attachment/upload/CASE-TEST/edited_vehicle.png")
        self.assertEqual(result["outputRelativePath"], "attachment/upload/CASE-TEST/edited_vehicle.png")
        self.assertEqual(result["outputUrl"], "/api/cases/comfy-images/CASE-TEST/edited_vehicle.png")

    def test_run_edit_flow_keeps_comfyui_relative_base_image(self):
        from comfyui_client import ComfyUIConfig, run_edit_flow

        stub = _FakeStub()
        config = ComfyUIConfig(
            host="127.0.0.1",
            port=50051,
            timeout_seconds=12,
            output_path="/app/ComfyUI/output",
            save_subdir="attachment/upload",
            base_image_prefix="output_bind/attachment/upload",
            shared_upload_root="/data/attachment/upload",
        )

        run_edit_flow(
            prompts="replace plate",
            base_image_path="output_bind/attachment/upload/test/car_test.jpg",
            save_path="attachment/upload/test/output.png",
            config=config,
            stub=stub,
        )

        self.assertEqual(stub.calls[0][0].base_image_path, "output_bind/attachment/upload/test/car_test.jpg")

    def test_base_image_path_uses_output_bind_relative_path(self):
        from comfyui_client import ComfyUIConfig, resolve_base_image_path

        config = ComfyUIConfig(
            base_image_prefix="output_bind/attachment/upload",
            shared_upload_root="/data/attachment/upload",
        )

        resolved = resolve_base_image_path("/data/attachment/upload/test/car_test.jpg", config)

        self.assertEqual(resolved, "output_bind/attachment/upload/test/car_test.jpg")

    def test_run_edit_flow_wraps_grpc_errors(self):
        from comfyui_client import ComfyUIConfig, ComfyUIServiceError, run_edit_flow

        with self.assertRaises(ComfyUIServiceError):
            run_edit_flow(
                prompts="replace plate",
                base_image_path="/tmp/input.png",
                save_path="casebase/output.png",
                config=ComfyUIConfig(),
                stub=_FailingStub(),
            )


if __name__ == "__main__":
    unittest.main()
