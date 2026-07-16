"""附件自动脱敏编排。

预览阶段只生成脱敏副本，不覆盖原始附件。外部能力（图片 LLM、ComfyUI、
本地模糊）均支持注入，便于单元测试和后续联调。
"""
import os
import shutil
from types import SimpleNamespace
from zipfile import ZipFile

from comfyui_client import (
    ComfyUIConfig,
    ComfyUIServiceError,
    build_plate_replace_prompt,
    resolve_base_image_path,
    run_edit_flow,
)
from image_llm_analyzer import call_image_analysis, normalize_image_analysis


IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "bmp", "gif", "tiff", "webp"}
DOCX_IMAGE_SAVE_FORMATS = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "bmp": "BMP",
    "gif": "GIF",
    "tiff": "TIFF",
    "webp": "WEBP",
}


def desensitize_case_attachments(
    case_id,
    case_files,
    replacement_context,
    upload_folder,
    image_analyzer=None,
    local_blur_func=None,
    comfyui_func=None,
    text_entity_provider=None,
):
    """处理案例附件，返回前端预览兼容的数据结构。"""
    result = {
        "attachmentResults": [],
        "imageResults": [],
        "errors": [],
    }
    output_dir = os.path.join(upload_folder, "_desensitized_images", str(case_id))
    attachment_output_dir = os.path.join(upload_folder, "_desensitized_attachments", str(case_id))
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(attachment_output_dir, exist_ok=True)

    for file_obj in case_files or []:
        ext = _file_ext(file_obj)
        if ext in IMAGE_EXTENSIONS:
            try:
                image_result = _process_image_file(
                    case_id,
                    file_obj,
                    output_dir,
                    image_analyzer=image_analyzer,
                    local_blur_func=local_blur_func,
                    comfyui_func=comfyui_func,
                    replacement_context=replacement_context,
                )
                if image_result:
                    result["imageResults"].append(image_result)
            except Exception:
                result["errors"].append(_file_error(file_obj, "图片附件脱敏失败"))
        elif ext == "docx":
            try:
                attachment_result = _process_docx_file(
                    case_id,
                    file_obj,
                    attachment_output_dir,
                    replacement_context,
                    text_entity_provider,
                    image_analyzer=image_analyzer,
                    local_blur_func=local_blur_func,
                    comfyui_func=comfyui_func,
                )
                if attachment_result:
                    result["attachmentResults"].append(attachment_result)
            except Exception:
                result["errors"].append(_file_error(file_obj, "Word 附件脱敏失败"))

    return result


def _process_docx_file(
    case_id,
    file_obj,
    output_dir,
    replacement_context,
    text_entity_provider,
    image_analyzer=None,
    local_blur_func=None,
    comfyui_func=None,
):
    from docx import Document

    doc = Document(file_obj.file_path)
    field = f"attachment:{file_obj.id}"
    text = "\n".join(p.text for p in doc.paragraphs if p.text)

    before_count = len(replacement_context.replacements)
    replacements = []
    if text_entity_provider is not None and text.strip():
        entities = text_entity_provider(file_obj, text, field) or []
        fields = {field: text}
        replaced_fields = replacement_context.apply_entities_to_fields(fields, entities)
        if replaced_fields[field] != text:
            replacements = [item for item in replacement_context.replacements[before_count:] if item.get("field") == field]
            for replacement in replacements:
                _replace_docx_text(doc, replacement["original"], replacement["replacement"])

    base_name = os.path.splitext(os.path.basename(file_obj.file_path))[0]
    output_path = os.path.join(output_dir, f"{base_name}_desensitized.docx")
    if replacements:
        doc.save(output_path)
    else:
        shutil.copy2(file_obj.file_path, output_path)

    embedded_images = _process_docx_embedded_images(
        case_id,
        file_obj,
        output_path,
        output_dir,
        replacement_context,
        image_analyzer=image_analyzer,
        local_blur_func=local_blur_func,
        comfyui_func=comfyui_func,
    )
    if not replacements and not embedded_images:
        if os.path.exists(output_path):
            os.remove(output_path)
        return None

    return {
        "fileId": _safe_file_id(file_obj.id),
        "fileName": file_obj.original_name,
        "fileType": "docx",
        "desensitizedPath": output_path,
        "desensitizedRelativePath": _relative_output_path(output_path, output_dir),
        "replaceCount": len(replacements),
        "processMethod": _docx_process_method(replacements, embedded_images),
        "sourceFileType": "docx",
        "embeddedImages": embedded_images,
    }


def _replace_docx_text(doc, original, replacement):
    for paragraph in doc.paragraphs:
        if original not in paragraph.text:
            continue
        for run in paragraph.runs:
            if original in run.text:
                run.text = run.text.replace(original, replacement)


def _process_docx_embedded_images(
    case_id,
    file_obj,
    output_path,
    output_dir,
    replacement_context,
    image_analyzer=None,
    local_blur_func=None,
    comfyui_func=None,
):
    media_updates = {}
    embedded_results = []
    base_name = os.path.splitext(os.path.basename(file_obj.file_path))[0]
    asset_root = os.path.join(output_dir, f"{base_name}_assets")
    original_dir = os.path.join(asset_root, "original")
    desensitized_dir = os.path.join(asset_root, "desensitized")
    os.makedirs(original_dir, exist_ok=True)
    os.makedirs(desensitized_dir, exist_ok=True)

    with ZipFile(file_obj.file_path) as archive:
        media_names = [
            name for name in archive.namelist()
            if name.lower().startswith("word/media/") and _zip_entry_ext(name) in IMAGE_EXTENSIONS
        ]
        for index, media_name in enumerate(media_names, start=1):
            image_name = os.path.basename(media_name)
            original_path = os.path.join(original_dir, image_name)
            with open(original_path, "wb") as handle:
                handle.write(archive.read(media_name))

            embedded_file = SimpleNamespace(
                id=f"{file_obj.id}:{index}",
                case_id=case_id,
                original_name=image_name,
                file_path=original_path,
                file_type=_zip_entry_ext(media_name),
            )
            try:
                image_result = _process_image_file(
                    case_id,
                    embedded_file,
                    desensitized_dir,
                    image_analyzer=image_analyzer,
                    local_blur_func=local_blur_func,
                    comfyui_func=comfyui_func,
                    replacement_context=replacement_context,
                    allow_noop_result=True,
                )
                image_result = _materialize_embedded_image_result(image_result, image_name, desensitized_dir)
            except Exception:
                embedded_results.append(_embedded_image_error_result(index, media_name, original_path, output_dir))
                continue

            embedded_result = _build_embedded_image_result(
                index,
                media_name,
                image_result,
                original_path,
                output_dir,
            )
            if embedded_result["status"] == "processed":
                media_updates[media_name] = _read_binary_file(embedded_result["desensitizedPath"])
            embedded_results.append(embedded_result)

    if media_updates:
        _rewrite_docx_media(output_path, media_updates)

    return embedded_results


def _process_image_file(
    case_id,
    file_obj,
    output_dir,
    image_analyzer,
    local_blur_func,
    comfyui_func,
    replacement_context,
    allow_noop_result=False,
):
    if image_analyzer is None:
        raw_analysis = call_image_analysis(
            file_obj.file_path,
            {
                "case_id": case_id,
                "file_id": getattr(file_obj, "id", ""),
                "file_name": getattr(file_obj, "original_name", ""),
                "known_replacements": replacement_context.replacements,
            },
        )
    else:
        raw_analysis = image_analyzer(file_obj)

    analysis = normalize_image_analysis(raw_analysis)
    targets = analysis.get("sensitive_targets") or []
    if not targets:
        if allow_noop_result:
            return _build_image_result(
                file_obj,
                {
                    "desensitized_path": file_obj.file_path,
                    "regions_count": 0,
                    "detected_regions": [],
                },
                process_method="no_sensitive_target",
                fallback_used=False,
                analysis=analysis,
            )
        return None

    comfyui_target = next((t for t in targets if t.get("action") == "comfyui_replace" and t.get("type") == "license_plate" and t.get("text")), None)
    if comfyui_target:
        original_plate = comfyui_target["text"]
        replacement_plate = replacement_context.replacement_for("license_plate", original_plate)
        _append_replacement_once(
            replacement_context,
            entity_type="license_plate",
            original=original_plate,
            replacement=replacement_plate,
            field=f"image:{file_obj.id}",
        )
        prompt = build_plate_replace_prompt(original_plate, replacement_plate)
        try:
            comfy_result = _run_comfyui_edit(file_obj, output_dir, prompt, comfyui_func)
            return _build_image_result(
                file_obj,
                {
                    "desensitized_path": comfy_result.get("outputPath") or comfy_result.get("filename") or "",
                    "desensitized_url": comfy_result.get("outputUrl") or "",
                    "output_relative_path": comfy_result.get("outputRelativePath") or "",
                    "regions_count": 1,
                    "detected_regions": [{"type": "plate", "action": "comfyui_replace"}],
                },
                process_method="comfyui_replace",
                fallback_used=False,
                analysis=analysis,
            )
        except (ComfyUIServiceError, RuntimeError):
            blur_result = _run_local_blur(file_obj.file_path, output_dir, local_blur_func)
            return _build_image_result(
                file_obj,
                blur_result,
                process_method="local_blur",
                fallback_used=True,
                analysis=analysis,
            )

    should_local_blur = any(t.get("action") == "local_blur" for t in targets)
    if not should_local_blur:
        if allow_noop_result:
            return _build_image_result(
                file_obj,
                {
                    "desensitized_path": file_obj.file_path,
                    "regions_count": 0,
                    "detected_regions": [],
                },
                process_method="no_sensitive_target",
                fallback_used=False,
                analysis=analysis,
            )
        return None

    blur_result = _run_local_blur(file_obj.file_path, output_dir, local_blur_func)
    return _build_image_result(
        file_obj,
        blur_result,
        process_method="local_blur",
        fallback_used=False,
        analysis=analysis,
    )


def _run_local_blur(image_path, output_dir, local_blur_func):
    if local_blur_func is not None:
        return local_blur_func(
            image_path,
            output_dir,
            {"detect_faces": True, "detect_plates": True, "detect_tables": True, "blur_strength": 30, "add_labels": True},
        )

    from image_desensitizer import desensitize_image

    return desensitize_image(
        image_path,
        output_dir,
        {"detect_faces": True, "detect_plates": True, "detect_tables": True, "blur_strength": 30, "add_labels": True},
    )


def _run_comfyui_edit(file_obj, output_dir, prompt, comfyui_func):
    config = ComfyUIConfig.from_env()
    base_name = os.path.splitext(os.path.basename(file_obj.file_path))[0]
    case_id = getattr(file_obj, "case_id", "") or os.path.basename(output_dir)
    save_path = "/".join(
        part.strip("/")
        for part in (config.save_subdir, str(case_id), f"{base_name}_comfy.png")
        if part
    )
    # ComfyUI 只接收容器可读相对路径，不能接收本项目后端的宿主机绝对路径。
    base_image_path = resolve_base_image_path(file_obj.file_path, config)
    if comfyui_func is not None:
        return comfyui_func(prompt, base_image_path, save_path)
    return run_edit_flow(prompt, base_image_path, save_path, config=config)


def _append_replacement_once(context, entity_type, original, replacement, field):
    output_type = context.output_type(entity_type) if hasattr(context, "output_type") else entity_type
    for item in context.replacements:
        if item.get("type") == output_type and item.get("original") == original and item.get("field") == field:
            return
    context.replacements.append({
        "type": output_type,
        "original": original,
        "replacement": replacement,
        "field": field,
        "count": 1,
    })


def _build_image_result(file_obj, blur_result, process_method, fallback_used, analysis):
    detected_regions = blur_result.get("detected_regions") or []
    return {
        "fileId": _safe_file_id(getattr(file_obj, "id", None)),
        "originalName": file_obj.original_name,
        "originalPath": file_obj.file_path,
        "desensitizedPath": blur_result.get("desensitized_path") or "",
        "desensitizedUrl": blur_result.get("desensitized_url") or blur_result.get("outputUrl") or "",
        "desensitizedRelativePath": blur_result.get("output_relative_path") or blur_result.get("outputRelativePath") or "",
        "regionsCount": int(blur_result.get("regions_count") or len(detected_regions)),
        "detectedRegions": _json_safe_value(detected_regions),
        "processMethod": process_method,
        "fallbackUsed": bool(fallback_used),
        "sourceFileType": _file_ext(file_obj),
        "analysis": _json_safe_value(analysis),
    }


def _file_ext(file_obj):
    file_type = (getattr(file_obj, "file_type", "") or "").lower().lstrip(".")
    if file_type:
        return file_type
    name = getattr(file_obj, "original_name", "") or getattr(file_obj, "file_path", "")
    return os.path.splitext(name)[1].lower().lstrip(".")


def _zip_entry_ext(path):
    return os.path.splitext(path)[1].lower().lstrip(".")


def _json_safe_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {key: _json_safe_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(item) for item in value]

    item_method = getattr(value, "item", None)
    if callable(item_method):
        try:
            return _json_safe_value(item_method())
        except Exception:
            pass

    tolist_method = getattr(value, "tolist", None)
    if callable(tolist_method):
        try:
            return _json_safe_value(tolist_method())
        except Exception:
            pass

    return str(value)


def _read_binary_file(path):
    with open(path, "rb") as handle:
        return handle.read()


def _materialize_embedded_image_result(image_result, image_name, desensitized_dir):
    if not image_result:
        return image_result

    result = dict(image_result)
    source_path = result.get("desensitizedPath") or ""
    process_method = result.get("processMethod") or ""
    if process_method in {"no_sensitive_target", "error"} or not source_path or not os.path.exists(source_path):
        return result

    target_path = os.path.join(desensitized_dir, image_name)
    _copy_image_for_docx_entry(source_path, target_path)
    result["desensitizedPath"] = target_path
    result["desensitizedRelativePath"] = ""
    result["desensitizedUrl"] = ""
    return result


def _copy_image_for_docx_entry(source_path, target_path):
    if os.path.abspath(source_path) == os.path.abspath(target_path):
        return target_path

    target_ext = _zip_entry_ext(target_path)
    source_ext = _zip_entry_ext(source_path)
    if source_ext == target_ext or target_ext not in DOCX_IMAGE_SAVE_FORMATS:
        shutil.copy2(source_path, target_path)
        return target_path

    from PIL import Image

    with Image.open(source_path) as image:
        if DOCX_IMAGE_SAVE_FORMATS[target_ext] == "JPEG" and image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        image.save(target_path, DOCX_IMAGE_SAVE_FORMATS[target_ext])
    return target_path


def _rewrite_docx_media(docx_path, media_updates):
    temp_path = f"{docx_path}.tmp"
    with ZipFile(docx_path, "r") as source, ZipFile(temp_path, "w") as target:
        for item in source.infolist():
            data = media_updates.get(item.filename)
            if data is None:
                data = source.read(item.filename)
            target.writestr(item, data)
    os.replace(temp_path, docx_path)


def _build_embedded_image_result(index, media_name, image_result, original_path, output_dir):
    process_method = image_result.get("processMethod") or "no_sensitive_target"
    desensitized_path = image_result.get("desensitizedPath") or original_path
    if process_method not in {"no_sensitive_target", "error"} and not os.path.exists(desensitized_path):
        process_method = "error"
        desensitized_path = ""
    status = "processed" if process_method not in {"no_sensitive_target", "error"} else process_method
    return {
        "fileId": image_result.get("fileId"),
        "displayName": f"图片{index}",
        "sourceEntry": media_name,
        "originalPath": original_path,
        "originalRelativePath": _relative_output_path(original_path, output_dir),
        "desensitizedPath": desensitized_path,
        "desensitizedRelativePath": _relative_output_path(desensitized_path, output_dir),
        "desensitizedUrl": image_result.get("desensitizedUrl") or "",
        "regionsCount": image_result.get("regionsCount") or 0,
        "detectedRegions": image_result.get("detectedRegions") or [],
        "processMethod": process_method,
        "fallbackUsed": bool(image_result.get("fallbackUsed")),
        "sourceFileType": _zip_entry_ext(media_name),
        "status": status,
    }


def _embedded_image_error_result(index, media_name, original_path, output_dir):
    return {
        "fileId": None,
        "displayName": f"图片{index}",
        "sourceEntry": media_name,
        "originalPath": original_path,
        "originalRelativePath": _relative_output_path(original_path, output_dir),
        "desensitizedPath": "",
        "desensitizedRelativePath": "",
        "desensitizedUrl": "",
        "regionsCount": 0,
        "detectedRegions": [],
        "processMethod": "error",
        "fallbackUsed": False,
        "sourceFileType": _zip_entry_ext(media_name),
        "status": "error",
    }


def _docx_process_method(text_replacements, embedded_images):
    if text_replacements and embedded_images:
        return "docx_text_and_embedded_images"
    if embedded_images:
        return "docx_embedded_images"
    return "docx_text_rewrite"


def _safe_file_id(file_id):
    if file_id is None or file_id == "":
        return None
    if isinstance(file_id, int):
        return file_id
    text = str(file_id)
    return int(text) if text.isdigit() else text


def _relative_output_path(path, root_dir):
    if not path:
        return ""
    return os.path.relpath(path, root_dir).replace(os.sep, "/")


def _file_error(file_obj, message):
    return {
        "fileId": _safe_file_id(getattr(file_obj, "id", 0) or 0),
        "fileName": getattr(file_obj, "original_name", ""),
        "message": message,
    }
