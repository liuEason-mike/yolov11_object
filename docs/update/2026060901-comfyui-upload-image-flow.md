# 2026-06-09 直接上传图片与 ComfyUI 互通方案

## 1. 目标

本方案只处理“用户直接上传的图片”，暂不处理 Word、PDF 或其它附件中的内嵌图片。

当前目标：

1. 前端点击入库审核页“自动脱敏”。
2. 如果案例存在直接上传图片，后端先调用图片 LLM 判断敏感目标和处理动作；只有 LLM 返回需要 `comfyui_replace` 的车牌目标时，才调用 ComfyUI gRPC 服务处理该图片。
3. 后端获取 ComfyUI 生成后的图片结果。
4. 前端在自动脱敏预览中展示原图和 ComfyUI 处理图。

## 2. 关键原则

后端调用 ComfyUI 时，`base_image_path` 只传 ComfyUI 容器可读的相对路径。

禁止传本项目机器上的本地绝对路径，例如：

```text
/home/eason/workspace/ai-casebase 2/ai-casebase/backend/uploads/CASE-2026-001/xxx.jpg
```

必须统一转换成 ComfyUI 容器可读的相对路径，例如：

```text
output_bind/attachment/upload/CASE-2026-001/xxx.jpg
```

这个相对路径由 ComfyUI gRPC 服务端按自身容器目录解析。

## 3. ComfyUI 挂载关系

根据 `backend/test_comfyui_compose.md`，ComfyUI 容器关键挂载如下：

```yaml
volumes:
  - /data/attachment/upload/:/app/ComfyUI/output/attachment/upload
  - /data/attachment/upload/:/app/ComfyUI/input/output_bind/attachment/upload
```

因此同一张宿主机图片：

```text
/data/attachment/upload/CASE-2026-001/car.jpg
```

在 ComfyUI 容器内同时可见为：

```text
/app/ComfyUI/output/attachment/upload/CASE-2026-001/car.jpg
/app/ComfyUI/input/output_bind/attachment/upload/CASE-2026-001/car.jpg
```

gRPC 的 `base_image_path` 应使用第二条 input 侧路径的相对写法：

```text
output_bind/attachment/upload/CASE-2026-001/car.jpg
```

## 4. 图片保存策略

### 4.0 前端上传落点

前端上传图片时，浏览器不是直接上传到 ComfyUI 容器，而是上传到 `ai-casebase` 后端。

`ai-casebase` 后端收到图片后，必须直接落盘到宿主机挂载目录：

```text
/data/attachment/upload/<case_id>/<saved_name>
```

这个目录就是 `backend/test_comfyui_compose.md` 中挂载给 ComfyUI 的宿主机目录：

```yaml
- /data/attachment/upload/:/app/ComfyUI/output/attachment/upload
- /data/attachment/upload/:/app/ComfyUI/input/output_bind/attachment/upload
```

因此前端上传后的图片，在宿主机上保存一次后，ComfyUI 容器就能通过相对路径读取到同一张图片：

```text
output_bind/attachment/upload/<case_id>/<saved_name>
```

这里的关键点是：本项目后端保存图片的目标目录就是 ComfyUI 挂载目录 `/data/attachment/upload/`，不要先保存到普通本地目录后再把普通本地路径传给 ComfyUI。

### 4.1 后端上传落盘

直接上传图片应保存到宿主机共享目录：

```text
/data/attachment/upload/<case_id>/<saved_name>
```

例如：

```text
/data/attachment/upload/CASE-2026-001/car_test.jpg
```

如果当前业务仍需要保留原有 `backend/uploads` 目录，可以采用双写或复制：

1. 原有路径继续保存一份，兼容现有下载和预览逻辑。
2. 共享目录保存一份，供 ComfyUI gRPC 读取。
3. 数据库记录原图访问路径和 ComfyUI 共享路径之间的映射。

第一版建议优先让直接上传图片落到共享目录，再由本项目通过安全下载接口读取和展示，避免双写一致性问题。

### 4.2 ComfyUI 输入路径转换

后端不要把宿主机路径直接发送给 ComfyUI。

转换规则：

```text
宿主机路径：
/data/attachment/upload/<case_id>/<saved_name>

ComfyUI base_image_path：
output_bind/attachment/upload/<case_id>/<saved_name>
```

示例：

```text
/data/attachment/upload/test/car_test.jpg
```

转换为：

```text
output_bind/attachment/upload/test/car_test.jpg
```

该规则已通过真实 gRPC 调用验证：`output_bind/attachment/upload/test/car_test.jpg` 可被 ComfyUI 服务端正确解析。

## 5. ComfyUI 输出策略

后端调用 gRPC 时传入 `save_path`，建议放在同一业务目录下：

```text
attachment/upload/<case_id>/<base_name>_comfy.png
```

例如：

```text
attachment/upload/test/car_test_comfy.png
```

ComfyUI 服务端会基于 `OUTPUT_PATH=/app/ComfyUI/output` 写出结果。

容器内输出路径：

```text
/app/ComfyUI/output/attachment/upload/test/car_test_comfy.png
```

宿主机对应路径：

```text
/data/attachment/upload/test/car_test_comfy.png
```

如果 ComfyUI 返回的 `message` 带有服务端生成的实际文件名，后端应以返回值为准。

本项目拿到 ComfyUI 输出图的规则：

1. ComfyUI 返回的 `message` 作为实际输出文件名。
2. 如果 `message` 是文件名，后端必须将它拼到本次 `save_path` 所在目录下，不能直接拼到输出根目录。
3. 后端再把这个 ComfyUI 输出相对路径映射到宿主机共享目录 `/data/attachment/upload/` 下的真实文件。
4. 后端生成一个前端可访问的图片 URL，前端只使用 URL 展示图片，不直接访问宿主机路径。

路径公式：

```text
save_dir = dirname(save_path)
output_relative_path = save_dir + "/" + message
host_output_path = SHARED_UPLOAD_ROOT + "/" + output_relative_path 去掉开头的 "attachment/upload/"
```

示例：

```text
save_path:
attachment/upload/test/car_test_comfy.png

dirname(save_path):
attachment/upload/test

message:
car_test_comfy.png_20260609_160925_00001_.jpeg

output_relative_path:
attachment/upload/test/car_test_comfy.png_20260609_160925_00001_.jpeg

host_output_path:
/data/attachment/upload/test/car_test_comfy.png_20260609_160925_00001_.jpeg

desensitizedUrl:
/api/cases/comfy-images/test/car_test_comfy.png_20260609_160925_00001_.jpeg
```

返回给前端的 `imageResults` 应同时包含内部路径和展示 URL：

```json
{
  "desensitizedPath": "/data/attachment/upload/test/car_test_comfy.png_20260609_160925_00001_.jpeg",
  "desensitizedUrl": "/api/cases/comfy-images/test/car_test_comfy.png_20260609_160925_00001_.jpeg",
  "processMethod": "comfyui_replace"
}
```

关键点：

- `desensitizedPath` 只给后端保存、确认入库或文件操作使用。
- `desensitizedUrl` 给前端 `<img>` 展示使用。
- 前端不要直接拼 `/data/attachment/upload/...`。
- 后端图片访问接口需要保持鉴权或 token 机制，与现有案例图片访问方式一致。

## 6. 自动脱敏触发流程

### 6.1 前端触发

前端点击“自动脱敏”按钮时，继续调用主接口：

```http
POST /api/cases/<case_id>/desensitize
```

请求体继续携带附件脱敏开关：

```json
{
  "maskAttachment": true
}
```

第一版触发 ComfyUI 的条件：

1. 当前案例存在直接上传图片。
2. `maskAttachment` 为 `true`，因此后端会处理附件图片。
3. 图片 LLM 返回 `sensitive_targets`，其中存在 `type=license_plate`、`action=comfyui_replace` 且带有原车牌 `text` 的目标。

### 6.2 后端处理

后端收到请求后：

1. 查询案例直接上传图片。
2. 将图片宿主机路径转换为 ComfyUI 容器可读的相对 `base_image_path`。
3. 根据车牌替换目标构建 prompt。
4. 调用 ComfyUI gRPC `RunEditFlow`。
5. 读取 ComfyUI 返回的 `message`，生成前端可访问的图片 URL。
6. 将结果写入 `imageResults`，返回给前端预览。

返回结构建议：

```json
{
  "imageResults": [
    {
      "fileId": 1,
      "originalName": "car_test.jpg",
      "originalUrl": "/api/cases/files/1",
      "desensitizedPath": "/data/attachment/upload/test/car_test_comfy.png",
      "desensitizedUrl": "/api/cases/comfy-images/test/car_test_comfy.png",
      "processMethod": "comfyui_replace",
      "fallbackUsed": false,
      "detectedRegions": [
        {"type": "plate", "action": "comfyui_replace"}
      ]
    }
  ]
}
```

## 7. 前端展示

前端收到 `imageResults` 后，在自动脱敏预览区展示：

1. 左侧：原图。
2. 右侧：ComfyUI 输出图。
3. 状态标签：`ComfyUI替换`。
4. 如果 `fallbackUsed=true`，显示 `已降级模糊`。

前端不应再额外调用本地图片脱敏接口覆盖 ComfyUI 结果。

## 8. 失败处理

ComfyUI 调用失败时：

1. 后端记录失败原因，但不要把内部路径、堆栈或敏感原文返回给前端。
2. 自动降级为本地图片模糊。
3. `imageResults` 中标记：

```json
{
  "processMethod": "local_blur",
  "fallbackUsed": true
}
```

如果共享目录中找不到原图，错误应明确指向“共享路径未准备好”或“ComfyUI 容器不可见”，不要误判为前端上传失败。

## 9. 配置建议

建议新增或明确以下环境变量：

```env
COMFYUI_GRPC_HOST=192.168.1.10
COMFYUI_GRPC_PORT=50051
COMFYUI_GRPC_TIMEOUT_SECONDS=120
COMFYUI_BASE_IMAGE_PREFIX=output_bind/attachment/upload
COMFYUI_SAVE_SUBDIR=attachment/upload
SHARED_UPLOAD_ROOT=/data/attachment/upload
```

含义：

| 变量 | 说明 |
| --- | --- |
| `COMFYUI_BASE_IMAGE_PREFIX` | 发送给 ComfyUI 的输入相对路径前缀 |
| `COMFYUI_SAVE_SUBDIR` | ComfyUI 输出相对目录 |
| `SHARED_UPLOAD_ROOT` | 本项目与 ComfyUI 服务端共享的宿主机上传目录 |

## 10. 验收标准

1. 上传一张直接图片后，宿主机存在 `/data/attachment/upload/<case_id>/<saved_name>`。
2. 后端调用 ComfyUI 时，`base_image_path` 只传 `output_bind/attachment/upload/<case_id>/<saved_name>`。
3. 后端不向 ComfyUI 传 `/home/eason/...`、`backend/uploads/...` 等本地绝对路径。
4. ComfyUI 返回成功后，前端展示 ComfyUI 输出图。
5. ComfyUI 失败时，前端展示本地模糊降级图，并标记 `已降级模糊`。
6. 本阶段不处理 Word、PDF 或其它附件内嵌图片。
