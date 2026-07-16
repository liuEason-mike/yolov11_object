"""统一脱敏替换映射。

本模块不依赖 Flask，负责在正文、附件文字和图片识别结果之间复用同一套
“原文 -> 虚拟值”映射，避免同一个姓名、手机号或车牌在不同位置被替换成不同值。
"""
import random


ENTITY_TYPE_ALIASES = {
    "name": "name",
    "id": "id_card",
    "id_card": "id_card",
    "phone": "phone",
    "address": "address",
    "plate": "license_plate",
    "license_plate": "license_plate",
}


REPLACEMENT_OUTPUT_TYPES = {
    "name": "name",
    "id_card": "id",
    "phone": "phone",
    "address": "address",
    "license_plate": "plate",
}


class ReplacementContext:
    """维护单个自动脱敏任务内的统一替换映射。"""

    def __init__(self, seed=None):
        self._random = random.Random(seed)
        self._replacement_map = {}
        self.replacements = []

    def normalize_type(self, entity_type):
        """兼容现有前端类型和 LLM 类型命名。"""
        return ENTITY_TYPE_ALIASES.get(entity_type, entity_type)

    def output_type(self, entity_type):
        normalized = self.normalize_type(entity_type)
        return REPLACEMENT_OUTPUT_TYPES.get(normalized, normalized)

    def replacement_for(self, entity_type, original):
        """为敏感原文生成稳定虚拟值；同一类型和原文复用同一替换值。"""
        normalized = self.normalize_type(entity_type)
        key = (normalized, original)
        if key in self._replacement_map:
            return self._replacement_map[key]

        if normalized == "name":
            replacement = self._generate_name(original)
        elif normalized == "id_card":
            replacement = self._generate_id_card()
        elif normalized == "phone":
            replacement = self._generate_phone()
        elif normalized == "address":
            replacement = self._generate_address()
        elif normalized == "license_plate":
            replacement = self._generate_license_plate()
        else:
            replacement = original

        self._replacement_map[key] = replacement
        return replacement

    def apply_entities_to_fields(self, fields, entities):
        """按实体清单替换字段内容，并把替换明细追加到统一 replacements。"""
        result = dict(fields or {})
        seen = set()

        for entity in entities or []:
            if not isinstance(entity, dict):
                continue
            entity_type = self.normalize_type(entity.get("type"))
            field = entity.get("field")
            original = entity.get("text")
            if not field or not isinstance(original, str) or not original:
                continue
            if field not in result:
                continue
            current = result.get(field) or ""
            hit_count = current.count(original)
            if hit_count <= 0:
                continue

            replacement = self.replacement_for(entity_type, original)
            result[field] = current.replace(original, replacement)
            replacement_key = (entity_type, field, original)
            if replacement_key in seen:
                continue
            seen.add(replacement_key)
            self.replacements.append({
                "type": self.output_type(entity_type),
                "original": original,
                "replacement": replacement,
                "field": field,
                "count": hit_count,
            })

        return result

    def _generate_name(self, original):
        surnames = "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
        if "某" in original:
            given = "某" * max(1, min(len(original) - 1, 2))
        else:
            given_len = max(1, min(len(original) - 1, 2))
            given = "".join(self._random.choice("明华强伟芳娜秀英敏静丽刚磊洋勇艳杰娟涛") for _ in range(given_len))
        return self._random.choice(surnames) + given

    def _generate_id_card(self):
        area = self._random.choice(["110101", "310115", "440106", "330102", "510104", "420106"])
        birth = f"{self._random.randint(1960, 2002)}{self._random.randint(1, 12):02d}{self._random.randint(1, 28):02d}"
        seq = f"{self._random.randint(100, 999)}"
        check = self._random.choice("0123456789X")
        return f"{area}{birth}{seq}{check}"

    def _generate_phone(self):
        prefix = self._random.choice(["130", "131", "132", "133", "135", "136", "137", "138", "139", "150", "151", "152", "155", "156", "157", "158", "159", "180", "181", "182", "183", "185", "186", "187", "188", "189"])
        return prefix + "".join(str(self._random.randint(0, 9)) for _ in range(8))

    def _generate_address(self):
        return (
            self._random.choice(["北京市", "上海市", "广东省广州市", "浙江省杭州市", "四川省成都市", "湖北省武汉市"])
            + self._random.choice(["朝阳区", "海淀区", "浦东新区", "天河区", "西湖区", "锦江区"])
            + self._random.choice(["中山路", "人民路", "建设路", "和平路", "解放路", "文化路"])
            + f"{self._random.randint(1, 200)}号"
        )

    def _generate_license_plate(self):
        prefix = self._random.choice(["京A", "京B", "沪A", "沪B", "粤A", "粤B", "浙A", "苏A", "川A", "鄂A", "鲁A"])
        chars = "".join(self._random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(5))
        return f"{prefix}·{chars}"
