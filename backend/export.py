import io
import os
import csv
import zipfile
from datetime import datetime
from flask import Blueprint, request, jsonify, send_file, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from db_instance import db
from models import Case, CaseFile, User

export_bp = Blueprint('export', __name__)


def _make_filename(ext):
    """生成导出文件名：时间戳_导出人账号.扩展名"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    account = user.account if user else 'unknown'
    ts = datetime.now().strftime('%Y%m%d%H%M%S')
    return f'{ts}_{account}.{ext}'


def _sanitize_export_dir_name(value):
    safe = ''.join(c for c in (value or '') if c.isalnum() or c in (' ', '-', '_', '（', '）', '、'))
    return safe[:40] or '未命名案例'


def _resolve_export_attachment_source(case_file):
    """
    解析导出时应使用的附件文件路径。

    规则：
    1. 优先使用当前 `CaseFile.file_path`，它可能已经在审核入库时被替换为脱敏副本；
    2. 若当前路径失效，则回退到原始附件保存目录尝试查找原件；
    3. 都找不到则返回空，导出时跳过该附件。
    """
    candidates = []

    current_path = (case_file.file_path or '').strip()
    if current_path:
        candidates.append(current_path)

    upload_root = current_app.config.get('UPLOAD_FOLDER') or ''
    saved_name = (case_file.saved_name or '').strip()
    case_id = str(case_file.case_id or '').strip()
    if upload_root and saved_name and case_id:
        candidates.extend([
            os.path.join(upload_root, case_id, saved_name),
            os.path.join(upload_root, 'caseimages', case_id, saved_name),
        ])

    seen = set()
    for candidate in candidates:
        normalized = os.path.abspath(candidate)
        if normalized in seen:
            continue
        seen.add(normalized)
        if os.path.exists(normalized) and os.path.isfile(normalized):
            return normalized
    return ''


def _resolve_export_attachment_name(case_file, source_path):
    """
    生成 ZIP 内的附件文件名。

    优先使用业务侧展示名称 `original_name`；若扩展名与真实文件不一致，则以真实扩展名修正。
    """
    display_name = (case_file.original_name or '').strip() or (case_file.saved_name or '').strip() or f'附件_{case_file.id}'
    source_ext = os.path.splitext(source_path or '')[1]
    name_root, name_ext = os.path.splitext(display_name)
    if source_ext and source_ext.lower() != name_ext.lower():
        return f'{name_root or display_name}{source_ext}'
    return display_name


def _collect_export_attachments(case_obj):
    case_files = CaseFile.query.filter_by(case_id=case_obj.id).all()
    export_files = []
    skipped_files = []

    for case_file in case_files:
        source_path = _resolve_export_attachment_source(case_file)
        if not source_path:
            skipped_files.append({
                'file_id': case_file.id,
                'name': case_file.original_name or case_file.saved_name or f'附件_{case_file.id}',
            })
            continue
        export_files.append({
            'source_path': source_path,
            'export_name': _resolve_export_attachment_name(case_file, source_path),
            'case_file': case_file,
        })

    return export_files, skipped_files


def _resolve_pdf_font_path():
    """返回当前环境可用的中文字体路径，优先读取项目内 `backend/fonts/`。"""
    project_font_dir = os.path.join(os.path.dirname(__file__), 'fonts')
    project_font_candidates = [
        os.path.join(project_font_dir, 'wqy-microhei.ttc'),
        os.path.join(project_font_dir, 'wqy-zenhei.ttc'),
        os.path.join(project_font_dir, 'NotoSansCJK-Regular.ttc'),
        os.path.join(project_font_dir, 'NotoSansCJKsc-Regular.otf'),
    ]
    for font_path in project_font_candidates:
        if os.path.exists(font_path):
            return font_path

    font_paths = [
        '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
        '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
        '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
        '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc',
        '/System/Library/Fonts/PingFang.ttc',
        '/System/Library/Fonts/STHeiti Medium.ttc',
        '/System/Library/Fonts/Hiragino Sans GB.ttc',
        'C:\\Windows\\Fonts\\msyh.ttc',
        'C:\\Windows\\Fonts\\simhei.ttf',
    ]
    for font_path in font_paths:
        if os.path.exists(font_path):
            return font_path
    return ''


def _pack_zip(cases, doc_bytes, doc_filename):
    """将文档 + 附件打包为 ZIP，返回 (BytesIO, zip_filename, written_count, skipped_count)"""
    zip_buf = io.BytesIO()
    written_count = 0
    skipped_count = 0
    with zipfile.ZipFile(zip_buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        # 写入文档
        zf.writestr(doc_filename, doc_bytes.getvalue())

        # 按案例建子目录存放附件
        for case in cases:
            export_files, skipped_files = _collect_export_attachments(case)
            if not export_files and not skipped_files:
                continue
            # 子目录名用案例编号+标题（去除特殊字符）
            safe_title = _sanitize_export_dir_name(case.title)
            subdir = f'{case.id}_{safe_title}/附件'

            for item in export_files:
                arcname = f'{subdir}/{item["export_name"]}'
                zf.write(item['source_path'], arcname)
                written_count += 1

            skipped_count += len(skipped_files)
            if skipped_files:
                skipped_lines = ['以下附件未能找到可导出的文件路径，已跳过：']
                skipped_lines.extend(f'- {item["name"]}' for item in skipped_files)
                zf.writestr(
                    f'{subdir}/_导出说明.txt',
                    '\n'.join(skipped_lines)
                )

    zip_buf.seek(0)
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    account = user.account if user else 'unknown'
    ts = datetime.now().strftime('%Y%m%d%H%M%S')
    zip_filename = f'{ts}_{account}_含附件.zip'
    return zip_buf, zip_filename, written_count, skipped_count


@export_bp.route('/', methods=['POST'])
@jwt_required()
def export_cases():
    """导出案例 — 支持 PDF / Word 格式，可选包含附件（打包 ZIP）"""
    try:
        data = request.get_json()
        export_format = data.get('format', 'pdf')
        selected_ids = data.get('selectedIds', [])
        include_attachments = data.get('includeAttachments', False)

        query = Case.query.filter(Case.status == 'approved')

        if selected_ids:
            query = query.filter(Case.id.in_(selected_ids))

        cases = query.order_by(Case.created_at.desc()).all()

        if not cases:
            return jsonify({'ok': False, 'msg': '没有可导出的案例'}), 400

        if export_format == 'word':
            result = _export_word(cases, as_bytes=include_attachments)
        else:
            result = _export_pdf(cases, as_bytes=include_attachments)

        # 不含附件：直接返回文档
        if not include_attachments:
            return result

        # 含附件：打包 ZIP
        if export_format == 'word':
            doc_bytes, doc_filename = result
        else:
            doc_bytes, doc_filename = result

        # 检查是否有附件记录
        has_attachments = any(
            CaseFile.query.filter_by(case_id=c.id).first() is not None
            for c in cases
        )

        if not has_attachments:
            # 没有附件，直接返回文档
            doc_bytes.seek(0)
            from urllib.parse import quote
            encoded_filename = quote(doc_filename)
            mimetype = 'application/pdf' if export_format != 'word' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            return send_file(
                doc_bytes,
                mimetype=mimetype,
                as_attachment=True,
                download_name=doc_filename
            ), 200, {'Content-Disposition': f"attachment; filename*=UTF-8''{encoded_filename}"}

        zip_buf, zip_filename, written_count, skipped_count = _pack_zip(cases, doc_bytes, doc_filename)
        current_app.logger.info(
            '案例导出完成: selected_cases=%s include_attachments=%s written_attachments=%s skipped_attachments=%s',
            len(cases),
            include_attachments,
            written_count,
            skipped_count,
        )
        from urllib.parse import quote
        encoded_filename = quote(zip_filename)
        return send_file(
            zip_buf,
            mimetype='application/zip',
            as_attachment=True,
            download_name=zip_filename
        ), 200, {'Content-Disposition': f"attachment; filename*=UTF-8''{encoded_filename}"}
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f'[案例导出错误] {str(e)}')
        print(error_trace)
        return jsonify({'ok': False, 'msg': f'导出失败: {str(e)}'}), 500


def _export_pdf(cases, as_bytes=False):
    """导出 PDF。as_bytes=True 时返回 (BytesIO, filename) 而非 Flask response"""
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    class ChinesePDF(FPDF):
        def header(self):
            self.set_font('chinese', '', 10)
            self.set_text_color(148, 163, 184)
            self.cell(0, 8, '公安院校案例管理系统 — 案例导出', 0, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align='R')
            self.ln(2)

        def footer(self):
            self.set_y(-15)
            self.set_font('chinese', '', 8)
            self.set_text_color(148, 163, 184)
            self.cell(0, 10, f'第 {self.page_no} / {{nb}} 页', 0, 0, 'C')

    pdf = ChinesePDF()
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=20)

    # 注册中文字体，优先使用当前环境已确认存在的文泉驿字体。
    font_path = _resolve_pdf_font_path()
    if not font_path:
        raise RuntimeError('PDF 导出失败：当前服务器未找到可用的中文字体文件，请安装文泉驿或 Noto CJK 字体')

    pdf.add_font('chinese', '', font_path)
    pdf.add_font('chinese', 'B', font_path)

    for i, case in enumerate(cases):
        pdf.add_page()

        # 标题
        pdf.set_font('chinese', 'B', 16)
        pdf.set_text_color(30, 64, 175)
        pdf.multi_cell(0, 10, case.title or '', 0, 'L',
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(4)

        # 分隔线
        pdf.set_draw_color(59, 130, 246)
        pdf.set_line_width(0.5)
        pdf.line(10, pdf.get_y(), 200, pdf.get_y())
        pdf.ln(6)

        # 基本信息
        info_items = [
            ('案例编号', case.id),
            ('案例类型', case.type_name),
            ('案发地点', case.location or '未记录'),
            ('案发时间', case.date or '未记录'),
            ('上传人', case.uploader.name if case.uploader else '未知'),
            ('上传时间', case.upload_time or '未记录'),
        ]
        for label, value in info_items:
            pdf.set_font('chinese', '', 11)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(0, 7, f'{label}：{value or "未记录"}', 0, 'L',
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        pdf.ln(4)

        # 案例描述
        if case.description:
            pdf.set_font('chinese', 'B', 12)
            pdf.set_text_color(30, 64, 175)
            pdf.cell(0, 8, '案例描述', 0, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font('chinese', '', 10)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(0, 6, _strip_html(case.description), 0, 'L',
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(4)

        # 案例内容
        if case.content:
            pdf.set_font('chinese', 'B', 12)
            pdf.set_text_color(30, 64, 175)
            pdf.cell(0, 8, '案例内容', 0, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font('chinese', '', 10)
            pdf.set_text_color(51, 65, 85)
            # 清理HTML后按段落输出
            clean_content = _strip_html(case.content)
            for paragraph in clean_content.split('\n'):
                line = paragraph.strip()
                if line:
                    pdf.multi_cell(0, 6, line, 0, 'L',
                                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                else:
                    pdf.ln(3)

        # 关键词
        if case.keywords:
            pdf.ln(4)
            pdf.set_font('chinese', 'B', 12)
            pdf.set_text_color(30, 64, 175)
            pdf.cell(0, 8, '关键词', 0, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font('chinese', '', 10)
            pdf.set_text_color(51, 65, 85)
            kw_list = [k.strip() for k in case.keywords.split(',') if k.strip()]
            pdf.multi_cell(0, 6, '、'.join(kw_list), 0, 'L',
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        # 附件信息
        case_files = CaseFile.query.filter_by(case_id=case.id).all()
        if case_files:
            pdf.ln(4)
            pdf.set_font('chinese', 'B', 12)
            pdf.set_text_color(30, 64, 175)
            pdf.cell(0, 8, f'附件（{len(case_files)} 个）', 0, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font('chinese', '', 10)
            pdf.set_text_color(51, 65, 85)
            for cf in case_files:
                size_str = f'{cf.file_size / 1024:.1f}KB' if cf.file_size < 1024 * 1024 else f'{cf.file_size / 1024 / 1024:.1f}MB'
                pdf.multi_cell(0, 6, f'· {cf.original_name}（{size_str}）', 0, 'L',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    byte_output = io.BytesIO()
    # fpdf2 新版本兼容性修复：先获取字节串，再写入 BytesIO
    pdf_bytes = pdf.output(dest='S')
    if isinstance(pdf_bytes, str):
        pdf_bytes = pdf_bytes.encode('latin-1')
    byte_output.write(pdf_bytes)
    byte_output.seek(0)

    filename = _make_filename('pdf')

    if as_bytes:
        return byte_output, filename

    # RFC 5987 编码文件名
    from urllib.parse import quote
    encoded_filename = quote(filename)

    return send_file(
        byte_output,
        mimetype='application/pdf',
        as_attachment=True,
        download_name=filename
    ), 200, {'Content-Disposition': f"attachment; filename*=UTF-8''{encoded_filename}"}


def _strip_html(text):
    """清理HTML标签，保留纯文本"""
    import re
    if not text:
        return ''
    # 替换常见的HTML标签为空格或换行
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</p>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</div>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</li>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</h[1-6]>', '\n', text, flags=re.IGNORECASE)
    # 移除所有其他HTML标签
    text = re.sub(r'<[^>]+>', '', text)
    # 处理HTML实体
    text = text.replace('&nbsp;', ' ')
    text = text.replace('&lt;', '<')
    text = text.replace('&gt;', '>')
    text = text.replace('&amp;', '&')
    text = text.replace('&quot;', '"')
    text = text.replace('&#39;', "'")
    # 清理多余空白
    lines = [line.strip() for line in text.split('\n')]
    text = '\n'.join(line for line in lines if line)
    return text


def _export_word(cases, as_bytes=False):
    """导出 Word。as_bytes=True 时返回 (BytesIO, filename) 而非 Flask response"""
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    # 设置默认字体
    style = doc.styles['Normal']
    font = style.font
    font.name = '宋体'
    font.size = Pt(11)
    style.element.rPr.rFonts.set(
        '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia', '宋体'
    )

    for i, case in enumerate(cases):
        # 标题
        title_para = doc.add_heading(case.title, level=1)
        title_run = title_para.runs[0]
        title_run.font.color.rgb = RGBColor(30, 64, 175)
        title_run.font.size = Pt(18)

        # 基本信息
        info_items = [
            ('案例编号', case.id),
            ('案例类型', case.type_name),
            ('案发地点', case.location or '未记录'),
            ('案发时间', case.date or '未记录'),
            ('上传人', case.uploader.name if case.uploader else '未知'),
            ('上传时间', case.upload_time or ''),
        ]
        for label, value in info_items:
            p = doc.add_paragraph()
            run_label = p.add_run(f'{label}：')
            run_label.bold = True
            run_label.font.color.rgb = RGBColor(100, 116, 139)
            run_label.font.size = Pt(11)
            run_value = p.add_run(str(value))
            run_value.font.size = Pt(11)

        # 案例描述
        if case.description:
            doc.add_heading('案例描述', level=2)
            doc.add_paragraph(_strip_html(case.description))

        # 案例内容
        if case.content:
            doc.add_heading('案例内容', level=2)
            # 清理HTML后按段落处理
            clean_content = _strip_html(case.content)
            for paragraph in clean_content.split('\n'):
                line = paragraph.strip()
                if line:
                    doc.add_paragraph(line)

        # 关键词
        if case.keywords:
            doc.add_heading('关键词', level=2)
            kw_list = [k.strip() for k in case.keywords.split(',') if k.strip()]
            doc.add_paragraph('、'.join(kw_list))

        # 附件信息
        case_files = CaseFile.query.filter_by(case_id=case.id).all()
        if case_files:
            doc.add_heading(f'附件（{len(case_files)} 个）', level=2)
            for cf in case_files:
                size_str = f'{cf.file_size / 1024:.1f}KB' if cf.file_size < 1024 * 1024 else f'{cf.file_size / 1024 / 1024:.1f}MB'
                p = doc.add_paragraph()
                run_file = p.add_run(f'· {cf.original_name}（{size_str}）')
                run_file.font.size = Pt(10)

        # 分页（最后一个不加）
        if i < len(cases) - 1:
            doc.add_page_break()

    byte_output = io.BytesIO()
    doc.save(byte_output)
    byte_output.seek(0)

    filename = _make_filename('docx')

    if as_bytes:
        return byte_output, filename

    from urllib.parse import quote
    encoded_filename = quote(filename)

    return send_file(
        byte_output,
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        as_attachment=True,
        download_name=filename
    ), 200, {'Content-Disposition': f"attachment; filename*=UTF-8''{encoded_filename}"}
