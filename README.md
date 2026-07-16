# AI 案例库项目交接说明

## 1. 项目介绍

本项目是公安案例库管理系统，提供案例上传、审核、入库、检索、正文脱敏、附件脱敏和图像脱敏预览等功能。

前端为静态页面，后端为 Flask 服务，数据使用 SQLite。后端通过 JWT 做登录鉴权，主要接口挂载在 `/api` 下。

当前部署信息：

```text
访问地址：http://192.168.1.10:7017/index.html
服务器代码路径：192.168.1.10:/data/code/jaq-ai-casebase
```

容器运行方式：

```bash
docker-compose up -d --build
```

`docker-compose.yml` 将宿主机目录挂载到容器内：

- `./backend -> /app/backend`
- `/data/attachment/upload -> /data/attachment/upload`
- `/data/ComfyUI/output -> /data/ComfyUI/output`

## 2. 主要目录

```text
backend/app.py                     Flask 应用入口
backend/cases.py                   案例、脱敏、附件和图片处理接口
backend/llm_desensitizer.py        正文敏感信息 LLM 识别
backend/image_llm_analyzer.py      图片敏感目标 LLM 识别
backend/attachment_desensitizer.py 附件脱敏编排
backend/comfyui_client.py          ComfyUI gRPC 客户端
script.js                          前端主要交互逻辑
docker-compose.yml                 容器编排
Dockerfile                         后端镜像构建
```

## 3. LLM 调用方式和模型

LLM 使用 OpenAI-compatible 的 `chat/completions` 接口，配置来自 `backend/.env`，示例见 `backend/.env.example`。

关键配置：

```text
LLM_SCHEME=http
LLM_HOST=192.168.1.11
LLM_PORT=8101
LLM_API_PATH=/v1/chat/completions
LLM_MODEL=qwen
LLM_TIMEOUT_SECONDS=30
LLM_TEMPERATURE=0.7
LLM_TOP_P=0.8
LLM_REPETITION_PENALTY=1.1
LLM_ENABLE_THINKING=true
```

后端实际拼接出的调用地址为：

```text
{LLM_SCHEME}://{LLM_HOST}:{LLM_PORT}{LLM_API_PATH}
```

按示例配置即：

```text
http://192.168.1.11:8101/v1/chat/completions
```

调用模型由 `LLM_MODEL` 指定，当前配置为：

```text
qwen
```

请求由 `urllib.request` 发送 `POST`，请求体包含：

- `model`
- `messages`
- `temperature`
- `top_p`
- `repetition_penalty`
- `chat_template_kwargs.enable_thinking`

如果配置了 `LLM_API_KEY`，后端会加：

```text
Authorization: Bearer <LLM_API_KEY>
```

## 4. 正文脱敏的 LLM 流程

入口接口：

```text
POST /api/cases/<case_id>/desensitize
```

调用链：

```text
cases.py
  -> build_case_payload()
  -> call_llm_entities()
  -> filter_entities()
  -> ReplacementContext 生成虚拟替换值
  -> 返回脱敏预览结果
```

LLM 只负责识别敏感原文，不负责生成替换值。后端要求 LLM 返回固定 JSON：

```json
{
  "entities": []
}
```

支持识别的类型：

- `name`
- `id_card`
- `phone`
- `address`
- `license_plate`

如果 LLM 返回内容不是合法 JSON，`llm_desensitizer.py` 会再发一次 JSON 修复提示词，尝试把模型输出修复为合法 JSON。

## 5. 图片 LLM 分析流程

图片分析代码在：

```text
backend/image_llm_analyzer.py
```

它同样使用上面的 LLM 地址和 `LLM_MODEL`，但请求内容是多模态格式：

- 一段文本提示词
- 一张通过 Base64 转成 `data:image/...;base64,...` 的图片

LLM 需要返回：

```json
{
  "image_type": "vehicle | id_card | portrait | document_image | other",
  "sensitive_targets": [
    {
      "type": "license_plate | id_card_number | name | address | face | other",
      "text": "识别出的敏感原文",
      "description": "目标描述",
      "action": "local_blur | comfyui_replace | comfyui_edit | review"
    }
  ],
  "requires_comfyui": true,
  "reason": "处理原因"
}
```

后端会对结果做规范化：

- `plate`、`car_plate` 会归一为 `license_plate`
- `person_face`、`portrait` 会归一为 `face`
- 非法 action 会降级为 `review`
- 只要 action 以 `comfyui` 开头，就认为需要 ComfyUI

## 6. 替换车牌如何调用 ComfyUI

车牌替换主要在附件图片脱敏流程中触发，代码在：

```text
backend/attachment_desensitizer.py
backend/comfyui_client.py
```

触发条件：

1. 附件是图片，或 Word 附件中的内嵌图片。
2. 图片 LLM 返回目标：

```json
{
  "type": "license_plate",
  "text": "原车牌",
  "action": "comfyui_replace"
}
```

3. 后端根据正文脱敏阶段已有的 replacement 表，为该原车牌生成或复用虚拟车牌。

处理链路：

```text
图片文件
  -> call_image_analysis() 识别图片敏感目标
  -> 命中 license_plate + comfyui_replace
  -> replacement_context.replacement_for("license_plate", 原车牌)
  -> build_plate_replace_prompt(原车牌, 虚拟车牌)
  -> run_edit_flow()
  -> ComfyUI gRPC monitor.MonitorService.RunEditFlow
  -> 返回生成后的图片路径和访问 URL
```

车牌替换 prompt 由 `build_plate_replace_prompt()` 生成，核心要求是：

- 将原车牌替换为虚拟车牌
- 保持车辆、背景、光照、透视和图片风格自然一致
- 如果还有其它车牌，只做模糊，不生成新的车牌文字

ComfyUI 配置来自环境变量：

```text
COMFYUI_GRPC_HOST=192.168.1.10
COMFYUI_GRPC_PORT=50051
COMFYUI_GRPC_TIMEOUT_SECONDS=120
COMFYUI_OUTPUT_PATH=/data/ComfyUI/output
COMFYUI_BASE_IMAGE_PREFIX=output_bind/attachment/upload
COMFYUI_SAVE_SUBDIR=attachment/upload
SHARED_UPLOAD_ROOT=/data/attachment/upload
```

`run_edit_flow()` 会构造 `GenerateMonitorPhotoRequest`，字段含义为：

- `prompts`：车牌替换提示词
- `base_image_path`：ComfyUI 容器可读取的原图相对路径
- `save_path`：ComfyUI 输出保存前缀

调用的 gRPC 服务：

```text
monitor.MonitorService/RunEditFlow
```

如果项目内没有生成好的 `monitor_pb2.py`，`comfyui_client.py` 会动态构建 protobuf message 后再调用。

ComfyUI 返回 `message` 文件名后，后端会转换成：

- `desensitizedPath`
- `desensitizedUrl`
- `desensitizedRelativePath`

前端用这些字段展示右侧“脱敏后图片”。

## 7. 附件和单图 AI 生成入口

正文脱敏入口：

```text
POST /api/cases/<case_id>/desensitize
```

独立附件脱敏入口：

```text
POST /api/cases/<case_id>/desensitize-attachments
```

单张图片 AI 生成入口：

```text
POST /api/cases/files/<file_id>/ai-generate
```

其中 `ai-generate` 会先调用图片 LLM 判断当前图像，再从正文脱敏产生的 `knownReplacements` 中匹配当前图片真正命中的替换项，最后调用 ComfyUI 生成结果。

## 8. 交接注意事项

- LLM 只识别敏感项，最终替换值由后端生成，保证正文、附件和图片尽量一致。
- 图片车牌替换不是直接所有图片都走 ComfyUI，只有 LLM 判断为 `license_plate + comfyui_replace` 时才调用。
- ComfyUI 调用失败时，附件脱敏流程会降级为本地模糊，避免整个附件处理失败。
- `SHARED_UPLOAD_ROOT`、`COMFYUI_BASE_IMAGE_PREFIX`、`COMFYUI_SAVE_SUBDIR` 三个路径配置必须和 ComfyUI 容器挂载保持一致。
