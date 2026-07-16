"""多模态 LLM 图片分析结果解析。

本模块只负责构建提示词与校验模型返回 JSON，不在这里绑定具体传图协议。
真实调用可以在后续用 HTTP/OpenAI-compatible 客户端注入。
"""
import json
import base64
import mimetypes
import re
from urllib import error as urlerror
from urllib import request as urlrequest

from llm_desensitizer import LLMConfig, LLMServiceError


class ImageLLMResponseError(RuntimeError):
    """图片 LLM 返回内容无法解析为业务 JSON。"""


TARGET_TYPE_ALIASES = {
    "plate": "license_plate",
    "car_plate": "license_plate",
    "license_plate": "license_plate",
    "id_number": "id_card_number",
    "id_card": "id_card_number",
    "id_card_number": "id_card_number",
    "person_face": "face",
    "portrait": "face",
    "face": "face",
    "name": "name",
    "address": "address",
    "other": "other",
}

ALLOWED_ACTIONS = {"local_blur", "comfyui_replace", "comfyui_edit", "review"}


def extract_image_analysis_json(text):
    """从模型输出中提取第一个包含 sensitive_targets 的 JSON 对象。"""
    if not isinstance(text, str):
        raise ImageLLMResponseError("图片模型返回内容不是字符串")

    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    cleaned = cleaned.replace("```json", "").replace("```JSON", "").replace("```", "")
    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(cleaned[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "sensitive_targets" in obj:
            return obj
    raise ImageLLMResponseError("图片模型返回内容中未找到合法 JSON 对象")


def normalize_image_analysis(payload):
    """校验并规范化图片分析结果，方便后续附件脱敏编排使用。"""
    if not isinstance(payload, dict):
        raise ImageLLMResponseError("图片分析结果必须是 JSON 对象")

    targets = payload.get("sensitive_targets")
    if not isinstance(targets, list):
        raise ImageLLMResponseError("sensitive_targets 必须是数组")

    normalized_targets = []
    requires_comfyui = bool(payload.get("requires_comfyui"))
    for target in targets:
        if not isinstance(target, dict):
            continue
        raw_type = target.get("type") or "other"
        target_type = TARGET_TYPE_ALIASES.get(raw_type, "other")
        action = target.get("action") or "review"
        if action not in ALLOWED_ACTIONS:
            action = "review"
        if action.startswith("comfyui"):
            requires_comfyui = True
        normalized_targets.append({
            "type": target_type,
            "text": target.get("text") or "",
            "description": target.get("description") or "",
            "action": action,
        })

    return {
        "image_type": payload.get("image_type") or "other",
        "sensitive_targets": normalized_targets,
        "requires_comfyui": requires_comfyui,
        "reason": payload.get("reason") or "",
    }


def build_image_analysis_prompt(context):
    """构建图片敏感目标识别提示词。"""
    context_json = json.dumps(context or {}, ensure_ascii=False, indent=2)
    return f"""你是公安案例库附件图片脱敏前的多模态识别助手。

你只能返回一个合法 JSON 对象，不要返回 Markdown、代码块、解释、思考过程或脱敏后的图片内容。

任务：
1. 判断附件图片类型。
2. 判断图片中是否包含车牌、身份证、姓名、地址、人脸等敏感目标。
3. 如果图片车牌需要和已知替换映射保持一致，请在 sensitive_targets 中返回原车牌 text，并建议 action 为 comfyui_replace。
4. 如果只需要普通模糊，请建议 action 为 local_blur。
5. 不要返回坐标框，坐标定位和生成式替换由后续图像处理服务负责。

必须返回 JSON：
{{
  "image_type": "vehicle | id_card | portrait | document_image | other",
  "sensitive_targets": [
    {{
      "type": "license_plate | id_card_number | name | address | face | other",
      "text": "识别出的敏感原文，可为空",
      "description": "目标描述",
      "action": "local_blur | comfyui_replace | comfyui_edit | review"
    }}
  ],
  "requires_comfyui": true,
  "reason": "处理原因"
}}

本次图片上下文：
{context_json}
"""


def call_image_analysis(image_path, context, config=None, urlopen=urlrequest.urlopen):
    """调用 OpenAI-compatible 多模态 LLM 分析图片并返回规范化结果。"""
    config = config or LLMConfig.from_env()
    request_payload = build_image_chat_request(image_path, context, config)
    body = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    req = urlrequest.Request(config.endpoint, data=body, headers=headers, method="POST")

    try:
        with urlopen(req, timeout=config.timeout_seconds) as resp:
            raw = resp.read().decode("utf-8")
    except urlerror.URLError as exc:
        raise LLMServiceError("图片识别服务不可用") from exc
    except TimeoutError as exc:
        raise LLMServiceError("图片识别服务超时") from exc

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ImageLLMResponseError("图片模型 HTTP 响应不是合法 JSON") from exc

    content = _extract_message_content(payload)
    return normalize_image_analysis(extract_image_analysis_json(content))


def build_image_chat_request(image_path, context, config):
    """构建多模态 chat/completions 请求。"""
    image_url = _image_to_data_url(image_path)
    return {
        "model": config.model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": build_image_analysis_prompt(context)},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            }
        ],
        "temperature": config.temperature,
        "top_p": config.top_p,
        "repetition_penalty": config.repetition_penalty,
        "chat_template_kwargs": {"enable_thinking": config.enable_thinking},
    }


def _image_to_data_url(image_path):
    mime_type = mimetypes.guess_type(image_path)[0] or "image/png"
    with open(image_path, "rb") as image_file:
        encoded = base64.b64encode(image_file.read()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _extract_message_content(payload):
    choices = payload.get("choices") or []
    if not choices:
        raise ImageLLMResponseError("图片模型响应缺少 choices")
    first = choices[0]
    if isinstance(first.get("message"), dict):
        content = first["message"].get("content")
        if isinstance(content, str):
            return content
    if isinstance(first.get("text"), str):
        return first["text"]
    raise ImageLLMResponseError("图片模型响应缺少 message.content")
