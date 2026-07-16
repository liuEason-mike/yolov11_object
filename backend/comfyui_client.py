"""ComfyUI gRPC 客户端封装。

ComfyUI 侧已有 monitor.MonitorService.RunEditFlow 服务。本模块让 Flask 后端
作为客户端调用该服务；单元测试通过注入 stub 避免依赖真实 gRPC 服务。
"""
import os
import posixpath
from dataclasses import dataclass


class ComfyUIConfigError(RuntimeError):
    """ComfyUI 配置缺失或格式错误。"""


class ComfyUIServiceError(RuntimeError):
    """ComfyUI gRPC 调用失败。"""


@dataclass
class ComfyUIConfig:
    host: str = "127.0.0.1"
    port: int = 50051
    timeout_seconds: int = 120
    output_path: str = ""
    save_subdir: str = "attachment/upload"
    base_image_prefix: str = "output_bind/attachment/upload"
    shared_upload_root: str = ""

    @property
    def target(self):
        return f"{self.host}:{self.port}"

    @classmethod
    def from_env(cls):
        try:
            port = int(os.environ.get("COMFYUI_GRPC_PORT", "50051"))
            timeout = int(os.environ.get("COMFYUI_GRPC_TIMEOUT_SECONDS", "120"))
        except ValueError as exc:
            raise ComfyUIConfigError("COMFYUI_GRPC_PORT 和 COMFYUI_GRPC_TIMEOUT_SECONDS 必须是整数") from exc

        return cls(
            host=(os.environ.get("COMFYUI_GRPC_HOST") or "127.0.0.1").strip(),
            port=port,
            timeout_seconds=timeout,
            output_path=(os.environ.get("COMFYUI_OUTPUT_PATH") or "").strip(),
            save_subdir=(os.environ.get("COMFYUI_SAVE_SUBDIR") or "attachment/upload").strip(),
            base_image_prefix=(os.environ.get("COMFYUI_BASE_IMAGE_PREFIX") or "output_bind/attachment/upload").strip(),
            shared_upload_root=(os.environ.get("SHARED_UPLOAD_ROOT") or "").strip(),
        )


@dataclass
class GenerateMonitorPhotoRequest:
    prompts: str
    save_path: str
    base_image_path: str = ""


def build_plate_replace_prompt(original_plate, replacement_plate):
    """构建车牌生成式替换提示词。"""
    return (
        "请对输入图片进行证据脱敏编辑："
        f"识别并替换图片中最清晰或最大的一个车牌，将原车牌“{original_plate}”"
        f"替换为虚拟车牌“{replacement_plate}”。"
        "保持车辆、背景、光照、透视和图片风格自然一致。"
        "如果图片中还有其它车牌，请仅做模糊处理，不要生成新的车牌文字。"
    )


def run_edit_flow(prompts, base_image_path, save_path, config=None, stub=None):
    """调用 ComfyUI RunEditFlow，返回前端友好的结果字典。"""
    config = config or ComfyUIConfig.from_env()

    request = _build_request(prompts, save_path, resolve_base_image_path(base_image_path, config), stub is None)
    client = stub or _build_grpc_stub(config)

    try:
        response = client.RunEditFlow(request, timeout=config.timeout_seconds)
    except Exception as exc:
        raise ComfyUIServiceError("ComfyUI 图片编辑服务调用失败") from exc

    filename = getattr(response, "message", "") or ""
    output_result = resolve_output_result(filename, save_path, config)
    return {
        "taskId": int(getattr(response, "task_id", 0) or 0),
        "filename": filename,
        **output_result,
    }


def resolve_base_image_path(base_image_path, config=None):
    """把基础图路径解析为 ComfyUI 容器可读的相对路径。"""
    if not base_image_path:
        return base_image_path

    raw_path = str(base_image_path).strip()
    prefix = _normalize_relative_path(_configured_base_image_prefix(config))
    shared_root = _configured_shared_upload_root(config)

    if not os.path.isabs(raw_path):
        relative_path = _normalize_relative_path(raw_path)
        if not prefix:
            return relative_path
        if _has_relative_prefix(relative_path, prefix) or relative_path.startswith("output_bind/"):
            return relative_path
        upload_subdir = _shared_upload_relative_prefix(config)
        if upload_subdir and _has_relative_prefix(relative_path, upload_subdir):
            suffix = relative_path[len(upload_subdir):].lstrip("/")
            return _join_relative(prefix, suffix)
        return _join_relative(prefix, relative_path)

    absolute_path = os.path.abspath(raw_path)
    if shared_root:
        upload_root = os.path.abspath(shared_root)
        if _is_under_path(absolute_path, upload_root):
            relative_path = os.path.relpath(absolute_path, upload_root).replace(os.sep, "/")
            return _join_relative(prefix, relative_path) if prefix else relative_path

    base_name = os.path.basename(raw_path)
    if base_name and prefix:
        return _join_relative(prefix, base_name)

    return raw_path


def resolve_output_result(filename, save_path, config=None):
    """把 ComfyUI 响应文件名映射为后端可读路径和前端 URL。"""
    config = config or ComfyUIConfig.from_env()
    filename = (filename or "").strip()
    if not filename:
        return {"outputPath": "", "outputRelativePath": "", "outputUrl": ""}

    output_relative_path = _resolve_output_relative_path(filename, save_path)
    output_path = _resolve_host_output_path(output_relative_path, config)
    output_url = _resolve_output_url(output_relative_path)

    return {
        "outputPath": output_path,
        "outputRelativePath": output_relative_path,
        "outputUrl": output_url,
    }


def _configured_base_image_prefix(config):
    if config is not None:
        return (config.base_image_prefix or "").strip()
    return (os.environ.get("COMFYUI_BASE_IMAGE_PREFIX") or "output_bind/attachment/upload").strip()


def _configured_shared_upload_root(config):
    if config is not None:
        return (config.shared_upload_root or "").strip()
    return (os.environ.get("SHARED_UPLOAD_ROOT") or "").strip()


def _is_under_path(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def _normalize_relative_path(path):
    path = (path or "").strip().replace("\\", "/")
    path = path.lstrip("/")
    normalized = posixpath.normpath(path) if path else ""
    return "" if normalized == "." else normalized


def _join_relative(*parts):
    return _normalize_relative_path(posixpath.join(*[str(p) for p in parts if str(p)]))


def _has_relative_prefix(path, prefix):
    return path == prefix or path.startswith(prefix + "/")


def _shared_upload_relative_prefix(config):
    save_subdir = _normalize_relative_path((config.save_subdir if config else os.environ.get("COMFYUI_SAVE_SUBDIR")) or "")
    if _has_relative_prefix(save_subdir, "attachment/upload"):
        return "attachment/upload"
    return "attachment/upload"


def _resolve_output_relative_path(filename, save_path):
    if os.path.isabs(filename):
        return _normalize_relative_path(filename)

    relative_filename = _normalize_relative_path(filename)
    if "/" in relative_filename:
        return relative_filename

    save_dir = posixpath.dirname(_normalize_relative_path(save_path))
    return _join_relative(save_dir, relative_filename)


def _resolve_host_output_path(output_relative_path, config):
    shared_root = _configured_shared_upload_root(config)
    upload_prefix = "attachment/upload"
    host_relative_path = output_relative_path
    if _has_relative_prefix(output_relative_path, upload_prefix):
        host_relative_path = output_relative_path[len(upload_prefix):].lstrip("/")

    if shared_root:
        return os.path.join(shared_root, *host_relative_path.split("/")) if host_relative_path else shared_root

    output_path = (config.output_path or "").strip() if config else (os.environ.get("COMFYUI_OUTPUT_PATH") or "").strip()
    if output_path:
        return os.path.join(output_path, *output_relative_path.split("/"))
    return output_relative_path


def _resolve_output_url(output_relative_path):
    upload_prefix = "attachment/upload"
    url_relative_path = output_relative_path
    if _has_relative_prefix(output_relative_path, upload_prefix):
        url_relative_path = output_relative_path[len(upload_prefix):].lstrip("/")
    return "/api/cases/comfy-images/" + "/".join(part for part in url_relative_path.split("/") if part)


def grpc_channel_options():
    """ComfyUI 是内网 gRPC 服务，禁用 HTTP proxy 避免被系统代理劫持到本地代理端口。"""
    return (("grpc.enable_http_proxy", 0),)


def _build_request(prompts, save_path, base_image_path, use_real_proto):
    if not use_real_proto:
        return GenerateMonitorPhotoRequest(
            prompts=prompts,
            save_path=save_path,
            base_image_path=base_image_path,
        )

    try:
        import monitor_pb2
    except ImportError:
        request_cls, _ = _dynamic_monitor_messages()
        return request_cls(
            prompts=prompts,
            save_path=save_path,
            base_image_path=base_image_path,
        )

    return monitor_pb2.GenerateMonitorPhotoRequest(
        prompts=prompts,
        save_path=save_path,
        base_image_path=base_image_path,
    )


def _build_grpc_stub(config):
    try:
        import grpc
    except ImportError as exc:
        raise ComfyUIServiceError("缺少 grpcio，无法调用 ComfyUI gRPC 服务") from exc

    try:
        import monitor_pb2_grpc
    except ImportError:
        _, response_cls = _dynamic_monitor_messages()
        channel = grpc.insecure_channel(config.target, options=grpc_channel_options())
        return _DynamicMonitorServiceStub(channel, response_cls)

    channel = grpc.insecure_channel(config.target, options=grpc_channel_options())
    return monitor_pb2_grpc.MonitorServiceStub(channel)


class _DynamicMonitorServiceStub:
    """在未生成 monitor_pb2.py 时使用动态 protobuf 调用 ComfyUI。"""

    def __init__(self, channel, response_cls):
        self.RunEditFlow = channel.unary_unary(
            "/monitor.MonitorService/RunEditFlow",
            request_serializer=lambda request: request.SerializeToString(),
            response_deserializer=response_cls.FromString,
        )


def _dynamic_monitor_messages():
    try:
        from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    except ImportError as exc:
        raise ComfyUIServiceError("缺少 protobuf，无法动态构建 ComfyUI gRPC 消息") from exc

    file_descriptor = descriptor_pb2.FileDescriptorProto()
    file_descriptor.name = "monitor.proto"
    file_descriptor.package = "monitor"
    file_descriptor.syntax = "proto3"

    request_message = file_descriptor.message_type.add()
    request_message.name = "GenerateMonitorPhotoRequest"
    _add_string_field(request_message, "prompts", 1)
    _add_string_field(request_message, "save_path", 2)
    _add_string_field(request_message, "base_image_path", 3)

    response_message = file_descriptor.message_type.add()
    response_message.name = "GenerateMonitorPhotoResponse"
    task_id_field = response_message.field.add()
    task_id_field.name = "task_id"
    task_id_field.number = 1
    task_id_field.label = descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL
    task_id_field.type = descriptor_pb2.FieldDescriptorProto.TYPE_INT32
    _add_string_field(response_message, "message", 2)

    service = file_descriptor.service.add()
    service.name = "MonitorService"
    method = service.method.add()
    method.name = "RunEditFlow"
    method.input_type = ".monitor.GenerateMonitorPhotoRequest"
    method.output_type = ".monitor.GenerateMonitorPhotoResponse"

    pool = descriptor_pool.DescriptorPool()
    try:
        pool.Add(file_descriptor)
    except Exception as exc:
        raise ComfyUIServiceError("动态构建 ComfyUI gRPC 描述失败") from exc

    request_descriptor = pool.FindMessageTypeByName("monitor.GenerateMonitorPhotoRequest")
    response_descriptor = pool.FindMessageTypeByName("monitor.GenerateMonitorPhotoResponse")
    if hasattr(message_factory, "GetMessageClass"):
        return (
            message_factory.GetMessageClass(request_descriptor),
            message_factory.GetMessageClass(response_descriptor),
        )

    factory = message_factory.MessageFactory(pool)
    return (
        factory.GetPrototype(request_descriptor),
        factory.GetPrototype(response_descriptor),
    )


def _add_string_field(message, name, number):
    field = message.field.add()
    field.name = name
    field.number = number
    field.label = 1
    field.type = 9
