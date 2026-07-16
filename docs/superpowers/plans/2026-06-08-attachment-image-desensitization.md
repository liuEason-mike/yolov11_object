# 附件图片与文档自动脱敏实现计划

> **执行说明：** 本计划用于后续编码实施。用户已明确要求不执行任何 git 操作，因此本计划不包含 `git add`、`git commit`、`git status`、`git push` 等步骤。每个任务完成后只记录修改范围和验证结果。

**目标：** 在现有“自动脱敏”流程中补齐附件文字、附件图片、多模态 LLM 判断、ComfyUI gRPC 调用和预览结果返回能力。

**总体方案：** 先把共享替换映射、图片 LLM 识别、ComfyUI 调用、附件脱敏编排拆成独立后端模块，并用单元测试覆盖；最后再把这些模块接入 `POST /api/cases/<case_id>/desensitize`。前端先复用现有预览结构，只补充后端新增字段的展示兼容，不大改页面。

**技术栈：** Flask、SQLAlchemy、`unittest`、Pillow/OpenCV、`python-docx`、PyMuPDF、可选 `grpcio`。

---

## 1. 文件规划

### 1.1 新增后端模块

- `backend/desensitization_replacements.py`
  - 负责统一替换映射。
  - 保证正文、附件文字、附件图片中的同一原文替换成同一个虚拟值。
  - 输出和现有前端兼容的 `replacements` 列表。

- `backend/image_llm_analyzer.py`
  - 负责多模态 LLM 图片判断。
  - 构建图片分析提示词。
  - 解析并校验 LLM 返回的结构化 JSON。

- `backend/comfyui_client.py`
  - 负责读取 ComfyUI gRPC 配置。
  - 封装 `monitor.MonitorService.RunEditFlow` 调用。
  - 构建车牌替换 prompt。
  - 支持测试中注入假 stub，避免单元测试依赖真实 gRPC 服务。

- `backend/attachment_desensitizer.py`
  - 负责附件脱敏编排。
  - 处理直接上传图片。
  - 处理 Word 附件文字和内嵌图片的基础回写。
  - PDF 先建立可测试的处理入口和错误返回，不伪装复杂版式完整支持。

### 1.2 修改既有文件

- `backend/cases.py`
  - 复用新的统一替换上下文。
  - 在 `desensitize_case` 中，当 `maskAttachment=true` 时调用附件脱敏编排服务。
  - 返回 `attachmentResults`、`imageResults`、`attachmentErrors`。

- `backend/.env.example`
  - 增加 ComfyUI gRPC 配置示例。

- `backend/requirements.txt`
  - 增加 gRPC 运行依赖。

- `script.js`
  - 只做最小展示兼容。
  - 如果后端返回 `processMethod`、`fallbackUsed`、`sourceFileType`、`embeddedIndex`，在现有附件/图片预览中显示处理状态。

### 1.3 新增测试文件

- `tests/test_desensitization_replacements.py`
- `tests/test_image_llm_analyzer.py`
- `tests/test_comfyui_client.py`
- `tests/test_attachment_desensitizer.py`
- `tests/test_case_desensitize_route_helpers.py`

---

## 2. 任务拆分

## 任务一：统一替换映射

**目标：** 把现有 `_generate_llm_replacement` 和 `_apply_llm_entities_to_fields` 的核心能力抽成可复用上下文。

**测试先行：**

1. 写测试：同一个 `(entity_type, original)` 多次获取替换值必须一致。
2. 写测试：不同字段中出现同一手机号、车牌、姓名时，替换值一致。
3. 写测试：附件新增敏感项会加入统一 `replacements`。

**实现要点：**

- 新建 `ReplacementContext`。
- 提供 `replacement_for(entity_type, original)`。
- 提供 `apply_entities_to_fields(fields, entities)`。
- 保持前端现有字段：
  - `type`
  - `original`
  - `replacement`
  - `field`
  - `count`

**验证命令：**

```bash
python -m unittest tests.test_desensitization_replacements
```

---

## 任务二：多模态 LLM 图片判断模块

**目标：** 图片发送给多模态 LLM 后，后端只接受结构化 JSON 作为业务结果。

**测试先行：**

1. 写测试：能从带说明文字或代码块的模型输出中提取 JSON。
2. 写测试：缺少 `sensitive_targets` 时抛出可理解错误。
3. 写测试：生成的 prompt 明确要求只返回 JSON。
4. 写测试：车牌、身份证、人像的目标类型能被规范化。

**实现要点：**

- 新建 `ImageLLMResponseError`。
- 新建 `extract_image_analysis_json(text)`。
- 新建 `normalize_image_analysis(payload)`。
- 新建 `build_image_analysis_prompt(context)`。
- 真实多模态传图格式先留在函数参数和配置中，不在第一步硬编码。

**验证命令：**

```bash
python -m unittest tests.test_image_llm_analyzer
```

---

## 任务三：ComfyUI gRPC 客户端

**目标：** Python 后端作为 gRPC 客户端调用现有 ComfyUI 服务。

**已确认 proto：**

```proto
syntax = "proto3";

package monitor;

service MonitorService {
  rpc RunEditFlow(GenerateMonitorPhotoRequest) returns (GenerateMonitorPhotoResponse);
}

message GenerateMonitorPhotoRequest {
  string prompts = 1;
  string save_path = 2;
  optional string base_image_path = 3;
}

message GenerateMonitorPhotoResponse {
  int32 task_id = 1;
  string message = 2;
}
```

**测试先行：**

1. 写测试：从环境变量读取 `COMFYUI_GRPC_HOST`、`COMFYUI_GRPC_PORT`、`COMFYUI_GRPC_TIMEOUT_SECONDS`。
2. 写测试：车牌替换 prompt 必须包含虚拟车牌。
3. 写测试：注入假 stub 后能返回 `task_id` 和输出文件名。
4. 写测试：gRPC 调用失败时抛出 `ComfyUIServiceError`。

**实现要点：**

- 新建 `ComfyUIConfig`。
- 新建 `ComfyUIServiceError`。
- 新建 `build_plate_replace_prompt(original_plate, replacement_plate)`。
- 新建 `run_edit_flow(prompts, base_image_path, save_path, config=None, stub=None)`。
- 第一阶段测试使用注入 stub，不要求本机存在真实 ComfyUI 服务。

**验证命令：**

```bash
python -m unittest tests.test_comfyui_client
```

---

## 任务四：附件脱敏编排服务

**目标：** 把附件文字、直接上传图片、文档内嵌图片统一纳入自动脱敏预览。

**测试先行：**

1. 写测试：直接上传图片如果 LLM 返回 `local_blur`，调用本地图片脱敏函数。
2. 写测试：直接上传图片如果 LLM 返回 `comfyui_replace`，调用 ComfyUI。
3. 写测试：ComfyUI 失败时自动降级本地模糊。
4. 写测试：Word 文档文字替换后保存为新文件，不覆盖原文件。
5. 写测试：返回结果包含 `attachmentResults`、`imageResults`、`errors`。

**实现要点：**

- 新建 `desensitize_case_attachments(...)`。
- 所有外部能力都支持注入：
  - 图片 LLM 分析函数。
  - ComfyUI 调用函数。
  - 本地图片脱敏函数。
- 预览阶段只生成脱敏副本，不覆盖原附件。
- PDF 第一阶段如果不能可靠回写，返回明确错误，不写假成功。

**验证命令：**

```bash
python -m unittest tests.test_attachment_desensitizer
```

---

## 任务五：接入自动脱敏接口

**目标：** 保持现有接口路径不变，把附件脱敏结果合并到自动脱敏响应。

**涉及接口：**

```text
POST /api/cases/<case_id>/desensitize
```

**测试先行：**

1. 写测试：正文 LLM 识别结果进入统一替换映射。
2. 写测试：`maskAttachment=true` 时调用附件脱敏服务。
3. 写测试：附件服务失败时响应里有 `attachmentErrors`，但正文脱敏结果仍返回。
4. 写测试：`maskAttachment=false` 时返回空数组，不处理附件。

**实现要点：**

- `cases.py` 中只保留路由协调逻辑。
- 文本替换使用 `ReplacementContext`。
- 附件处理交给 `attachment_desensitizer.py`。
- 响应结构保持兼容：

```json
{
  "ok": true,
  "engine": "llm",
  "content": "脱敏正文",
  "description": "脱敏摘要",
  "title": "脱敏标题",
  "location": "脱敏地点",
  "replacements": [],
  "attachmentResults": [],
  "imageResults": [],
  "attachmentErrors": [],
  "msg": "脱敏处理完成"
}
```

**验证命令：**

```bash
python -m unittest tests.test_case_desensitize_route_helpers
python -m unittest tests.test_llm_desensitizer
```

---

## 任务六：前端预览兼容

**目标：** 复用现有预览能力，展示后端新增附件图片处理状态。

**实现要点：**

- 不重做页面结构。
- 在现有 `attachmentResults` 和 `imageResults` 渲染中兼容：
  - `processMethod`
  - `fallbackUsed`
  - `sourceFileType`
  - `embeddedIndex`
  - `error`
- 继续保持确认入库前不保存原附件。

**验证方式：**

1. 检查浏览器控制台无语法错误。
2. 使用模拟响应确认附件图片区域能显示处理状态。
3. 若本地服务可启动，再做一次手工预览验证。

---

## 任务七：最终验证

**后端测试：**

```bash
python -m unittest tests.test_llm_desensitizer
python -m unittest tests.test_desensitization_replacements
python -m unittest tests.test_image_llm_analyzer
python -m unittest tests.test_comfyui_client
python -m unittest tests.test_attachment_desensitizer
python -m unittest tests.test_case_desensitize_route_helpers
```

**Python 编译检查：**

```bash
python -m py_compile backend/*.py
```

**不执行：**

```bash
git status
git add
git commit
git push
git reset
git checkout
```

---

## 3. 第一阶段边界

第一阶段优先交付可测试、可集成的后端能力：

1. 统一替换映射。
2. 图片 LLM JSON 判断。
3. ComfyUI gRPC 客户端封装。
4. 直接上传图片智能脱敏。
5. Word 附件文字脱敏副本。
6. 自动脱敏接口返回附件和图片预览数据。

PDF/Word 完整版式回写属于高风险实现点。第一阶段可以先提供处理入口、错误返回和测试边界；不得在未验证前声称已经完整支持复杂 PDF/Word 原格式回写。

## 4. 风险与注意事项

1. 日志中不得输出身份证号、手机号、车牌号、完整图片 Base64 或附件全文。
2. ComfyUI 成功返回后不做二次本地兜底模糊，按需求由预览和管理员确认把关。
3. ComfyUI 失败时必须回退本地模糊，避免单张图片阻塞整次脱敏。
4. 预览阶段不得覆盖数据库和原始附件。
5. 所有新增配置必须同步到 `.env.example`。

## 5. 本轮完成记录

已完成：

1. 新增统一替换映射模块 `backend/desensitization_replacements.py`。
2. 新增多模态图片 LLM JSON 分析模块 `backend/image_llm_analyzer.py`。
3. 新增 ComfyUI gRPC 客户端封装 `backend/comfyui_client.py`。
4. 新增附件脱敏编排模块 `backend/attachment_desensitizer.py`。
5. `POST /api/cases/<case_id>/desensitize` 已接入统一替换映射和附件脱敏编排。
6. 前端图片预览已兼容 `processMethod` 和 `fallbackUsed`，可显示本地模糊、ComfyUI 替换和降级模糊状态。
7. `.env.example` 已补充 `COMFYUI_GRPC_HOST=192.168.1.10` 等 ComfyUI 配置示例。
8. `backend/requirements.txt` 已补充 `grpcio` 依赖。

已验证：

```bash
conda run -n casebase python -m unittest tests.test_desensitization_replacements tests.test_image_llm_analyzer tests.test_comfyui_client tests.test_attachment_desensitizer tests.test_case_desensitize_route_helpers tests.test_llm_desensitizer
conda run -n casebase python -m py_compile backend/desensitization_replacements.py backend/image_llm_analyzer.py backend/comfyui_client.py backend/attachment_desensitizer.py backend/cases.py
conda run -n interrogation_env node --check script.js
conda run -n casebase python -c "import sys; sys.path.insert(0, 'backend'); import app; print('app import ok')"
```

暂未完成：

1. 未生成真实 `monitor_pb2.py` 和 `monitor_pb2_grpc.py`，当前真实 ComfyUI 调用仍需要把 proto 生成文件放入后端可导入路径。
2. PDF 原格式回写仍保留为后续高风险任务，当前未声称完整支持复杂 PDF 版式回写。
3. Word 内嵌图片回写仍需结合真实样本继续补齐。
