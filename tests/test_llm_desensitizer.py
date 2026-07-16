import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


class _FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return io.BytesIO(self.payload)

    def __exit__(self, exc_type, exc, tb):
        return False


class LLMDesensitizerTests(unittest.TestCase):
    def test_config_builds_endpoint_from_env_host_and_port(self):
        from llm_desensitizer import LLMConfig

        env = {
            "LLM_HOST": "192.168.1.11",
            "LLM_PORT": "8101",
            "LLM_MODEL": "qwen",
            "LLM_SCHEME": "http",
        }
        with patch.dict(os.environ, env, clear=True):
            config = LLMConfig.from_env()

        self.assertEqual(config.endpoint, "http://192.168.1.11:8101/v1/chat/completions")
        self.assertEqual(config.model, "qwen")

    def test_extracts_json_object_from_vllm_text_with_thinking(self):
        from llm_desensitizer import extract_json_object

        content = """
        <think>先分析一下，但这些内容不应该进业务结果。</think>
        下面是结果：
        ```json
        {"entities":[{"type":"phone","text":"13800138000","field":"content","count":1}]}
        ```
        """

        parsed = extract_json_object(content)

        self.assertEqual(parsed["entities"][0]["type"], "phone")
        self.assertEqual(parsed["entities"][0]["text"], "13800138000")

    def test_chat_request_uses_user_only_prompt(self):
        from llm_desensitizer import LLMConfig, build_chat_request

        config = LLMConfig(
            endpoint="http://127.0.0.1:8000/v1/chat/completions",
            model="qwen",
        )
        payload = {
            "case_id": "CASE-2026-001",
            "enabled_types": ["name", "phone"],
            "case_detail": {"type": "traffic", "type_name": "交通事故", "date": "2026-01-01"},
            "fields": {"title": "", "location": "", "description": "", "content": "张三 13800138000"},
        }

        request_payload = build_chat_request(payload, config)

        self.assertEqual(len(request_payload["messages"]), 1)
        self.assertEqual(request_payload["messages"][0]["role"], "user")
        self.assertIn("你只能返回一个合法 JSON 对象", request_payload["messages"][0]["content"])
        self.assertIn('"case_id": "CASE-2026-001"', request_payload["messages"][0]["content"])

    def test_call_llm_entities_posts_to_endpoint_and_parses_entities(self):
        from llm_desensitizer import LLMConfig, call_llm_entities

        config = LLMConfig(
            endpoint="http://127.0.0.1:8000/v1/chat/completions",
            model="qwen",
            timeout_seconds=5,
        )
        case_payload = {
            "case_id": "CASE-2026-001",
            "enabled_types": ["phone"],
            "case_detail": {},
            "fields": {"content": "手机号13800138000", "title": "", "location": "", "description": ""},
        }
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append((request, timeout))
            return _FakeResponse({
                "choices": [
                    {
                        "message": {
                            "content": '{"entities":[{"type":"phone","text":"13800138000","field":"content","count":1}]}'
                        }
                    }
                ]
            })

        entities = call_llm_entities(case_payload, config=config, urlopen=fake_urlopen)

        self.assertEqual(calls[0][1], 5)
        self.assertEqual(calls[0][0].full_url, config.endpoint)
        self.assertEqual(entities[0]["text"], "13800138000")


if __name__ == "__main__":
    unittest.main()
