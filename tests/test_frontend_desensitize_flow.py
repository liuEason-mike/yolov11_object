import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "script.js"
STYLE = ROOT / "style.css"
INDEX = ROOT / "index.html"


def _function_body(function_name):
    source = SCRIPT.read_text(encoding="utf-8")
    match = re.search(rf"(?:async\s+)?function {function_name}\([^)]*\) \{{", source)
    if not match:
        raise AssertionError(f"{function_name} function not found")

    index = match.end()
    depth = 1
    while index < len(source) and depth:
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        index += 1
    return source[match.end():index - 1]


def _css_block(selector):
    source = STYLE.read_text(encoding="utf-8")
    match = re.search(rf"{re.escape(selector)}\s*\{{", source)
    if not match:
        raise AssertionError(f"{selector} css block not found")

    index = match.end()
    depth = 1
    while index < len(source) and depth:
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        index += 1
    return source[match.end():index - 1]


class FrontendDesensitizeFlowTests(unittest.TestCase):
    def test_main_auto_desensitize_uses_llm_image_results(self):
        body = _function_body("applyDesensitization")

        self.assertIn("let imageResults = data.imageResults || []", body)
        self.assertIn("imageResults = buildPreviewImageResults(state.currentPreviewCase)", body)
        self.assertIn("maskAttachment: false", body)
        self.assertIn("knownReplacements", body)
        self.assertNotIn("/desensitize-images", body)
        self.assertIn("renderCurrentDesensitizedPreview()", body)
        self.assertNotIn("compare-section-image", body)

    def test_preview_case_renders_image_comparison_before_auto_desensitize(self):
        body = _function_body("selectPreviewCase")

        self.assertIn("renderPreviewCaseImagePanel()", body)

    def test_unprocessed_preview_images_are_not_uploaded_on_approve(self):
        body = _function_body("approveCase")

        self.assertIn('[data-include-on-approve="true"]', body)

    def test_image_modal_uses_dom_file_id_before_auto_desensitize(self):
        body = _function_body("openDesensitizeModal")

        self.assertIn("imgItem.dataset.fileId", body)
        self.assertNotIn("state.desensitizedData.imageResults[index].fileId", body)

    def test_image_preview_panel_uses_compact_internal_scroll_layout(self):
        panel = _css_block(".image-desensitize-panel")
        container = _css_block(".image-desensitize-panel .image-comparison-container")
        item = _css_block(".image-desensitize-panel .image-comparison-item")
        body = _css_block(".image-desensitize-panel .image-compare-body")
        image = _css_block(".image-desensitize-panel .image-compare-body img")

        self.assertIn("max-height: 260px", panel)
        self.assertIn("overflow: hidden", panel)
        self.assertIn("max-height: 190px", container)
        self.assertIn("overflow-y: auto", container)
        self.assertIn("max-height: 170px", item)
        self.assertIn("overflow: hidden", item)
        self.assertIn("grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr)", body)
        self.assertIn("overflow-y: auto", body)
        self.assertIn("max-height: 96px", image)

    def test_frontend_does_not_render_ai_all_desensitize_button(self):
        source = SCRIPT.read_text(encoding="utf-8")

        self.assertNotIn("AI全部脱敏", source)
        self.assertNotIn("runAiDesensitizeAllImages", source)
        self.assertNotIn("ai-all-desensitize-btn", source)

    def test_ai_generate_uses_single_image_comfyui_endpoint_with_replacements(self):
        body = _function_body("triggerAIGenerate")

        self.assertIn("ai-generate", body)
        self.assertIn("knownReplacements", body)
        self.assertIn("state.desensitizedData.replacements", body)
        self.assertIn("isSingleImageAiGenerating", body)
        self.assertIn("setDesensitizeToolbarDisabled(true)", body)
        self.assertIn("setDesensitizeToolbarDisabled(false)", body)
        self.assertIn("setDesensitizeInlineStatus(index, 'AI生图中')", body)
        self.assertIn("hideDesensitizeInlineStatus(index)", body)
        self.assertIn("showToast('AI生成成功', 'success')", body)
        self.assertNotIn("setTimeout", body)

    def test_preview_images_use_incremental_display_names(self):
        build_body = _function_body("buildPreviewImageResults")
        render_body = _function_body("renderImageComparisonHtml")

        self.assertIn("displayName: `图片${index + 1}`", build_body)
        self.assertIn("getImageDisplayName(result, index)", render_body)
        self.assertIn("escapeHtml(displayName)", render_body)

    def test_processed_image_opens_readonly_large_preview(self):
        render_body = _function_body("renderImageComparisonHtml")
        preview_body = _function_body("previewProcessedImage")

        self.assertIn("previewProcessedImage(", render_body)
        self.assertIn("处理后图（点击放大查看）", render_body)
        self.assertIn("previewImage(", preview_body)
        self.assertNotIn("openDesensitizeModal", preview_body)

    def test_attachment_results_render_embedded_image_list(self):
        render_preview_body = _function_body("renderCurrentDesensitizedPreview")
        render_body = _function_body("renderAttachmentDesensitizeHtml")
        embedded_render_body = _function_body("renderAttachmentEmbeddedImagesHtml")

        self.assertIn("renderAttachmentDesensitizeHtml(attachmentResults)", render_preview_body)
        self.assertIn("embeddedImages", render_body)
        self.assertIn("buildDesensitizedFileUrl", render_body)
        self.assertIn("previewAttachmentEmbeddedImage", embedded_render_body)

    def test_attachment_embedded_image_preview_uses_side_by_side_modal(self):
        preview_body = _function_body("previewAttachmentEmbeddedImage")

        self.assertIn("buildDesensitizedFileUrl", preview_body)
        self.assertIn("attachment-image-preview-body", preview_body)
        self.assertIn("showModal(", preview_body)

    def test_attachment_embedded_image_styles_keep_compact_grid_layout(self):
        embedded_list = _css_block(".attachment-embedded-list")
        embedded_item = _css_block(".embedded-image-item")
        preview_body = _css_block(".attachment-image-preview-body")

        self.assertIn("display: flex", embedded_list)
        self.assertIn("grid-template-columns: 64px minmax(0, 1fr) auto", embedded_item)
        self.assertIn("grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr)", preview_body)

    def test_attachment_desensitization_uses_separate_endpoint_with_known_replacements(self):
        body = _function_body("applyAttachmentDesensitization")

        self.assertIn("desensitize-attachments", body)
        self.assertIn("knownReplacements", body)
        self.assertIn("state.desensitizedData.replacements", body)
        self.assertIn("mergeAttachmentResultsByFileId", body)
        self.assertIn("mergeReplacementResults", body)

    def test_attachment_button_starts_disabled_until_body_preview_exists(self):
        source = INDEX.read_text(encoding="utf-8")

        self.assertIn('id="attachment-desensitize-btn"', source)
        self.assertIn('onclick="applyAttachmentDesensitization()"', source)
        self.assertIn("disabled", source)


if __name__ == "__main__":
    unittest.main()
