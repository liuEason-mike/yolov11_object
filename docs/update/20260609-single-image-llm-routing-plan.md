# 2026-06-09 单图经 LLM 判断后路由到 ComfyUI 的方案说明

## 1. 目标

本方案用于优化“单张图片 AI 生成”链路，避免把正文中的全部 `replacement` 映射直接传给 ComfyUI，导致多关键词替换时出现错乱、串位或误替换。

目标链路如下：

1. 用户点击某一张图片的 `AI 生成`。
2. 后端先把该单图提交给 LLM 做图像理解。
3. LLM 判断该图属于哪类目标，例如车牌图、身份证图、人像图、门头招牌图、票据图等。
4. LLM 识别图中可能存在的敏感文字或敏感目标。
5. 后端根据 LLM 输出结果，到正文 `replacement` 表中精确匹配当前图片真正命中的替换项。
6. 仅把当前图片命中的少量替换项传给 ComfyUI 生成。

本文件只描述推荐方案，不进入代码实现。

## 2. 方案结论

该方案可以落地，且比“把整案全部 `replacement` 一次性传给 ComfyUI”更合理。

但需要明确：

- LLM 适合做“单图内容理解”和“候选替换项筛选”。
- LLM 不适合直接自由决定最终替换结果。
- 最终是否采用某个替换项，仍应由后端按正文 `replacement` 表进行严格匹配。

也就是说，推荐职责拆分如下：

- LLM：看图、判断类型、输出候选敏感项。
- 后端规则：根据候选项匹配正文 `replacement` 表。
- ComfyUI：执行图片生成式替换。

## 3. 为什么要这样做

当前单图 `AI 生成` 如果直接带入整案的全部 `knownReplacements`，会出现以下问题：

- 一张图中只出现一个车牌，但 prompt 中同时带了姓名、地址、身份证号、店名等多种替换项。
- ComfyUI 接收到过多替换约束时，容易发生注意力冲突。
- 生成结果可能出现替换串位，例如把姓名替到招牌上、把地址写到证件号位置上。
- 多个短文本和长文本混合替换时，生成结果更容易失真。

因此需要在 ComfyUI 前面增加一层“单图筛选”。

## 4. 推荐处理链路

推荐链路如下：

1. 后端读取当前图片。
2. 后端把当前图片提交给 LLM。
3. LLM 返回当前图片的图像类型和候选敏感项。
4. 后端根据候选敏感项，到正文 `replacement` 表中精确匹配。
5. 匹配成功的少量结果写入 ComfyUI prompt。
6. 调用 ComfyUI 生成处理后图片。
7. 返回处理结果给前端预览。

推荐的数据流如下：

```text
单图 -> LLM 图像理解 -> 候选敏感项 -> replacement 精确匹配 -> ComfyUI prompt -> 生图结果
```


## 6. 建议 LLM 输出结构

建议要求 LLM 输出固定 JSON，而不是自由文本。

示例一：车牌图片

```json
{
  "imageType": "vehicle_plate",
  "candidates": [
    {
      "type": "plate",
      "text": "京A12345"
    }
  ],
  "suggestedAction": "replace"
}
```

示例二：身份证图片

```json
{
  "imageType": "id_card",
  "candidates": [
    {
      "type": "name",
      "text": "张三"
    },
    {
      "type": "id_number",
      "text": "110101199001011234"
    }
  ],
  "suggestedAction": "mixed"
}
```

示例三：人像图片

```json
{
  "imageType": "portrait",
  "candidates": [
    {
      "type": "face",
      "count": 1
    }
  ],
  "suggestedAction": "blur"
}
```

## 7. 如何从正文 replacement 表中拿到替换项

正文 `replacement` 表应继续作为唯一可信来源。

推荐匹配规则：

1. 按 `type` 精确匹配。
2. 按 `original` 完整值精确匹配。
3. 不建议只按模糊包含关系匹配。
4. 匹配成功后，才允许进入 ComfyUI prompt。

例如正文 `replacement` 表如下：

```json
[
  { "type": "plate", "original": "京A12345", "replacement": "京B54321" },
  { "type": "name", "original": "张三", "replacement": "李某" },
  { "type": "id_number", "original": "110101199001011234", "replacement": "110101199902023456" }
]
```

如果 LLM 对当前图片返回：

```json
{
  "imageType": "vehicle_plate",
  "candidates": [
    { "type": "plate", "text": "京A12345" }
  ]
}
```

则后端最终只应取出：

```json
[
  { "type": "plate", "original": "京A12345", "replacement": "京B54321" }
]
```

如果当前图片是身份证图，LLM 返回姓名和身份证号两个候选项，则后端只应取出这两项对应的 replacement，不再附带其它正文替换项。

## 8. 适合本方案的图片类型

以下图片较适合“LLM 判断 + replacement 匹配 + ComfyUI 替换”：

- 车牌图
- 身份证图
- 行驶证、工作证、证件照合成图
- 简短编号、工号、手机号较清晰的图片
- 字段较少的招牌图

以下图片不适合完全依赖该方案：

- 纯人像图
- 大段文本的票据图
- 聊天截图
- 复杂表格截图
- 低清、反光、倾斜严重的拍照图

这些图片更适合：

- 模糊
- 局部遮挡
- OCR 后再做规则化处理

## 9. 风险点

即使引入本方案，仍有以下风险：

- LLM 可能把文字识别错一位。
- LLM 可能把文本类型判断错，例如把地址片段当成姓名。
- 一张图中存在多个相似词时，可能误命中正文 replacement 表。
- 长文本场景下，ComfyUI 仍可能生成不稳定。

因此本方案仍需限制每张图实际传给 ComfyUI 的替换项数量。

## 10. 推荐约束

建议采用以下约束，降低错乱概率：

1. 单张图最多只传 `1` 到 `2` 个 replacement。
2. 优先传结构化字段，例如车牌、身份证号、姓名。
3. 长地址、大段文字、复杂招牌不建议直接走生成式替换。
4. 对纯人像图，不传 replacement，直接做人脸模糊。
5. 对匹配不明确的候选项，不进入 ComfyUI，改为模糊处理。

推荐优先级如下：

1. 车牌
2. 身份证号
3. 手机号
4. 姓名
5. 地址

## 11. 推荐后端输出结果

为了便于后续调试和审核，建议后端保留本次单图判断分析结果，例如：

```json
{
  "imageType": "vehicle_plate",
  "matchedReplacements": [
    {
      "type": "plate",
      "original": "京A12345",
      "replacement": "京B54321"
    }
  ],
  "unmatchedCandidates": [],
  "finalAction": "comfyui_edit"
}
```

这样便于后续排查：

- LLM 识别到了什么
- replacement 表匹配到了什么
- 最终为什么传给 ComfyUI

## 12. 推荐结论

本方案值得做，且适合作为单图 `AI 生成` 的下一步优化方向。

推荐最终原则如下：

- 单图先交给 LLM 做内容理解。
- LLM 只输出结构化候选项。
- 后端根据候选项去正文 `replacement` 表中精确匹配。
- 仅把当前图真正命中的少量替换项传给 ComfyUI。
- 命中不明确或文本过长时，降级为模糊。

该方案能显著降低“多关键词一起传给 ComfyUI 导致生图错乱”的概率，同时保持图片脱敏结果与正文替换结果一致。
