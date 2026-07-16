import json
import os
import re
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional
from urllib import error as urlerror
from urllib import request as urlrequest


ALLOWED_ENTITY_TYPES = {"name", "id_card", "phone", "address", "license_plate"}
ALLOWED_FIELDS = {"title", "location", "description", "content"}


class LLMConfigError(RuntimeError):
    """LLM 配置缺失或格式错误。"""


class LLMServiceError(RuntimeError):
    """LLM 服务调用失败。"""


class LLMResponseError(RuntimeError):
    """LLM 返回内容无法解析为业务 JSON。"""


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise LLMConfigError(f"{name} 必须是数字") from exc


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise LLMConfigError(f"{name} 必须是整数") from exc


@dataclass
class LLMConfig:
    endpoint: str
    model: str
    api_key: str = ""
    timeout_seconds: int = 30
    temperature: float = 0.7
    top_p: float = 0.8
    repetition_penalty: float = 1.1
    enable_thinking: bool = True

    @classmethod
    def from_env(cls) -> "LLMConfig":
        host = (os.environ.get("LLM_HOST") or os.environ.get("LLM_IP") or "").strip()
        port = os.environ.get("LLM_PORT", "").strip()
        scheme = os.environ.get("LLM_SCHEME", "http").strip() or "http"
        api_path = os.environ.get("LLM_API_PATH", "/v1/chat/completions").strip()
        if not host or not port:
            raise LLMConfigError("请配置 LLM_HOST 和 LLM_PORT")
        if not api_path.startswith("/"):
            api_path = f"/{api_path}"
        endpoint = f"{scheme}://{host}:{port}{api_path}"

        model = os.environ.get("LLM_MODEL", "qwen").strip() or "qwen"
        return cls(
            endpoint=endpoint,
            model=model,
            api_key=os.environ.get("LLM_API_KEY", "").strip(),
            timeout_seconds=_env_int("LLM_TIMEOUT_SECONDS", 30),
            temperature=_env_float("LLM_TEMPERATURE", 0.7),
            top_p=_env_float("LLM_TOP_P", 0.8),
            repetition_penalty=_env_float("LLM_REPETITION_PENALTY", 1.1),
            enable_thinking=_env_bool("LLM_ENABLE_THINKING", True),
        )


USER_PROMPT_TEMPLATE = """你是“公安案例库入库审核前的案件文本敏感信息识别助手”。

【最高优先级输出要求】
你只能返回一个合法 JSON 对象。
不要返回 Markdown。
不要返回代码块。
不要返回解释说明。
不要返回自然语言前缀或后缀。
不要返回思考过程。
不要改写案件正文。
不要生成脱敏后的正文。
不要生成替换值。
如果没有识别到敏感信息，只返回 {{"entities":[]}}。

【你的任务】
请从下面 case_payload 的案情详情和案情内容中，识别需要脱敏的原文片段。
你只负责识别敏感原文，不负责替换。
后端会根据你返回的 JSON 生成虚拟替换值。

【只允许识别 enabled_types 中启用的类型】
- name：自然人姓名，包括真实姓名、化名、嫌疑人/被害人/证人/驾驶员/联系人后紧跟的姓名或“某”式姓名，例如“张三”“王某”“李某某”。不要把机构、部门、群组、职位、普通称谓当作姓名。
- id_card：居民身份证号，通常为 18 位数字或末位 X/x；如果原文身份证号包含空格或分隔符，text 必须保持原文格式。
- phone：手机号码，通常为 1 开头 11 位数字；如果原文手机号包含空格、短横线或括号，text 必须保持原文格式。
- address：能定位个人住址、案发具体地点、出租屋、门牌、房间号、楼栋单元、小区楼号的详细地址。包含省、市、区县、街道、路、巷、弄、小区、楼栋、单元、门牌号、房间号等组合。不要只返回宽泛城市名，除非字段明确只有该城市级住址。
- license_plate：机动车号牌，包含省份简称、字母和号码的完整车牌文本，例如“京A12345”“粤B·12345”“浙A 12345”。

【不要识别为敏感信息的内容】
- 案件编号、系统编号、卷宗编号。
- 日期、时间、年龄、金额、数量、百分比。
- 案由、罪名、案件类型、侦查阶段、法律条款。
- 机构名称、公安机关名称、部门名称、单位名称、学校名称。
- 职务、称谓、角色名称，例如“驾驶员”“被害人”“民警”“老师”“学生”，除非后面紧跟具体姓名。
- 物品型号、手机型号、车辆品牌型号、设备编号、普通关键词。
- 仅有城市名、区县名的宽泛地点，除非 case_payload 中对应字段明确表示该值就是个人住址或案发详细地点。

【字段来源】
case_payload.fields 中可能包含：
- title：案例标题
- location：案发地点或地点字段
- description：案例摘要
- content：案例正文，可能含 HTML 标签

如果 content 中有 HTML 标签，只识别可见文本里的敏感信息。
不要把 HTML 标签名、属性名、style、class、CSS、URL 片段作为敏感信息返回。

【实体返回规则】
1. 每个实体的 text 必须是输入原文中真实出现的、连续的、精确字符串。
2. 不要返回泛化词，不要编造输入中不存在的内容。
3. field 必须是 title、location、description、content 之一。
4. 同一个敏感字符串如果出现在多个字段，需要按不同 field 分别返回。
5. 同一字段中同一敏感字符串重复出现时，可以只返回一条，并用 count 表示出现次数。
6. count 必须是正整数；不确定时填 1。
7. confidence 必须是 0 到 1 之间的数字；不确定时可以省略。
8. enabled_types 没有启用的类别绝对不要返回。

【必须返回的 JSON 结构】
{{
  "entities": [
    {{
      "type": "name | id_card | phone | address | license_plate",
      "text": "原文中的精确敏感字符串",
      "field": "title | location | description | content",
      "start": 0,
      "end": 0,
      "count": 1,
      "confidence": 0.95
    }}
  ]
}}

【本次案情详情和案情内容】
case_payload:
{case_payload_json}
"""


JSON_REPAIR_PROMPT_TEMPLATE = """你上一次返回的内容不是合法 JSON。

请只把下面的内容修复为合法 JSON 对象，不要新增实体，不要删除原本明确存在的实体，不要解释，不要输出 Markdown。

合法 JSON 顶层结构必须是：
{{
  "entities": []
}}

待修复内容：
{invalid_model_output}
"""


def build_case_payload(case, enabled_types: Iterable[str]) -> Dict:
    """把案例对象转成发送给 vLLM 的最小业务载荷。"""
    return {
        "case_id": getattr(case, "id", ""),
        "enabled_types": [t for t in enabled_types if t in ALLOWED_ENTITY_TYPES],
        "case_detail": {
            "type": getattr(case, "type", ""),
            "type_name": getattr(case, "type_name", ""),
            "date": getattr(case, "date", ""),
        },
        "fields": {
            "title": getattr(case, "title", "") or "",
            "location": getattr(case, "location", "") or "",
            "description": getattr(case, "description", "") or "",
            "content": getattr(case, "content", "") or "",
        },
    }


def build_user_prompt(case_payload: Dict) -> str:
    payload_json = json.dumps(case_payload, ensure_ascii=False, indent=2)
    return USER_PROMPT_TEMPLATE.format(case_payload_json=payload_json)


def build_repair_prompt(invalid_model_output: str) -> str:
    return JSON_REPAIR_PROMPT_TEMPLATE.format(invalid_model_output=invalid_model_output)


def build_chat_request(case_payload: Dict, config: LLMConfig, repair_prompt: Optional[str] = None) -> Dict:
    content = repair_prompt if repair_prompt is not None else build_user_prompt(case_payload)
    return {
        "model": config.model,
        "messages": [{"role": "user", "content": content}],
        "temperature": config.temperature,
        "top_p": config.top_p,
        "repetition_penalty": config.repetition_penalty,
        "chat_template_kwargs": {"enable_thinking": config.enable_thinking},
    }


def extract_json_object(text: str) -> Dict:
    if not isinstance(text, str):
        raise LLMResponseError("模型返回内容不是字符串")

    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    cleaned = cleaned.replace("```json", "").replace("```JSON", "").replace("```", "")
    decoder = json.JSONDecoder()
    for idx, char in enumerate(cleaned):
        if char != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(cleaned[idx:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "entities" in obj:
            return obj
    raise LLMResponseError("模型返回内容中未找到合法 JSON 对象")


def _extract_message_content(payload: Dict) -> str:
    choices = payload.get("choices") or []
    if not choices:
        raise LLMResponseError("模型响应缺少 choices")
    first = choices[0]
    if isinstance(first.get("message"), dict):
        content = first["message"].get("content")
        if isinstance(content, str):
            return content
    if isinstance(first.get("text"), str):
        return first["text"]
    raise LLMResponseError("模型响应缺少 message.content")


def _post_chat(
    request_payload: Dict,
    config: LLMConfig,
    urlopen: Callable = urlrequest.urlopen,
) -> Dict:
    body = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    req = urlrequest.Request(config.endpoint, data=body, headers=headers, method="POST")

    try:
        with urlopen(req, timeout=config.timeout_seconds) as resp:
            raw = resp.read().decode("utf-8")
    except urlerror.URLError as exc:
        raise LLMServiceError("脱敏服务不可用") from exc
    except TimeoutError as exc:
        raise LLMServiceError("脱敏服务超时") from exc

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMResponseError("模型 HTTP 响应不是合法 JSON") from exc


def call_llm_entities(
    case_payload: Dict,
    config: Optional[LLMConfig] = None,
    urlopen: Callable = urlrequest.urlopen,
) -> List[Dict]:
    config = config or LLMConfig.from_env()
    response_payload = _post_chat(build_chat_request(case_payload, config), config, urlopen)
    content = _extract_message_content(response_payload)
    try:
        result = extract_json_object(content)
    except LLMResponseError:
        repair_payload = _post_chat(
            build_chat_request(case_payload, config, build_repair_prompt(content)),
            config,
            urlopen,
        )
        result = extract_json_object(_extract_message_content(repair_payload))

    entities = result.get("entities")
    if not isinstance(entities, list):
        raise LLMResponseError("entities 必须是数组")
    return entities


def filter_entities(entities: Iterable[Dict], case_payload: Dict, min_confidence: float = 0.6) -> List[Dict]:
    fields = case_payload.get("fields") or {}
    enabled_types = set(case_payload.get("enabled_types") or [])
    filtered = []
    seen = set()

    for entity in entities:
        if not isinstance(entity, dict):
            continue
        entity_type = entity.get("type")
        field = entity.get("field")
        text = entity.get("text")
        if entity_type not in ALLOWED_ENTITY_TYPES or entity_type not in enabled_types:
            continue
        if field not in ALLOWED_FIELDS or not isinstance(text, str) or not text:
            continue
        if text not in (fields.get(field) or ""):
            continue
        confidence = entity.get("confidence")
        if isinstance(confidence, (int, float)) and confidence < min_confidence:
            continue
        key = (entity_type, field, text)
        if key in seen:
            continue
        seen.add(key)
        item = dict(entity)
        try:
            item["count"] = max(1, int(item.get("count") or 1))
        except (TypeError, ValueError):
            item["count"] = 1
        filtered.append(item)

    return filtered
