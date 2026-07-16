import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


class ReplacementContextTests(unittest.TestCase):
    def test_replacement_for_same_original_is_stable(self):
        from desensitization_replacements import ReplacementContext

        context = ReplacementContext(seed=7)

        first = context.replacement_for("license_plate", "浙A12345")
        second = context.replacement_for("license_plate", "浙A12345")

        self.assertEqual(first, second)
        self.assertNotEqual(first, "浙A12345")

    def test_apply_entities_reuses_replacement_across_fields(self):
        from desensitization_replacements import ReplacementContext

        context = ReplacementContext(seed=11)
        fields = {
            "content": "张三驾驶浙A12345发生事故，张三现场报警。",
            "description": "张三驾驶车辆发生事故。",
        }
        entities = [
            {"type": "name", "text": "张三", "field": "content"},
            {"type": "name", "text": "张三", "field": "description"},
            {"type": "license_plate", "text": "浙A12345", "field": "content"},
        ]

        result = context.apply_entities_to_fields(fields, entities)
        name_replacement = context.replacement_for("name", "张三")
        plate_replacement = context.replacement_for("license_plate", "浙A12345")

        self.assertIn(name_replacement, result["content"])
        self.assertIn(name_replacement, result["description"])
        self.assertIn(plate_replacement, result["content"])
        self.assertNotIn("张三", result["content"])
        self.assertNotIn("浙A12345", result["content"])
        self.assertEqual(
            [item["replacement"] for item in context.replacements if item["original"] == "张三"],
            [name_replacement, name_replacement],
        )

    def test_attachment_only_sensitive_item_is_added_to_unified_replacements(self):
        from desensitization_replacements import ReplacementContext

        context = ReplacementContext(seed=13)
        fields = {"attachment:12": "附件联系人手机号为13800138000。"}
        entities = [{"type": "phone", "text": "13800138000", "field": "attachment:12"}]

        result = context.apply_entities_to_fields(fields, entities)

        self.assertNotIn("13800138000", result["attachment:12"])
        self.assertEqual(len(context.replacements), 1)
        self.assertEqual(context.replacements[0]["type"], "phone")
        self.assertEqual(context.replacements[0]["field"], "attachment:12")
        self.assertEqual(context.replacements[0]["original"], "13800138000")


if __name__ == "__main__":
    unittest.main()
