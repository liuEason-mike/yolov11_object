# 2026-06-09 图像预览单图 AI 生成按钮说明

## 1. 本轮范围

本文件用于确认入库审核页“图像脱敏预览”里的单图交互：不再增加或保留 `AI全部脱敏` 按钮。每张图片仍通过原图放大弹窗中的 `AI 生成` 按钮触发处理。

管理员点击某一张图片的 `AI 生成` 后，只处理当前图片，不重新触发整案文本脱敏，也不覆盖原始附件。处理结果只作为预览结果进入右侧“处理后图”，确认入库后才保存。

本轮先写需求和接口说明，不进入代码实现，不执行任何 git 操作。

## 2. 现状

- `index.html` 已有“图像脱敏预览”面板，图片卡片由 `script.js` 动态渲染。
- `script.js` 中 `buildPreviewImageResults()` 会把未处理图片标记为 `processMethod: "preview_only"`，页面显示为“待处理”。
- 现有 `/api/cases/files/<file_id>/desensitize` 只做本地图片模糊。
- 弹窗工具栏已有 `AI 生成` 按钮，本轮将它从演示模式改为真实调用 ComfyUI。

## 3. 目标交互

1. “图像脱敏预览”标题旁只显示图片数量，不显示 `AI全部脱敏`。
2. 管理员点击某张原图打开脱敏弹窗。
3. 弹窗工具栏中保留 `AI 生成` 按钮。
4. 点击 `AI 生成` 后，前端调用单图 ComfyUI 接口。
5. 成功后刷新该图片右侧“处理后图”，并标记为确认入库时需要保存。
6. 失败时只提示当前图片处理失败，不影响正文、附件文字或其它图片。

## 4. 推荐后端接口

推荐新增单图 AI 生成接口，保留原有本地模糊接口不变：

```text
POST /api/cases/files/<file_id>/ai-generate
```

请求体建议：

```json
{
  "knownReplacements": []
}
```

`knownReplacements` 来自上文自动脱敏后的 `state.desensitizedData.replacements`。后端把这些映射写进 ComfyUI prompt，保证图片里出现的车牌、姓名、地址等内容尽量替换成和正文一致的虚拟值。

响应结构建议复用现有 `imageResults` 单项字段：

```json
{
  "ok": true,
  "result": {
    "fileId": 12,
    "originalName": "car.jpg",
    "desensitizedPath": "/data/attachment/upload/CASE-1/car_ai.png",
    "desensitizedUrl": "/api/cases/comfy-images/CASE-1/car_ai.png",
    "regionsCount": 1,
    "detectedRegions": [
      { "type": "ai_generated", "action": "comfyui_edit" }
    ],
    "processMethod": "comfyui_edit",
    "fallbackUsed": false,
    "analysis": {}
  },
  "msg": "AI 生成完成"
}
```

## 5. 处理策略

单图 `AI 生成` 的处理链路：

1. 后端读取 `CaseFile`，确认文件存在且是图片。
2. 后端读取前端传入的 `knownReplacements`。
3. 后端把替换映射写入 ComfyUI prompt。
4. 后端调用 ComfyUI gRPC `RunEditFlow`。
5. 后端返回 ComfyUI 输出图路径和前端可访问 URL。
6. 该接口不重新调用整案文本脱敏，不覆盖原附件。

## 6. 前端合并规则

前端点击单张图片的 `AI 生成` 成功后，需要做三件事：

1. 用后端返回的 `desensitizedUrl` 或 `desensitizedPath` 更新当前图片右侧“处理后图”。
2. 更新当前图片状态文案：`ComfyUI编辑`。
3. 将当前图片标记为 `data-include-on-approve="true"`，并把结果按 `fileId` 合并到 `state.desensitizedData.imageResults`。

如果此前还没有 `state.desensitizedData`，前端应创建一个最小结构，并用当前案例原值填充正文类字段，避免只做图片 AI 生成后“确认入库”时丢失图片结果或把正文覆盖为空：

```json
{
  "content": "当前案例原正文",
  "description": "当前案例原摘要",
  "title": "当前案例原标题",
  "location": "当前案例原地点",
  "replacements": [],
  "attachmentResults": [],
  "imageResults": []
}
```

## 7. 验收标准

1. 前端不再出现 `AI全部脱敏` 按钮。
2. 每张图片原图弹窗中保留 `AI 生成`。
3. 点击 `AI 生成` 后调用 `/api/cases/files/<file_id>/ai-generate`。
4. 请求体携带上文自动脱敏后的 `knownReplacements`。
5. 后端调用 ComfyUI 生成单张处理后图。
6. ComfyUI prompt 中包含上文替换映射，保持图片和正文脱敏一致。
7. 成功处理后的图片在“确认入库”时能随当前案例一起保存。
8. 预览阶段不覆盖原始附件，不直接修改数据库入库状态。

## 8. 待实现时注意

- `knownReplacements` 只用于保持图片内容和正文脱敏结果一致，不应信任前端提交的敏感原文作为最终安全来源。
- 后端日志不得输出完整身份证号、手机号、车牌号、图片 Base64 或 ComfyUI 内部敏感路径。
- 新接口只处理当前图片，不批量处理其它图片。
