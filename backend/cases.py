import re
import os
import uuid
import random
import shutil
import tempfile
from difflib import SequenceMatcher
from datetime import datetime
from flask import Blueprint, request, jsonify, send_file, current_app, has_app_context
from flask_jwt_extended import jwt_required, get_jwt_identity
from db_instance import db
from models import Case, User, CaseFile, OperationLog, Message
from llm_desensitizer import (
    LLMConfigError,
    LLMResponseError,
    LLMServiceError,
    build_case_payload,
    call_llm_entities,
    filter_entities,
)
from attachment_desensitizer import desensitize_case_attachments
from comfyui_client import ComfyUIConfig, run_edit_flow, resolve_base_image_path
from desensitization_replacements import ReplacementContext
from image_llm_analyzer import call_image_analysis, normalize_image_analysis

ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx', 'jpg', 'jpeg', 'png', 'mp4', 'avi', 'txt', 'xlsx', 'xls', 'ppt', 'pptx', 'zip', 'rar'}
IMPORT_EXTENSIONS = {'pdf', 'doc', 'docx'}
IMAGE_ATTACHMENT_EXTENSIONS = {'jpg', 'jpeg', 'png', 'bmp', 'gif', 'tiff', 'webp'}
CASE_IMAGE_SUBDIR = 'caseimages'
SINGLE_IMAGE_REPLACEMENT_PRIORITY = ['license_plate', 'id_card_number', 'phone', 'name', 'address']

cases_bp = Blueprint('cases', __name__)


def add_log(user_id, case_id, action, detail=''):
    """记录操作日志"""
    case = Case.query.get(case_id) if case_id else None
    log = OperationLog(
        user_id=user_id, case_id=case_id, action=action, detail=detail,
        case_title=case.title if case else ''
    )
    db.session.add(log)


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def allowed_import_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in IMPORT_EXTENSIONS


def _is_image_extension(extension):
    return (extension or '').lower() in IMAGE_ATTACHMENT_EXTENSIONS


def _case_image_dir(case_id):
    return os.path.join(current_app.config['UPLOAD_FOLDER'], CASE_IMAGE_SUBDIR, str(case_id))


def _case_attachment_dir(case_id, extension=''):
    if _is_image_extension(extension):
        return _case_image_dir(case_id)
    return os.path.join(current_app.config['UPLOAD_FOLDER'], str(case_id))


def extract_text_from_pdf(file_path):
    """从 PDF 文件提取带格式的文本内容"""
    try:
        import fitz  # pymupdf
        
        doc = fitz.open(file_path)
        paragraphs = []
        
        for page_num, page in enumerate(doc, 1):
            # 提取页面所有文本块
            blocks = page.get_text("blocks")
            
            for block in blocks:
                # block: (x0, y0, x1, y1, text, block_no, block_type)
                text = block[4].strip()
                if not text:
                    continue
                
                # 清理文本：移除多余空白
                lines = text.split('\n')
                cleaned_lines = []
                for line in lines:
                    line = line.strip()
                    if line:
                        cleaned_lines.append(line)
                
                if cleaned_lines:
                    para_text = ' '.join(cleaned_lines)
                    
                    # 智能判断段落样式
                    # 检查是否为大标题（通常较短且可能以特定字符开头）
                    if len(para_text) < 50 and not para_text.endswith('。') and not para_text.endswith('，'):
                        paragraphs.append(('h2', para_text))
                    else:
                        paragraphs.append(('p', para_text))
            
            # 添加分页分隔符
            if page_num < len(doc):
                paragraphs.append(('hr', ''))
        
        doc.close()
        
        # 转换为 HTML
        html_parts = []
        for tag, text in paragraphs:
            if tag == 'hr':
                html_parts.append('<hr style="border:none;border-top:1px dashed #ccc;margin:15px 0">')
            elif tag == 'h2':
                html_parts.append(f'<h2>{text}</h2>')
            else:
                html_parts.append(f'<p>{text}</p>')
        
        return '\n'.join(html_parts) if html_parts else ''
        
    except ImportError:
        return "[请安装 pymupdf: pip install pymupdf]"
    except Exception as e:
        return f"[PDF 解析失败: {str(e)}]"


def extract_text_from_docx(file_path):
    """从 Word (.docx) 文件提取带格式的 HTML 内容"""
    try:
        from docx import Document
        from docx.shared import Pt
        from docx.enum.text import WD_PARAGRAPH_ALIGNMENT
        import html
        
        doc = Document(file_path)
        html_parts = []
        
        def style_to_css(run):
            """将 run 样式转换为内联 CSS"""
            styles = []
            if run.bold:
                styles.append('font-weight: bold')
            if run.italic:
                styles.append('font-style: italic')
            if run.underline:
                styles.append('text-decoration: underline')
            font = run.font
            if font.color and font.color.rgb:
                styles.append('color: rgb({},{},{})'.format(
                    font.color.rgb[0], font.color.rgb[1], font.color.rgb[2]
                ))
            if font.size:
                styles.append('font-size: {}pt'.format(font.size.pt))
            return '; '.join(styles) if styles else ''
        
        def para_to_html(para):
            """将段落转换为 HTML"""
            if not para.text.strip():
                return ''
            
            # 根据样式确定 HTML 标签
            style_name = para.style.name.lower() if para.style else ''
            if 'heading' in style_name or 'title' in style_name or '标题' in style_name:
                if '1' in style_name or '一' in style_name:
                    tag = 'h1'
                elif '2' in style_name or '二' in style_name:
                    tag = 'h2'
                elif '3' in style_name or '三' in style_name:
                    tag = 'h3'
                else:
                    tag = 'h4'
            elif 'quote' in style_name or '引用' in style_name:
                tag = 'blockquote'
            else:
                tag = 'p'
            
            # 处理段落内的 runs
            runs_html = []
            for run in para.runs:
                text = html.escape(run.text)
                style = style_to_css(run)
                if style:
                    runs_html.append(f'<span style="{style}">{text}</span>')
                else:
                    runs_html.append(text)
            
            content = ''.join(runs_html)
            return f'<{tag}>{content}</{tag}>'
        
        # 处理段落
        for para in doc.paragraphs:
            html_part = para_to_html(para)
            if html_part:
                html_parts.append(html_part)
        
        # 处理表格
        for table in doc.tables:
            table_html = ['<table style="border-collapse: collapse; width: 100%; margin: 10px 0;">']
            for row in table.rows:
                table_html.append('<tr>')
                for cell in row.cells:
                    text = html.escape(cell.text.strip()).replace('\n', '<br>')
                    table_html.append(f'<td style="border: 1px solid #ddd; padding: 8px;">{text}</td>')
                table_html.append('</tr>')
            table_html.append('</table>')
            html_parts.append(''.join(table_html))
        
        return ''.join(html_parts) if html_parts else ''
    except Exception as e:
        return f"[Word 解析失败: {str(e)}]"


def extract_text_from_doc(file_path):
    """从旧版 Word (.doc) 文件提取文本内容"""
    try:
        # 尝试使用 python-docx (可能对 .doc 文件支持有限)
        from docx import Document
        doc = Document(file_path)
        paragraphs = []
        for para in doc.paragraphs:
            if para.text.strip():
                paragraphs.append(para.text)
        return '\n'.join(paragraphs)
    except Exception:
        # 如果失败，尝试使用 textract 或其他方式
        try:
            import subprocess
            # 尝试使用 antiword (需要系统安装)
            result = subprocess.run(['antiword', file_path], capture_output=True, text=True)
            if result.returncode == 0:
                return result.stdout
        except Exception:
            pass
        return "[.doc 格式解析失败，建议转换为 .docx 或 PDF 后重试]"


def extract_text_from_document(file_path, original_filename):
    """根据文件类型提取带格式的 HTML 内容"""
    ext = original_filename.rsplit('.', 1)[-1].lower() if '.' in original_filename else ''
    
    if ext == 'pdf':
        return extract_text_from_pdf(file_path)
    elif ext == 'docx':
        return extract_text_from_docx(file_path)
    elif ext == 'doc':
        # .doc 格式暂不支持富文本，导出为纯文本段落
        return extract_text_from_doc(file_path)
    else:
        return f"[不支持的文件格式: {ext}]"


@cases_bp.route('/', methods=['GET'])
@jwt_required()
def get_cases():
    """获取案例列表（分页 + 筛选）"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('perPage', 12, type=int)
    case_type = request.args.get('type', '')
    status = request.args.get('status', '')
    keyword = request.args.get('keyword', '')
    location = request.args.get('location', '')
    date_from = request.args.get('dateFrom', '')
    date_to = request.args.get('dateTo', '')
    person = request.args.get('person', '')
    case_number = request.args.get('number', '')
    uploader = request.args.get('uploader', '')
    desensitized = request.args.get('desensitized', '')
    sort_by = request.args.get('sort', 'date-desc')
    created_from = request.args.get('createdFrom', '')
    created_to = request.args.get('createdTo', '')

    query = Case.query

    # 管理员可看所有案例；非管理员只能看到已审核的和自己的案例
    current_user_id = int(get_jwt_identity())
    current_user = User.query.get(current_user_id)
    if not (current_user and current_user.role == 'admin'):
        query = query.filter(
            db.or_(
                Case.status == 'approved',
                Case.uploader_id == current_user_id
            )
        )

    if case_type:
        query = query.filter(Case.type == case_type)
    if status:
        query = query.filter(Case.status == status)
    if desensitized == '1':
        query = query.filter(Case.is_desensitized == True)
    if keyword:
        query = query.filter(
            db.or_(
                Case.title.contains(keyword),
                Case.description.contains(keyword),
                Case.keywords.contains(keyword)
            )
        )
    if location:
        query = query.filter(Case.location.contains(location))
    if date_from:
        query = query.filter(Case.date >= date_from)
    if date_to:
        query = query.filter(Case.date <= date_to)
    if case_number:
        query = query.filter(Case.id.contains(case_number))
    if created_from:
        query = query.filter(Case.created_at >= created_from)
    if created_to:
        # 结束日期包含当天，加一天
        from datetime import datetime as dt, timedelta
        try:
            end_date = dt.strptime(created_to, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(Case.created_at < end_date)
        except ValueError:
            pass

    # 排序
    if sort_by == 'date-desc':
        query = query.order_by(Case.date.desc())
    elif sort_by == 'date-asc':
        query = query.order_by(Case.date.asc())
    elif sort_by == 'views':
        query = query.order_by(Case.views.desc())
    else:
        query = query.order_by(Case.created_at.desc())

    # 按上传人筛选（需要 join）
    if uploader:
        query = query.join(User, Case.uploader_id == User.id).filter(User.name.contains(uploader))

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    cases = [c.to_dict() for c in pagination.items]

    return jsonify({
        'ok': True,
        'cases': cases,
        'total': pagination.total,
        'page': page,
        'perPage': per_page,
        'totalPages': pagination.pages
    })


@cases_bp.route('/<case_id>', methods=['GET'])
@jwt_required()
def get_case(case_id):
    """获取单个案例详情"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    # 增加浏览量
    case.views += 1
    db.session.commit()

    return jsonify({'ok': True, 'case': case.to_dict(include_content=True)})


@cases_bp.route('/', methods=['POST'])
@jwt_required()
def create_case():
    """上传新案例（支持文件上传）"""
    try:
        user_id = int(get_jwt_identity())

        # 兼容 JSON 和 multipart 两种提交方式
        if request.content_type and 'multipart/form-data' in request.content_type:
            title = request.form.get('title', '').strip()
            case_type = request.form.get('type', '').strip()
            location = request.form.get('location', '')
            date = request.form.get('date', '')
            description = request.form.get('description', '')
            keywords = request.form.get('keywords', '')
            content = request.form.get('content', '')
            uploaded_files = request.files.getlist('files')
        else:
            data = request.get_json()
            title = data.get('title', '').strip()
            case_type = data.get('type', '').strip()
            location = data.get('location', '')
            date = data.get('date', '')
            description = data.get('description', '')
            keywords = data.get('keywords', '')
            content = data.get('content', '')
            uploaded_files = []

        if not title or not case_type:
            return jsonify({'ok': False, 'msg': '标题和类型为必填项'}), 400

        type_name_map = {
            'criminal': '刑事案件', 'civil': '民事案件',
            'administrative': '行政案件', 'traffic': '交通事故',
            'cyber': '网络安全', 'drug': '毒品案件',
            'economic': '经济犯罪', 'other': '其他'
        }

        # 生成唯一的案例编号
        from datetime import datetime
        year = datetime.now().year
        # 查找当年最大的序号
        last_case = Case.query.filter(Case.id.like(f'CASE-{year}-%')).order_by(Case.id.desc()).first()
        if last_case:
            try:
                last_num = int(last_case.id.split('-')[-1])
                next_num = last_num + 1
            except:
                next_num = 1
        else:
            next_num = 1
        
        case_id = f'CASE-{year}-{next_num:03d}'
        
        # 确保 ID 绝对唯一（防止并发或极端情况）
        while Case.query.get(case_id):
            next_num += 1
            case_id = f'CASE-{year}-{next_num:03d}'

        case = Case(
            id=case_id,
            title=title,
            type=case_type,
            type_name=type_name_map.get(case_type, case_type),
            location=location,
            date=date,
            description=description,
            keywords=keywords,
            status='pending',
            uploader_id=user_id,
            content=content,
            upload_time=datetime.now().strftime('%Y-%m-%d %H:%M')
        )
        db.session.add(case)
        db.session.flush()  # 确保 case.id 可用

        # 处理文件上传
        saved_files = []
        for f in uploaded_files:
            if f and f.filename and allowed_file(f.filename):
                # 生成唯一文件名避免冲突
                ext = f.filename.rsplit('.', 1)[1].lower()
                case_folder = _case_attachment_dir(case_id, ext)
                os.makedirs(case_folder, exist_ok=True)
                saved_name = f'{uuid.uuid4().hex}.{ext}'
                file_path = os.path.join(case_folder, saved_name)
                f.save(file_path)

                file_size = os.path.getsize(file_path)
                file_type = ext.upper()

                case_file = CaseFile(
                    case_id=case_id,
                    original_name=f.filename,
                    saved_name=saved_name,
                    file_path=file_path,
                    file_size=file_size,
                    file_type=file_type
                )
                db.session.add(case_file)
                saved_files.append(case_file)

        add_log(user_id, case_id, 'create', f'上传案例《{title}》')
        db.session.commit()

        return jsonify({'ok': True, 'case': case.to_dict(), 'uploadedFiles': len(saved_files)}), 201
    except Exception as e:
        db.session.rollback()
        import traceback
        error_trace = traceback.format_exc()
        print(f'[案例上传错误] {str(e)}')
        print(error_trace)
        return jsonify({'ok': False, 'msg': f'服务器内部错误: {str(e)}'}), 500


@cases_bp.route('/import-document', methods=['POST'])
@jwt_required()
def import_document():
    """导入 Word/PDF 文档，提取带格式的 HTML 内容"""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'msg': '未上传文件'}), 400
    
    file = request.files['file']
    if not file.filename:
        return jsonify({'ok': False, 'msg': '未选择文件'}), 400
    
    if not allowed_import_file(file.filename):
        return jsonify({'ok': False, 'msg': '仅支持 PDF、Word (.doc/.docx) 格式'}), 400
    
    try:
        # 保存到临时文件
        original_filename = file.filename
        ext = original_filename.rsplit('.', 1)[-1].lower()
        
        with tempfile.NamedTemporaryFile(delete=False, suffix=f'.{ext}') as tmp:
            file.save(tmp.name)
            tmp_path = tmp.name
        
        try:
            # 提取带格式的 HTML 内容
            content = extract_text_from_document(tmp_path, original_filename)
            
            if not content or content.startswith('[不支持') or content.startswith('[PDF') or content.startswith('[Word') or content.startswith('[.doc'):
                return jsonify({
                    'ok': False, 
                    'msg': f'文档解析失败，无法提取内容。请确保文档不是扫描件或图片型 PDF。',
                    'originalFilename': original_filename
                }), 400
            
            # 判断内容格式类型
            is_html = content.startswith('<') and ('<' in content.split('>')[0] if '>' in content else False)
            if ext == 'pdf':
                is_html = True  # PDF 提取的内容也是 HTML 格式
            
            return jsonify({
                'ok': True,
                'content': content,
                'filename': original_filename,
                'ext': ext,
                'format': 'html' if is_html else 'text',
                'charCount': len(content)
            })
        finally:
            # 删除临时文件
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
                
    except Exception as e:
        return jsonify({'ok': False, 'msg': f'导入失败: {str(e)}'}), 500


@cases_bp.route('/<case_id>', methods=['PUT'])
@jwt_required()
def update_case(case_id):
    """编辑案例"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    # 权限校验：管理员可编辑所有，普通用户只能编辑自己的
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)
    if not (current_user and current_user.role == 'admin') and case.uploader_id != user_id:
        return jsonify({'ok': False, 'msg': '无权编辑此案例'}), 403

    type_name_map = {
        'criminal': '刑事案件', 'civil': '民事案件',
        'administrative': '行政案件', 'traffic': '交通事故',
        'cyber': '网络安全', 'drug': '毒品案件',
        'economic': '经济犯罪', 'other': '其他'
    }

    saved_files_count = 0
    
    # 支持 JSON 和 FormData 两种格式
    if request.content_type and 'multipart/form-data' in request.content_type:
        # FormData 格式（支持文件上传）
        title = request.form.get('title')
        type_val = request.form.get('type')
        location = request.form.get('location')
        date = request.form.get('date')
        description = request.form.get('description')
        keywords = request.form.get('keywords')
        content = request.form.get('content')
        
        if title:
            case.title = title
        if type_val:
            case.type = type_val
            case.type_name = type_name_map.get(type_val, type_val)
        if location is not None:
            case.location = location
        if date is not None:
            case.date = date
        if description is not None:
            case.description = description
        if keywords is not None:
            case.keywords = keywords
        if content is not None:
            case.content = content
        
        # 处理文件上传
        uploaded_files = request.files.getlist('files')
        if uploaded_files and uploaded_files[0]:
            for f in uploaded_files:
                if f and f.filename and allowed_file(f.filename):
                    ext = f.filename.rsplit('.', 1)[1].lower()
                    case_folder = _case_attachment_dir(case_id, ext)
                    os.makedirs(case_folder, exist_ok=True)
                    saved_name = f'{uuid.uuid4().hex}.{ext}'
                    file_path = os.path.join(case_folder, saved_name)
                    f.save(file_path)
                    
                    file_size = os.path.getsize(file_path)
                    file_type = ext.upper()
                    
                    case_file = CaseFile(
                        case_id=case_id,
                        original_name=f.filename,
                        saved_name=saved_name,
                        file_path=file_path,
                        file_size=file_size,
                        file_type=file_type
                    )
                    db.session.add(case_file)
                    saved_files_count += 1
    else:
        # JSON 格式
        data = request.get_json()
        if not data:
            return jsonify({'ok': False, 'msg': '请求数据无效'}), 400
            
        if 'title' in data:
            case.title = data['title']
        if 'type' in data:
            case.type = data['type']
            case.type_name = type_name_map.get(data['type'], data['type'])
        if 'location' in data:
            case.location = data['location']
        if 'date' in data:
            case.date = data['date']
        if 'description' in data:
            case.description = data['description']
        if 'keywords' in data:
            case.keywords = data['keywords']
        if 'content' in data:
            case.content = data['content']

    add_log(user_id, case_id, 'edit', f'编辑案例《{case.title}》' + (f'，新增{saved_files_count}个附件' if saved_files_count else ''))
    db.session.commit()
    return jsonify({'ok': True, 'case': case.to_dict(), 'uploadedFiles': saved_files_count})


@cases_bp.route('/<case_id>', methods=['DELETE'])
@jwt_required()
def delete_case(case_id):
    """删除案例（同时删除关联文件）"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    # 权限校验：管理员可删除所有，普通用户只能删除自己的
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)
    if not (current_user and current_user.role == 'admin') and case.uploader_id != user_id:
        return jsonify({'ok': False, 'msg': '无权删除此案例'}), 403

    # 删除关联文件
    import shutil
    case_dirs = {
        os.path.join(current_app.config['UPLOAD_FOLDER'], case_id),
        _case_image_dir(case_id),
    }
    for case_folder in case_dirs:
        if os.path.isdir(case_folder):
            shutil.rmtree(case_folder)

    user_id = int(get_jwt_identity())
    add_log(user_id, case_id, 'delete', f'删除案例《{case.title}》')
    db.session.delete(case)
    db.session.commit()
    return jsonify({'ok': True, 'msg': '案例已删除'})


@cases_bp.route('/<case_id>/approve', methods=['POST'])
@jwt_required()
def approve_case(case_id):
    """审核通过案例 — 将脱敏数据覆盖原数据并更新标题和地点"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    data = request.get_json() or {}

    # 用脱敏后的内容覆盖原数据
    if data.get('content'):
        case.content = data['content']
    if data.get('description'):
        case.description = data['description']
    if data.get('title'):
        case.title = data['title']
    if data.get('location'):
        case.location = data['location']

    # 文本附件脱敏：用脱敏后的文件替换原文件
    attachment_results = data.get('attachmentResults', [])
    for ar in attachment_results:
        cf = CaseFile.query.filter_by(case_id=case_id, id=ar.get('fileId')).first()
        if cf and ar.get('desensitizedPath') and os.path.exists(ar['desensitizedPath']):
            # 替换文件路径，保留原文件名
            old_path = cf.file_path
            cf.file_path = ar['desensitizedPath']
            # 更新文件类型（PDF 脱敏后变为 TXT）
            new_ext = os.path.splitext(ar['desensitizedPath'])[1].lstrip('.').upper()
            if new_ext and new_ext != cf.file_type:
                cf.file_type = new_ext
                # 更新 original_name 扩展名
                if cf.original_name and not cf.original_name.lower().endswith(f'.{new_ext.lower()}'):
                    name_base = os.path.splitext(cf.original_name)[0]
                    cf.original_name = f'{name_base}_脱敏.{new_ext.lower()}'
            cf.file_size = os.path.getsize(ar['desensitizedPath'])

    # 图像附件脱敏：用脱敏后的图像替换原图像
    image_results = data.get('imageResults', [])
    
    print(f'\n[后端入库] 案例 {case_id} 接收到 {len(image_results)} 张图片')
    for idx, ir in enumerate(image_results):
        print(f'  [{idx + 1}] fileId: {ir.get("fileId")}, path: {ir.get("desensitizedPath")}')
    
    # 图片结果只替换图片附件；文档附件可能刚被 attachmentResults 切到脱敏副本，不能被误删。
    if image_results:
        image_result_paths = {
            os.path.abspath(ir.get('desensitizedPath'))
            for ir in image_results
            if ir.get('desensitizedPath')
        }
        original_images = _image_attachment_files(CaseFile.query.filter_by(case_id=case_id).all())
        for orig_img in original_images:
            old_image_path = os.path.abspath(orig_img.file_path)
            # 删除旧图片物理文件，但避免误删本次提交的最终脱敏图片。
            if old_image_path not in image_result_paths and os.path.exists(orig_img.file_path):
                try:
                    os.remove(orig_img.file_path)
                except Exception as e:
                    print(f'删除原图失败: {e}')
            db.session.delete(orig_img)
        db.session.flush()  # 立即执行删除操作
    
    # 然后添加新的脱敏图片记录
    for idx, ir in enumerate(image_results):
        print(f'\n[后端入库] 处理第 {idx + 1} 张图片:')
        print(f'  - fileId: {ir.get("fileId")}')
        print(f'  - desensitizedPath: {ir.get("desensitizedPath")}')
        print(f'  - originalName: {ir.get("originalName")}')
        
        desens_path = ir.get('desensitizedPath')
        if desens_path:
            path_exists = os.path.exists(desens_path)
            print(f'  - 文件是否存在: {path_exists}')
            
            if path_exists:
                saved_name = os.path.basename(desens_path)
                file_size = os.path.getsize(desens_path)
                print(f'  - saved_name: {saved_name}')
                print(f'  - file_size: {file_size} bytes')
                
                new_cf = CaseFile(
                    case_id=case_id,
                    original_name=ir.get('originalName', '脱敏图片.png'),
                    saved_name=saved_name,
                    file_path=desens_path,
                    file_type='PNG',
                    file_size=file_size
                )
                db.session.add(new_cf)
                print(f'  - ✅ 已添加到数据库')
            else:
                print(f'  - ❌ 文件不存在，跳过')
        else:
            print(f'  - ❌ desensitizedPath 为空，跳过')

    case.status = 'approved'
    case.is_desensitized = True
    user_id = int(get_jwt_identity())
    add_log(user_id, case_id, 'approve', f'审核入库案例《{case.title}》')

    # 给发布人发送入库通知
    if case.uploader_id:
        current_user = User.query.get(user_id)
        msg = Message(
            sender_id=user_id,
            receiver_id=case.uploader_id,
            case_id=case_id,
            case_title=case.title,
            msg_type='approve',
            title='案例入库通知',
            content=f'{current_user.name if current_user else "管理员"}审核入库了您上传的案例《{case.title}》。',
        )
        db.session.add(msg)

    db.session.commit()
    
    # 验证：查询并打印该案例下的所有文件
    saved_files = CaseFile.query.filter_by(case_id=case_id).all()
    print(f'\n[后端入库完成] 案例 {case_id} 下共有 {len(saved_files)} 个文件:')
    for idx, sf in enumerate(saved_files):
        print(f'  [{idx + 1}] id={sf.id}, original_name={sf.original_name}, saved_name={sf.saved_name}, file_type={sf.file_type}')
    
    return jsonify({'ok': True, 'msg': '案例已审核入库', 'case': case.to_dict()})


@cases_bp.route('/<case_id>/reject', methods=['POST'])
@jwt_required()
def reject_case(case_id):
    """驳回案例"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    case.status = 'rejected'
    user_id = int(get_jwt_identity())
    add_log(user_id, case_id, 'reject', f'驳回案例《{case.title}》')

    # 给发布人发送站内消息
    if case.uploader_id:
        current_user = User.query.get(user_id)
        msg = Message(
            sender_id=user_id,
            receiver_id=case.uploader_id,
            case_id=case_id,
            case_title=case.title,
            msg_type='reject',
            title='案例驳回通知',
            content=f'{current_user.name if current_user else "管理员"}驳回了您上传的案例《{case.title}》，请修改后重新提交。',
        )
        db.session.add(msg)

    db.session.commit()
    return jsonify({'ok': True, 'msg': '案例已驳回'})


def _apply_text_desensitize(text, mask_name, mask_id, mask_phone, mask_address, mask_plate, mask_bank, name_map=None, replacements=None):
    """对文本执行脱敏替换，返回脱敏后的文本。name_map 和 replacements 用于跨文本保持一致性。"""
    if name_map is None:
        name_map = {}
    if replacements is None:
        replacements = []

    content = text
    # 占位符保护：每次替换后返回占位符，避免被后续正则二次匹配
    placeholders = {}
    ph_counter = 0

    def _ph(replacement):
        nonlocal ph_counter
        key = f"\x00MASK_{ph_counter}\x00"
        ph_counter += 1
        placeholders[key] = replacement
        return key

    if mask_name:
        surnames = '赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏窦章苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳丰鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅卞齐康伍余元卜顾孟平黄'
        surname_class = f'[{surnames}]'

        def _random_surname():
            return random.choice(surnames)

        def _get_replacement_name(original_name):
            """为原始姓名生成替换名，保持风格一致，限制最长3个字"""
            if original_name in name_map:
                return name_map[original_name]
            # 原始姓名包含"某"字，保持占位符风格，仅随机化姓氏
            if '某' in original_name:
                # 提取名字中非姓氏的部分
                given_part = original_name
                for s in surnames:
                    given_part = given_part.replace(s, '', 1) if given_part.startswith(s) else given_part
                if not given_part:
                    given_len = len(original_name) - 1 if len(original_name) > 1 else 1
                    given_len = min(given_len, 2)
                    given_part = '某' * given_len
                else:
                    # 限制占位符长度最多2个字（总长度最多3字）
                    if len(given_part) > 2:
                        given_part = given_part[:2]
                replacement = _random_surname() + given_part
            else:
                given_len = len(original_name) - 1 if len(original_name) > 1 else 1
                # 限制名字长度最多为3个字（given_len 最多2）
                given_len = min(given_len, 2)
                given = ''.join(random.choice('明华强伟芳娜秀英敏静丽刚磊洋勇艳杰娟涛超飞鹏辉红梅琳彬斌鑫波玲锋晨宇浩凯龙嘉志宁婷亮雅旭倩瑶昊翔睿') for _ in range(given_len))
                replacement = _random_surname() + given
            name_map[original_name] = replacement
            return replacement

        # 处理"姓名（化名）"模式，不对受害人/嫌疑人等前缀后的姓名做替换
        def replace_standalone_name(m):
            full_original = m.group(0)
            clean = re.sub(r'（化名）', '', full_original)
            replacement = _get_replacement_name(clean)
            new_text = full_original.replace(clean, replacement)
            replacements.append({'type': 'name', 'original': full_original, 'replacement': new_text})
            return _ph(new_text)
        content = re.sub(fr'{surname_class}[\u4e00-\u9fa5]{{1,3}}（化名）', replace_standalone_name, content)

    if mask_id:
        area_codes = ['110101', '310115', '440106', '330102', '510104', '420106', '500103', '610104']
        def replace_id(m):
            original = m.group(0)
            area = random.choice(area_codes)
            birth_year = random.randint(1960, 2002)
            birth_month = random.randint(1, 12)
            birth_day = random.randint(1, 28)
            birth_str = f'{birth_year}{birth_month:02d}{birth_day:02d}'
            seq = random.randint(10, 99)
            check = random.choice('0123456789X')
            replacement = f'{area}{birth_str}{seq}{check}'
            replacements.append({'type': 'id', 'original': original, 'replacement': replacement})
            return _ph(replacement)
        content = re.sub(r'\d{17}[\dXx]', replace_id, content)

    if mask_phone:
        prefixes = ['130', '131', '132', '133', '135', '136', '137', '138', '139',
                     '150', '151', '152', '155', '156', '157', '158', '159',
                     '180', '181', '182', '183', '185', '186', '187', '188', '189']
        def replace_phone(m):
            original = m.group(0)
            prefix = random.choice(prefixes)
            suffix = ''.join([str(random.randint(0, 9)) for _ in range(8)])
            replacement = prefix + suffix
            replacements.append({'type': 'phone', 'original': original, 'replacement': replacement})
            return _ph(replacement)
        content = re.sub(r'1[3-9]\d{9}', replace_phone, content)

    if mask_address:
        provinces = ['北京市', '上海市', '广东省广州市', '浙江省杭州市', '四川省成都市',
                      '湖北省武汉市', '江苏省南京市', '山东省济南市', '湖南省长沙市', '福建省福州市']
        districts = ['朝阳区', '海淀区', '浦东新区', '天河区', '西湖区', '锦江区',
                      '武昌区', '鼓楼区', '历下区', '岳麓区', '台江区']
        roads = ['中山路', '人民路', '建设路', '和平路', '解放路', '长安街', '文化路', '新华路']
        def replace_address(m):
            original = m.group(0)
            province = random.choice(provinces)
            district = random.choice(districts)
            road = random.choice(roads)
            number = random.randint(1, 200)
            replacement = f'{province}{district}{road}{number}号'
            replacements.append({'type': 'address', 'original': original, 'replacement': replacement})
            return _ph(replacement)
        content = re.sub(
            r'[\u4e00-\u9fa5]+(?:省|市|区|县)[\u4e00-\u9fa5]*?(?:街道|路|街|巷|弄|号)[\u4e00-\u9fa5\d]*号?',
            replace_address, content
        )
        content = re.sub(
            r'[\u4e00-\u9fa5]{2,5}(?:省|市)[\u4e00-\u9fa5]{2,5}(?:市|区|县)',
            replace_address, content
        )

    if mask_plate:
        plate_prefixes = ['京A', '京B', '沪A', '沪B', '粤A', '粤B', '浙A', '苏A', '川A', '鄂A', '津A', '渝A', '冀A', '豫A', '云A', '辽A', '黑A', '湘A', '皖A', '鲁A', '新A', '赣A', '桂A', '甘A', '晋A', '蒙A', '陕A', '吉A', '闽A', '贵A', '青A', '藏A', '宁A', '琼A']
        def replace_plate(m):
            original = m.group(0)
            prefix = random.choice(plate_prefixes)
            chars = ''.join([random.choice('ABCDEFGHJKLMNPQRSTUVWXYZ0123456789') for _ in range(5)])
            replacement = f'{prefix}·{chars}'
            replacements.append({'type': 'plate', 'original': original, 'replacement': replacement})
            return _ph(replacement)
        # 车牌正则：省份简称 + 字母 + 可选的点/空格 + 5-6位数字字母组合 + 可选的挂/学/警/港澳
        # 支持全角・(U+00B7)和半角·(U+2022)，以及各种空格
        content = re.sub(
            r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][\s・·]*[A-HJ-NP-Z0-9][\s・·]*[A-HJ-NP-Z0-9][\s・·]*[A-HJ-NP-Z0-9][\s・·]*[A-HJ-NP-Z0-9][\s・·]*[A-HJ-NP-Z0-9挂学警港澳]?',
            replace_plate, content
        )

    if mask_bank:
        bank_prefixes = ['6222', '6217', '6228', '6225', '6214', '6230', '6212']
        def replace_bank(m):
            original = m.group(0)
            prefix = random.choice(bank_prefixes)
            rest = ''.join([str(random.randint(0, 9)) for _ in range(len(original) - 4)])
            replacement = prefix + rest
            replacements.append({'type': 'bank', 'original': original, 'replacement': replacement})
            return _ph(replacement)
        content = re.sub(r'6[0-9]{3}\d{12,15}(?!\d)', replace_bank, content)

    # 最后还原所有占位符为实际替换值
    for key, val in placeholders.items():
        content = content.replace(key, val)

    return content


LLM_REPLACEMENT_TYPES = {
    'name': 'name',
    'id_card': 'id',
    'phone': 'phone',
    'address': 'address',
    'license_plate': 'plate',
}


def _enabled_desensitize_types(data):
    """根据前端勾选项生成 LLM 识别类型列表。"""
    enabled_types = []
    if data.get('maskName', True):
        enabled_types.append('name')
    if data.get('maskId', True):
        enabled_types.append('id_card')
    if data.get('maskPhone', True):
        enabled_types.append('phone')
    if data.get('maskAddress', True):
        enabled_types.append('address')
    if data.get('maskPlate', True):
        enabled_types.append('license_plate')
    return enabled_types


def build_desensitize_preview_payload(
    case,
    data,
    raw_entities,
    attachment_files=None,
    upload_folder=None,
    attachment_service=desensitize_case_attachments,
    known_replacements=None,
    seed=None,
):
    """构建自动脱敏预览响应，统一正文、附件文字和图片的替换映射。"""
    enabled_types = _enabled_desensitize_types(data or {})
    case_payload = build_case_payload(case, enabled_types)
    entities = filter_entities(raw_entities or [], case_payload) if enabled_types else []
    replacement_context = ReplacementContext(seed=seed)
    _seed_known_replacements(replacement_context, known_replacements)
    desensitized_fields = replacement_context.apply_entities_to_fields(case_payload['fields'], entities)

    attachment_results = []
    image_results = []
    attachment_errors = []

    if (data or {}).get('maskAttachment', True) and attachment_service and upload_folder:
        try:
            text_entity_provider = _build_attachment_text_entity_provider(case, enabled_types)
            non_image_files = _non_image_attachment_files(attachment_files or [])
            processed = attachment_service(
                getattr(case, 'id', ''),
                non_image_files,
                replacement_context,
                upload_folder,
                text_entity_provider=text_entity_provider,
            ) or {}
            attachment_results = processed.get('attachmentResults') or []
            # 主“自动脱敏”入口不处理图片附件；图片模糊和 ComfyUI 调用保留给独立图片处理入口。
            image_results = []
            attachment_errors = processed.get('errors') or []
        except Exception:
            # 契约要求附件失败不影响正文预览；错误返回给前端，不暴露内部堆栈和隐私原文。
            attachment_errors = [{'message': '附件脱敏失败'}]

    return {
        'ok': True,
        'engine': 'llm',
        'content': desensitized_fields.get('content', ''),
        'description': desensitized_fields.get('description', ''),
        'title': desensitized_fields.get('title', ''),
        'location': desensitized_fields.get('location', ''),
        'replacements': replacement_context.replacements,
        'attachmentResults': attachment_results,
        'imageResults': image_results,
        'attachmentErrors': attachment_errors,
        'msg': '脱敏处理完成',
    }


def build_attachment_desensitize_payload(
    case,
    data,
    attachment_files=None,
    upload_folder=None,
    known_replacements=None,
    attachment_service=desensitize_case_attachments,
    seed=None,
):
    """构建独立附件脱敏响应，复用正文阶段确认过的替换映射。"""
    replacement_context = ReplacementContext(seed=seed)
    _seed_known_replacements(replacement_context, known_replacements)

    attachment_results = []
    attachment_errors = []
    enabled_types = _enabled_desensitize_types(data or {})
    all_attachment_files = list(attachment_files or [])

    if (data or {}).get('maskAttachment', True) and attachment_service and upload_folder:
        try:
            text_entity_provider = _build_attachment_text_entity_provider(case, enabled_types)
            non_image_files = _non_image_attachment_files(all_attachment_files)
            if has_app_context():
                current_app.logger.info(
                    '附件脱敏开始: case_id=%s total_files=%s non_image_files=%s enabled_types=%s known_replacements=%s upload_folder=%s',
                    getattr(case, 'id', ''),
                    len(all_attachment_files),
                    len(non_image_files),
                    ','.join(enabled_types) if enabled_types else 'none',
                    len(known_replacements or []),
                    upload_folder,
                )
            processed = attachment_service(
                getattr(case, 'id', ''),
                non_image_files,
                replacement_context,
                upload_folder,
                text_entity_provider=text_entity_provider,
            ) or {}
            attachment_results = processed.get('attachmentResults') or []
            attachment_errors = processed.get('errors') or []
            if has_app_context():
                current_app.logger.info(
                    '附件脱敏完成: case_id=%s attachment_results=%s attachment_errors=%s replacements=%s',
                    getattr(case, 'id', ''),
                    len(attachment_results),
                    len(attachment_errors),
                    len(replacement_context.replacements),
                )
        except Exception:
            if has_app_context():
                current_app.logger.exception(
                    '附件脱敏异常: case_id=%s total_files=%s enabled_types=%s known_replacements=%s',
                    getattr(case, 'id', ''),
                    len(all_attachment_files),
                    ','.join(enabled_types) if enabled_types else 'none',
                    len(known_replacements or []),
                )
            # 独立附件接口失败时，同样只返回稳定错误信息，不暴露内部实现细节。
            attachment_errors = [{'message': '附件脱敏失败'}]

    return {
        'ok': True,
        'attachmentResults': attachment_results,
        'attachmentErrors': attachment_errors,
        'replacements': replacement_context.replacements,
        'msg': '附件脱敏处理完成',
    }


def _non_image_attachment_files(attachment_files):
    return [
        file_obj for file_obj in attachment_files
        if _attachment_file_ext(file_obj) not in IMAGE_ATTACHMENT_EXTENSIONS
    ]


def _image_attachment_files(attachment_files):
    return [
        file_obj for file_obj in attachment_files
        if _attachment_file_ext(file_obj) in IMAGE_ATTACHMENT_EXTENSIONS
    ]


def _attachment_file_ext(file_obj):
    file_type = (getattr(file_obj, 'file_type', '') or '').lower().lstrip('.')
    if file_type:
        return file_type
    name = getattr(file_obj, 'original_name', '') or getattr(file_obj, 'file_path', '')
    return os.path.splitext(name)[1].lower().lstrip('.')


def _seed_known_replacements(context, known_replacements):
    """把前端已有替换映射注入当前预览上下文，用于保持图片车牌替换一致。"""
    for item in known_replacements or []:
        if not isinstance(item, dict):
            continue
        original = item.get('original')
        replacement = item.get('replacement')
        entity_type = item.get('type')
        if not original or not replacement or not entity_type:
            continue
        normalized_type = context.normalize_type(entity_type)
        context._replacement_map[(normalized_type, original)] = replacement


def _valid_known_replacements(known_replacements):
    return [
        item for item in (known_replacements or [])
        if isinstance(item, dict) and item.get('original') and item.get('replacement')
    ]


def _resolve_desensitized_file_path(upload_folder, case_id, relative_name):
    normalized = (relative_name or '').replace('\\', '/').strip('/')
    if not normalized:
        return ''
    parts = [part for part in normalized.split('/') if part not in {'', '.'}]
    if not parts or any(part == '..' for part in parts):
        return ''

    roots = [
        os.path.join(upload_folder, '_desensitized_images', str(case_id)),
        os.path.join(upload_folder, '_desensitized_attachments', str(case_id)),
    ]
    for root in roots:
        candidate = _safe_join_under(root, parts)
        if candidate and os.path.exists(candidate):
            return candidate
    return ''


def _safe_join_under(root, parts):
    root_abs = os.path.abspath(root)
    candidate = os.path.abspath(os.path.join(root_abs, *parts))
    try:
        if os.path.commonpath([root_abs, candidate]) != root_abs:
            return ''
    except ValueError:
        return ''
    return candidate


def _single_image_analysis_context(file_obj, known_replacements):
    return {
        'case_id': getattr(file_obj, 'case_id', '') or '',
        'file_id': getattr(file_obj, 'id', '') or '',
        'file_name': getattr(file_obj, 'original_name', '') or os.path.basename(getattr(file_obj, 'file_path', '') or ''),
        'known_replacements': _valid_known_replacements(known_replacements),
    }


def _candidate_replacement_output_type(candidate_type):
    mapping = {
        'license_plate': 'plate',
        'plate': 'plate',
        'id_card_number': 'id',
        'id_card': 'id',
        'id': 'id',
        'phone': 'phone',
        'name': 'name',
        'address': 'address',
    }
    return mapping.get(candidate_type, candidate_type)


def _normalize_single_image_match_text(text):
    value = (text or '').strip().lower()
    if not value:
        return ''
    # Ignore common separators so OCR results like "浙A 12345" can match "浙A12345".
    return re.sub(r'[\s\-_.·,，:：;；/\\|()\[\]（）【】<>《》"“”\'`]+', '', value)


def _single_image_match_score(expected_type, original_text, candidate_text):
    original = (original_text or '').strip()
    candidate = (candidate_text or '').strip()
    if not original or not candidate:
        return 0.0
    if original == candidate:
        return 100.0

    normalized_original = _normalize_single_image_match_text(original)
    normalized_candidate = _normalize_single_image_match_text(candidate)
    if not normalized_original or not normalized_candidate:
        return 0.0
    if normalized_original == normalized_candidate:
        return 95.0

    similarity = SequenceMatcher(None, normalized_original, normalized_candidate).ratio()

    # Structured fields tolerate stronger fuzzy matching because OCR often misses separators or a trailing char.
    if expected_type in {'plate', 'id', 'phone'}:
        if len(normalized_original) >= 6 and len(normalized_candidate) >= 6 and similarity >= 0.78:
            return 70.0 + similarity
        return 0.0

    # Names and addresses allow containment-based fuzzy matching when OCR captures a longer phrase.
    shorter_len = min(len(normalized_original), len(normalized_candidate))
    if shorter_len >= 2 and (
        normalized_original in normalized_candidate or normalized_candidate in normalized_original
    ):
        if expected_type == 'name':
            return 80.0
        if expected_type == 'address' and shorter_len >= 4:
            return 75.0

    if expected_type in {'name', 'address'} and similarity >= 0.86:
        return 65.0 + similarity

    return 0.0


def _match_known_replacements_for_single_image(analysis, known_replacements, max_items=2):
    valid_items = _valid_known_replacements(known_replacements)
    if not valid_items:
        return []

    prioritized_targets = []
    priority_map = {item: idx for idx, item in enumerate(SINGLE_IMAGE_REPLACEMENT_PRIORITY)}
    for target in analysis.get('sensitive_targets') or []:
        if not isinstance(target, dict):
            continue
        text = (target.get('text') or '').strip()
        if not text:
            continue
        prioritized_targets.append(target)

    prioritized_targets.sort(key=lambda item: priority_map.get(item.get('type'), len(priority_map)))

    matched = []
    seen = set()
    for target in prioritized_targets:
        expected_type = _candidate_replacement_output_type(target.get('type'))
        original_text = (target.get('text') or '').strip()
        best_item = None
        best_score = 0.0
        for item in valid_items:
            item_type = _candidate_replacement_output_type(item.get('type'))
            key = (item_type, item.get('original'))
            if key in seen:
                continue
            if item_type != expected_type:
                continue
            score = _single_image_match_score(expected_type, item.get('original'), original_text)
            if score <= best_score:
                continue
            best_score = score
            best_item = item
        if best_item is not None:
            matched.append(best_item)
            seen.add((_candidate_replacement_output_type(best_item.get('type')), best_item.get('original')))
        if len(matched) >= max_items:
            break
    return matched


def _analyze_single_image_for_ai_generate(file_obj, known_replacements, image_analyzer=None):
    raw_analysis = image_analyzer(file_obj) if image_analyzer is not None else call_image_analysis(
        file_obj.file_path,
        _single_image_analysis_context(file_obj, known_replacements),
    )
    analysis = normalize_image_analysis(raw_analysis)
    matched_replacements = _match_known_replacements_for_single_image(analysis, known_replacements)
    return analysis, matched_replacements


def build_consistent_image_prompt(known_replacements):
    """把正文脱敏映射写入 ComfyUI prompt，保持图片生成结果与上文一致。"""
    valid_items = _valid_known_replacements(known_replacements)
    if not valid_items:
        return (
            "请对输入图片进行证据脱敏 AI 编辑。"
            "保持主体、背景、光照、透视和图片风格自然一致；"
            "如发现车牌、身份证号、手机号、姓名、地址等敏感内容，请进行自然替换或遮挡。"
        )

    type_labels = {
        'name': '姓名',
        'id': '身份证号',
        'id_card': '身份证号',
        'phone': '手机号',
        'address': '地址',
        'plate': '车牌',
        'license_plate': '车牌',
    }
    lines = []
    for item in valid_items:
        label = type_labels.get(item.get('type'), item.get('type') or '敏感内容')
        lines.append(f"- {label}: 将“{item.get('original')}”替换为“{item.get('replacement')}”")

    return (
        "请对输入图片进行证据脱敏 AI 编辑，必须与上文已经完成的文本脱敏结果保持一致。"
        "如果图片中出现下列原文，请替换为对应虚拟值：\n"
        + "\n".join(lines)
        + "\n保持主体、背景、光照、透视和图片风格自然一致；不要额外生成真实身份信息。"
    )


def build_single_ai_generate_payload(file_obj, upload_folder, known_replacements=None, comfyui_func=None, image_analyzer=None):
    """调用 ComfyUI 生成单张脱敏图，不触发整案文本脱敏，不覆盖原始附件。"""
    if _attachment_file_ext(file_obj) not in IMAGE_ATTACHMENT_EXTENSIONS:
        raise ValueError('文件不是图片附件')

    analysis, matched_replacements = _analyze_single_image_for_ai_generate(
        file_obj,
        known_replacements,
        image_analyzer=image_analyzer,
    )
    targets = analysis.get('sensitive_targets') or []
    if not matched_replacements:
        if any((target.get('type') == 'face' or target.get('action') == 'local_blur') for target in targets):
            raise ValueError('当前图片更适合模糊处理，未执行 AI 生成')
        raise ValueError('图片和原案件内容不符，请检查')

    config = ComfyUIConfig.from_env()
    case_id = str(getattr(file_obj, 'case_id', '') or '')
    base_name = os.path.splitext(os.path.basename(file_obj.file_path))[0]
    save_path = "/".join(
        part.strip("/")
        for part in (config.save_subdir, case_id, f"{base_name}_ai.png")
        if part
    )
    prompt = build_consistent_image_prompt(matched_replacements)
    resolved_base_image_path = resolve_base_image_path(file_obj.file_path, config)
    if has_app_context():
        current_app.logger.info(
            '[AI生成] 准备调用 ComfyUI file_id=%s case_id=%s original_path=%s base_image_path=%s save_path=%s grpc_target=%s shared_upload_root=%s replacements=%s image_type=%s matched_replacements=%s',
            getattr(file_obj, 'id', ''),
            case_id,
            file_obj.file_path,
            resolved_base_image_path,
            save_path,
            config.target,
            config.shared_upload_root,
            len(_valid_known_replacements(known_replacements)),
            analysis.get('image_type', ''),
            len(matched_replacements),
        )
    if comfyui_func is not None:
        comfy_result = comfyui_func(prompt, file_obj.file_path, save_path)
    else:
        comfy_result = run_edit_flow(prompt, file_obj.file_path, save_path, config=config)

    result = {
        'fileId': int(file_obj.id),
        'originalName': file_obj.original_name,
        'originalPath': file_obj.file_path,
        'desensitizedPath': comfy_result.get('outputPath') or comfy_result.get('filename') or '',
        'desensitizedUrl': comfy_result.get('outputUrl') or '',
        'desensitizedRelativePath': comfy_result.get('outputRelativePath') or '',
        'regionsCount': 1,
        'detectedRegions': [{'type': 'ai_generated', 'action': 'comfyui_edit'}],
        'processMethod': 'comfyui_edit',
        'fallbackUsed': False,
        'analysis': {
            'knownReplacementsCount': len(_valid_known_replacements(known_replacements)),
            'imageType': analysis.get('image_type', ''),
            'requiresComfyUI': bool(analysis.get('requires_comfyui')),
            'matchedReplacements': matched_replacements,
            'matchedReplacementsCount': len(matched_replacements),
            'unmatchedCandidates': [
                target for target in targets
                if not any(
                    _candidate_replacement_output_type(item.get('type')) == _candidate_replacement_output_type(target.get('type'))
                    and (item.get('original') or '').strip() == (target.get('text') or '').strip()
                    for item in matched_replacements
                )
            ],
        },
    }

    return {'ok': True, 'result': result, 'msg': 'AI 生成完成'}


def resolve_comfy_image_file_path(filename, roots):
    """在允许的 ComfyUI 输出根目录中安全解析图片路径。"""
    safe_filename = (filename or '').strip().lstrip('/\\')
    for root in roots or []:
        if not root:
            continue
        root_path = os.path.abspath(root)
        file_path = os.path.abspath(os.path.join(root_path, safe_filename))
        try:
            if os.path.commonpath([root_path, file_path]) != root_path:
                continue
        except ValueError:
            continue
        if os.path.exists(file_path):
            return file_path
    return ''


def _build_attachment_text_entity_provider(case, enabled_types):
    """为附件文字构造 LLM 识别函数，并把 content 字段结果映射回附件字段。"""
    def provider(file_obj, text, field):
        if not enabled_types or not text:
            return []
        payload = {
            'case_id': getattr(case, 'id', ''),
            'enabled_types': enabled_types,
            'case_detail': {
                'type': getattr(case, 'type', ''),
                'type_name': getattr(case, 'type_name', ''),
                'date': getattr(case, 'date', ''),
            },
            'fields': {
                'title': '',
                'location': '',
                'description': '',
                'content': text,
            },
        }
        raw_entities = call_llm_entities(payload)
        entities = filter_entities(raw_entities, payload)
        for entity in entities:
            entity['field'] = field
        return entities
    return provider


def _generate_llm_replacement(entity_type, original, replacement_map):
    """根据 LLM 识别出的原文生成虚拟替换值；同一原文在同一案例内保持一致。"""
    key = (entity_type, original)
    if key in replacement_map:
        return replacement_map[key]

    if entity_type == 'name':
        surnames = '赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏窦章苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳丰鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅卞齐康伍余元卜顾孟平黄'
        if '某' in original:
            given = '某' * max(1, min(len(original) - 1, 2))
        else:
            given_len = max(1, min(len(original) - 1, 2))
            given = ''.join(random.choice('明华强伟芳娜秀英敏静丽刚磊洋勇艳杰娟涛超飞鹏辉红梅琳彬斌鑫波玲锋晨宇浩凯龙嘉志宁婷亮雅旭倩瑶昊翔睿') for _ in range(given_len))
        replacement = random.choice(surnames) + given
    elif entity_type == 'id_card':
        area = random.choice(['110101', '310115', '440106', '330102', '510104', '420106', '500103', '610104'])
        birth = f'{random.randint(1960, 2002)}{random.randint(1, 12):02d}{random.randint(1, 28):02d}'
        seq = random.randint(100, 999)
        check = random.choice('0123456789X')
        replacement = f'{area}{birth}{seq}{check}'
    elif entity_type == 'phone':
        prefix = random.choice(['130', '131', '132', '133', '135', '136', '137', '138', '139', '150', '151', '152', '155', '156', '157', '158', '159', '180', '181', '182', '183', '185', '186', '187', '188', '189'])
        replacement = prefix + ''.join(str(random.randint(0, 9)) for _ in range(8))
    elif entity_type == 'address':
        replacement = (
            random.choice(['北京市', '上海市', '广东省广州市', '浙江省杭州市', '四川省成都市', '湖北省武汉市', '江苏省南京市'])
            + random.choice(['朝阳区', '海淀区', '浦东新区', '天河区', '西湖区', '锦江区', '武昌区'])
            + random.choice(['中山路', '人民路', '建设路', '和平路', '解放路', '文化路'])
            + f'{random.randint(1, 200)}号'
        )
    elif entity_type == 'license_plate':
        prefix = random.choice(['京A', '京B', '沪A', '粤A', '浙A', '苏A', '川A', '鄂A', '鲁A'])
        chars = ''.join(random.choice('ABCDEFGHJKLMNPQRSTUVWXYZ0123456789') for _ in range(5))
        replacement = f'{prefix}·{chars}'
    else:
        replacement = original

    replacement_map[key] = replacement
    return replacement


def _apply_llm_entities_to_fields(fields, entities):
    """将 LLM 返回的敏感实体替换为后端生成的虚拟值，不让模型直接改写正文。"""
    result = dict(fields)
    replacements = []
    replacement_map = {}

    for entity in entities:
        entity_type = entity.get('type')
        field = entity.get('field')
        original = entity.get('text')
        if field not in result or not original:
            continue

        current = result.get(field) or ''
        hit_count = current.count(original)
        if hit_count <= 0:
            continue

        replacement = _generate_llm_replacement(entity_type, original, replacement_map)
        result[field] = current.replace(original, replacement)
        replacements.append({
            'type': LLM_REPLACEMENT_TYPES.get(entity_type, entity_type),
            'original': original,
            'replacement': replacement,
            'field': field,
            'count': hit_count,
        })

    return result, replacements


def _desensitize_file(file_path, file_type, mask_opts, name_map, replacements):
    """提取附件文本并脱敏，返回 (新文件路径, 附件替换数) 或 (None, 0)。"""
    text = None
    ext = (file_type or '').lower()

    try:
        if ext in ('txt',):
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                text = f.read()
        elif ext in ('doc', 'docx'):
            from docx import Document
            doc = Document(file_path)
            text = '\n'.join(p.text for p in doc.paragraphs if p.text.strip())
        elif ext in ('pdf',):
            import pdfplumber
            with pdfplumber.open(file_path) as pdf:
                pages_text = []
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        pages_text.append(page_text)
                text = '\n'.join(pages_text)
    except Exception as e:
        print(f'[附件脱敏] 读取 {file_path} 失败: {e}')
        return None, 0

    if not text or not text.strip():
        return None, 0

    before_count = len(replacements)
    _apply_text_desensitize(
        text,
        mask_opts['mask_name'], mask_opts['mask_id'], mask_opts['mask_phone'],
        mask_opts['mask_address'], mask_opts['mask_plate'], mask_opts['mask_bank'],
        name_map, replacements
    )
    file_replace_count = len(replacements) - before_count

    if file_replace_count == 0:
        return None, 0

    # 用 replacements 中的映射对附件文本做替换
    desensitized_text = text
    for r in replacements[before_count:]:
        if r['original'] in desensitized_text:
            desensitized_text = desensitized_text.replace(r['original'], r['replacement'], 1)

    # 生成脱敏后的新文件
    upload_folder = current_app.config['UPLOAD_FOLDER']
    desensitized_dir = os.path.join(upload_folder, '_desensitized')
    os.makedirs(desensitized_dir, exist_ok=True)

    base = os.path.splitext(os.path.basename(file_path))[0]

    try:
        if ext in ('txt',):
            new_path = os.path.join(desensitized_dir, f'{uuid.uuid4().hex}_{base}_desensitized.txt')
            with open(new_path, 'w', encoding='utf-8') as f:
                f.write(desensitized_text)
        elif ext in ('doc', 'docx'):
            new_path = os.path.join(desensitized_dir, f'{uuid.uuid4().hex}_{base}_desensitized.{ext}')
            from docx import Document
            doc = Document(file_path)
            for r in replacements[before_count:]:
                for para in doc.paragraphs:
                    if r['original'] in para.text:
                        for run in para.runs:
                            if r['original'] in run.text:
                                run.text = run.text.replace(r['original'], r['replacement'])
            doc.save(new_path)
        elif ext in ('pdf',):
            # PDF 无法原地替换文本，生成纯文本文件
            new_path = os.path.join(desensitized_dir, f'{uuid.uuid4().hex}_{base}_desensitized.txt')
            with open(new_path, 'w', encoding='utf-8') as f:
                f.write(desensitized_text)
    except Exception as e:
        print(f'[附件脱敏] 写入脱敏文件失败: {e}')
        return None, 0

    return new_path, file_replace_count


@cases_bp.route('/parse-file-content', methods=['POST'])
@jwt_required()
def parse_file_content():
    """解析上传文件的内容并返回文本（用于案例上传时的自动填充）"""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'msg': '未找到文件'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'ok': False, 'msg': '文件名为空'}), 400

    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
    content = ''

    try:
        if ext in ('txt', 'md'):
            content = file.stream.read().decode('utf-8', errors='ignore')
        elif ext in ('docx',):
            from docx import Document
            # 将文件流保存到临时位置或直接读取
            doc = Document(file.stream)
            content = '\n'.join(p.text for p in doc.paragraphs if p.text.strip())
        elif ext in ('pdf',):
            import fitz  # PyMuPDF
            doc = fitz.open(stream=file.stream.read(), filetype="pdf")
            text_list = []
            for page in doc:
                text_list.append(page.get_text())
            content = '\n'.join(text_list)
            doc.close()
        else:
            return jsonify({'ok': False, 'msg': f'不支持的文件格式: .{ext}'}), 400

        return jsonify({'ok': True, 'content': content, 'filename': file.filename})
    except Exception as e:
        print(f'[文件解析] 失败: {e}')
        return jsonify({'ok': False, 'msg': f'文件解析失败: {str(e)}'}), 500


@cases_bp.route('/<case_id>/desensitize', methods=['POST'])
@jwt_required()
def desensitize_case(case_id):
    """对案例内容进行智能脱敏处理 — 先由本地 vLLM 识别，再用后端虚拟数据替换。"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    data = request.get_json() or {}
    enabled_types = _enabled_desensitize_types(data)

    case_payload = build_case_payload(case, enabled_types)
    raw_entities = []

    if enabled_types:
        try:
            raw_entities = call_llm_entities(case_payload)
        except LLMConfigError as e:
            return jsonify({'ok': False, 'msg': str(e)}), 500
        except LLMServiceError as e:
            return jsonify({'ok': False, 'msg': str(e)}), 503
        except LLMResponseError as e:
            return jsonify({'ok': False, 'msg': str(e)}), 502

    preview_data = dict(data)
    # 主“自动脱敏”只处理正文，附件改为独立入口，避免附件异常拖垮正文预览。
    preview_data['maskAttachment'] = False
    payload = build_desensitize_preview_payload(
        case,
        preview_data,
        raw_entities,
        attachment_files=CaseFile.query.filter_by(case_id=case_id).all(),
        upload_folder=current_app.config['UPLOAD_FOLDER'],
        known_replacements=data.get('knownReplacements') or [],
    )

    # 不立即保存，只返回预览结果；等确认入库时再保存
    return jsonify(payload)


@cases_bp.route('/<case_id>/desensitize-attachments', methods=['POST'])
@jwt_required()
def desensitize_case_attachments_preview(case_id):
    """独立处理附件脱敏，复用正文阶段确认过的替换映射。"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    data = request.get_json() or {}
    case_files = CaseFile.query.filter_by(case_id=case_id).all()
    current_app.logger.info(
        '收到附件脱敏请求: case_id=%s mask_attachment=%s known_replacements=%s total_case_files=%s',
        case_id,
        data.get('maskAttachment', True),
        len(data.get('knownReplacements') or []),
        len(case_files),
    )
    payload = build_attachment_desensitize_payload(
        case,
        data,
        attachment_files=case_files,
        upload_folder=current_app.config['UPLOAD_FOLDER'],
        known_replacements=data.get('knownReplacements') or [],
    )
    current_app.logger.info(
        '附件脱敏请求返回: case_id=%s ok=%s attachment_results=%s attachment_errors=%s replacements=%s',
        case_id,
        payload.get('ok'),
        len(payload.get('attachmentResults') or []),
        len(payload.get('attachmentErrors') or []),
        len(payload.get('replacements') or []),
    )
    return jsonify(payload)

@cases_bp.route('/upload-desensitized-image', methods=['POST'])
@jwt_required()
def upload_desensitized_image():
    """上传脱敏后的图片（用于入库前保存）"""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'message': 'No file part'}), 400
    
    file = request.files['file']
    case_id = request.form.get('caseId')
    
    if not case_id:
        return jsonify({'ok': False, 'message': 'Case ID is required'}), 400
    
    if file.filename == '':
        return jsonify({'ok': False, 'message': 'No selected file'}), 400
    
    # 查找案例以获取文件夹路径
    case = Case.query.filter_by(id=case_id).first()
    if not case:
        return jsonify({'ok': False, 'message': 'Case not found'}), 404
    
    # 创建案例专属文件夹
    upload_folder = _case_image_dir(case.id)
    os.makedirs(upload_folder, exist_ok=True)
    
    # 生成唯一文件名
    ext = '.png'
    filename = f"desensitized_{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(upload_folder, filename)
    
    # 保存图片
    file.save(filepath)
    
    # 返回相对路径（供数据库存储）
    rel_path = os.path.relpath(filepath, current_app.config['UPLOAD_FOLDER'])
    
    return jsonify({
        'ok': True,
        'fileId': filename,
        'path': filepath,  # 绝对路径，用于数据库存储
        'url': '/uploads/' + rel_path.replace(os.sep, '/')  # 访问 URL
    })


@cases_bp.route('/files/<int:file_id>/desensitize', methods=['POST'])
@jwt_required()
def desensitize_single_file(file_id):
    """对单个图像文件进行脱敏处理"""
    cf = CaseFile.query.get(file_id)
    if not cf:
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404
    
    if not os.path.exists(cf.file_path):
        return jsonify({'ok': False, 'msg': '物理文件已丢失'}), 404

    try:
        from image_desensitizer import ImageDesensitizer
        
        upload_folder = current_app.config['UPLOAD_FOLDER']
        case_id = str(cf.case_id)
        desensitized_dir = os.path.join(upload_folder, '_desensitized_images', case_id)
        os.makedirs(desensitized_dir, exist_ok=True)

        desensitizer = ImageDesensitizer(desensitized_dir)
        result = desensitizer.process_image(
            cf.file_path,
            options={
                'detect_faces': True,
                'detect_plates': True,
                'detect_tables': True,
                'blur_strength': 8,  # 降低模糊强度，避免过度虚化
                'add_labels': False   # 演示时默认不加红框标签，保持画面整洁
            }
        )

        # 返回脱敏后图片的访问路径
        # 必须确保 URL 以 /uploads/ 开头，匹配 app.py 中的 serve_uploads 路由
        rel_path = os.path.relpath(result['desensitized_path'], upload_folder)
        url_path = '/uploads/' + rel_path.replace(os.sep, '/')
        
        print(f"[自动脱敏] 原始文件: {cf.file_path}")
        print(f"[自动脱敏] 处理后文件: {result['desensitized_path']}")
        print(f"[自动脱敏] 返回 URL: {url_path}")

        return jsonify({
            'ok': True,
            'desensitized_url': url_path,
            'regions_count': result['regions_count'],
            'msg': '自动脱敏成功'
        })
    except Exception as e:
        print(f"单图脱敏失败: {e}")
        return jsonify({'ok': False, 'msg': f'处理失败: {str(e)}'}), 500


@cases_bp.route('/files/<int:file_id>/ai-generate', methods=['POST'])
@jwt_required()
def ai_generate_single_image(file_id):
    """对单张原图调用 ComfyUI AI 生成，并复用正文脱敏替换映射。"""
    cf = CaseFile.query.get(file_id)
    if not cf:
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404
    if not os.path.exists(cf.file_path):
        return jsonify({'ok': False, 'msg': '物理文件已丢失'}), 404

    data = request.get_json() or {}
    try:
        payload = build_single_ai_generate_payload(
            cf,
            current_app.config['UPLOAD_FOLDER'],
            known_replacements=data.get('knownReplacements') or [],
        )
        return jsonify(payload)
    except ValueError as exc:
        return jsonify({'ok': False, 'msg': str(exc)}), 400
    except Exception:
        config = ComfyUIConfig.from_env()
        base_name = os.path.splitext(os.path.basename(cf.file_path))[0]
        save_path = "/".join(
            part.strip("/")
            for part in (config.save_subdir, str(getattr(cf, 'case_id', '') or ''), f"{base_name}_ai.png")
            if part
        )
        current_app.logger.exception(
            '[AI生成] 单张 AI 生成失败 file_id=%s case_id=%s original_path=%s base_image_path=%s save_path=%s grpc_target=%s shared_upload_root=%s upload_folder=%s',
            file_id,
            getattr(cf, 'case_id', ''),
            cf.file_path,
            resolve_base_image_path(cf.file_path, config),
            save_path,
            config.target,
            config.shared_upload_root,
            current_app.config.get('UPLOAD_FOLDER', ''),
        )
        # 不向前端暴露 ComfyUI、文件系统或敏感原文相关内部细节。
        return jsonify({'ok': False, 'msg': 'AI 生成失败'}), 500


@cases_bp.route('/<case_id>/desensitize-images', methods=['POST'])
@jwt_required()
def desensitize_case_images(case_id):
    """对案例中的图像附件进行脱敏处理（人脸、车牌、表格模糊）"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    data = request.get_json() or {}
    detect_faces = data.get('detectFaces', True)
    detect_plates = data.get('detectPlates', True)
    detect_tables = data.get('detectTables', True)
    blur_strength = data.get('blurStrength', 8)  # 降低默认模糊强度
    add_labels = data.get('addLabels', True)

    # 获取该案例的图像附件
    image_extensions = {'jpg', 'jpeg', 'png', 'bmp', 'gif', 'tiff', 'webp'}
    case_files = CaseFile.query.filter_by(case_id=case_id).all()

    results = []
    for cf in case_files:
        ext = (cf.file_type or '').lower()
        if ext not in image_extensions:
            continue
        if not os.path.exists(cf.file_path):
            continue

        try:
            from image_desensitizer import ImageDesensitizer

            upload_folder = current_app.config['UPLOAD_FOLDER']
            desensitized_dir = os.path.join(upload_folder, '_desensitized_images', case_id)
            os.makedirs(desensitized_dir, exist_ok=True)

            desensitizer = ImageDesensitizer(desensitized_dir)
            result = desensitizer.process_image(
                cf.file_path,
                options={
                    'detect_faces': detect_faces,
                    'detect_plates': detect_plates,
                    'detect_tables': detect_tables,
                    'blur_strength': blur_strength,
                    'add_labels': add_labels
                }
            )

            results.append({
                'fileId': int(cf.id),
                'originalName': cf.original_name,
                'originalPath': cf.file_path,
                'desensitizedPath': result['desensitized_path'],
                'regionsCount': int(result['regions_count']),
                'detectedRegions': [
                    {
                        'type': r['type'],
                        'x': int(r['x']),
                        'y': int(r['y']),
                        'w': int(r['w']),
                        'h': int(r['h'])
                    } for r in result['detected_regions']
                ]
            })
        except Exception as e:
            results.append({
                'fileId': cf.id,
                'originalName': cf.original_name,
                'error': str(e)
            })

    return jsonify({
        'ok': True,
        'results': results,
        'totalImages': len(results),
        'processedImages': sum(1 for r in results if 'error' not in r),
        'msg': f'图像脱敏处理完成，共处理 {len([r for r in results if "error" not in r])}/{len(results)} 张图像'
    })


@cases_bp.route('/<case_id>/images', methods=['GET'])
@jwt_required()
def get_case_images(case_id):
    """获取案例的所有图像附件（优先返回脱敏后的图片）"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    image_extensions = {'jpg', 'jpeg', 'png', 'bmp', 'gif', 'tiff', 'webp'}
    case_files = CaseFile.query.filter_by(case_id=case_id).all()

    images = []
    upload_folder = current_app.config['UPLOAD_FOLDER']
    
    for cf in case_files:
        ext = (cf.file_type or '').lower()
        if ext not in image_extensions:
            continue

        # 检查是否有脱敏后的图片
        desensitized_url = None
        
        # 1. 检查是否在 _desensitized_images 目录下有自动脱敏的图片
        desensitized_dir = os.path.join(upload_folder, '_desensitized_images', case_id)
        if os.path.exists(desensitized_dir):
            # 查找对应的脱敏图片（文件名匹配）
            base_name = os.path.splitext(cf.saved_name)[0]
            for f in os.listdir(desensitized_dir):
                if f.startswith(base_name) and '_desensitized' in f:
                    rel_path = os.path.relpath(os.path.join(desensitized_dir, f), upload_folder)
                    desensitized_url = '/uploads/' + rel_path.replace(os.sep, '/')
                    break
        
        # 2. 如果没有自动脱敏，检查是否有手动上传的脱敏图片（在案例文件夹中）
        if not desensitized_url:
            case_dir = _case_image_dir(case_id)
            if os.path.exists(case_dir):
                # 查找与当前文件对应的脱敏图片
                for f in os.listdir(case_dir):
                    if f.startswith('desensitized_') and f.endswith('.png'):
                        # 检查这个脱敏图片是否对应当前文件（通过fileId匹配）
                        if f == cf.saved_name:
                            rel_path = os.path.relpath(os.path.join(case_dir, f), upload_folder)
                            desensitized_url = '/uploads/' + rel_path.replace(os.sep, '/')
                            break
        
        # 构建可访问的URL路径
        relative_path = cf.file_path.replace(upload_folder + '/', '')
        original_url = f'/api/cases/files/{cf.id}'
        
        images.append({
            'id': cf.id,
            'fileName': cf.original_name,
            'fileType': cf.file_type,
            'fileSize': cf.file_size,
            'url': original_url,
            'desensitizedUrl': desensitized_url,  # 脱敏后的URL（如果有）
            'isDesensitized': desensitized_url is not None,
            'relativePath': relative_path
        })

    return jsonify({
        'ok': True,
        'images': images,
        'total': len(images)
    })


@cases_bp.route('/files/<int:file_id>', methods=['GET'])
def get_case_file(file_id):
    """获取案例附件文件"""
    from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
    from functools import wraps
    
    def check_auth():
        token = request.args.get('token')
        if token:
            try:
                from flask_jwt_extended import decode_token
                decoded = decode_token(token)
                return True
            except:
                pass
        try:
            verify_jwt_in_request(optional=True)
            return get_jwt_identity() is not None
        except:
            return False
    
    if not check_auth():
        return jsonify({'ok': False, 'msg': '未授权'}), 401
        
    cf = CaseFile.query.get(file_id)
    if not cf or not os.path.exists(cf.file_path):
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404

    return send_file(cf.file_path)


def _check_case_file_preview_auth():
    from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity

    token = request.args.get('token')
    if token:
        try:
            from flask_jwt_extended import decode_token
            decode_token(token)
            return True
        except Exception:
            pass
    try:
        verify_jwt_in_request(optional=True)
        return get_jwt_identity() is not None
    except Exception:
        return False


def _build_case_file_preview_response(file_path, original_name, default_ext=''):
    if not os.path.exists(file_path):
        return jsonify({'ok': False, 'msg': '文件已被删除'}), 404

    ext = original_name.rsplit('.', 1)[-1].lower() if '.' in original_name else (default_ext or '').lower()

    image_exts = {'jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'}
    pdf_exts = {'pdf'}
    text_exts = {'txt', 'md', 'json', 'xml', 'csv'}
    word_exts = {'doc', 'docx'}

    mimetypes = {
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'png': 'image/png',
        'gif': 'image/gif',
        'bmp': 'image/bmp',
        'webp': 'image/webp',
        'pdf': 'application/pdf',
        'txt': 'text/plain',
        'md': 'text/markdown',
        'json': 'application/json',
        'xml': 'application/xml',
        'csv': 'text/csv'
    }

    if ext in image_exts:
        mime = mimetypes.get(ext, 'image/jpeg')
        return send_file(file_path, mimetype=mime)
    if ext in pdf_exts:
        return send_file(file_path, mimetype='application/pdf')
    if ext in word_exts:
        content = extract_text_from_document(file_path, original_name)
        if ext == 'doc':
            import html
            content = f'<pre>{html.escape(content or "")}</pre>'
        return jsonify({
            'ok': True,
            'type': 'html',
            'filename': original_name,
            'content': content,
        })
    if ext in text_exts:
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            return jsonify({
                'ok': True,
                'type': 'text',
                'filename': original_name,
                'content': content
            })
        except Exception:
            return send_file(file_path, mimetype='text/plain')

    return jsonify({
        'ok': True,
        'type': 'unsupported',
        'filename': original_name,
        'fileType': ext,
    })


@cases_bp.route('/desensitized-files/<case_id>/<path:filename>', methods=['GET'])
def get_desensitized_file(case_id, filename):
    """获取脱敏后的图像/附件预览资产。"""
    from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
    
    def check_auth():
        token = request.args.get('token')
        if token:
            try:
                from flask_jwt_extended import decode_token
                decoded = decode_token(token)
                return True
            except:
                pass
        try:
            verify_jwt_in_request(optional=True)
            return get_jwt_identity() is not None
        except:
            return False
    
    if not check_auth():
        return jsonify({'ok': False, 'msg': '未授权'}), 401
    
    upload_folder = current_app.config['UPLOAD_FOLDER']
    file_path = _resolve_desensitized_file_path(upload_folder, case_id, filename)
    if not file_path:
        return jsonify({'ok': False, 'msg': '脱敏文件不存在'}), 404
    
    return send_file(file_path)


@cases_bp.route('/desensitized-files/<case_id>/preview', methods=['GET'])
def preview_desensitized_file(case_id):
    """预览脱敏后的文档附件。"""
    if not _check_case_file_preview_auth():
        return jsonify({'ok': False, 'msg': '未授权'}), 401

    relative_path = (request.args.get('path') or '').strip()
    if not relative_path:
        return jsonify({'ok': False, 'msg': '缺少脱敏文件路径'}), 400

    upload_folder = current_app.config['UPLOAD_FOLDER']
    file_path = _resolve_desensitized_file_path(upload_folder, case_id, relative_path)
    if not file_path:
        return jsonify({'ok': False, 'msg': '脱敏文件不存在'}), 404

    original_name = (request.args.get('filename') or os.path.basename(relative_path) or '脱敏附件').strip()
    default_ext = os.path.splitext(relative_path)[1].lower().lstrip('.')
    return _build_case_file_preview_response(file_path, original_name, default_ext)


@cases_bp.route('/comfy-images/<path:filename>', methods=['GET'])
def get_comfy_image(filename):
    """获取 ComfyUI 写回共享上传目录的图片。"""
    from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity

    def check_auth():
        token = request.args.get('token')
        if token:
            try:
                from flask_jwt_extended import decode_token
                decode_token(token)
                return True
            except:
                pass
        try:
            verify_jwt_in_request(optional=True)
            return get_jwt_identity() is not None
        except:
            return False

    if not check_auth():
        return jsonify({'ok': False, 'msg': '未授权'}), 401

    roots = []
    shared_root = current_app.config.get('SHARED_UPLOAD_ROOT') or ''
    if shared_root:
        roots.append(shared_root)
    comfy_output_path = (os.environ.get('COMFYUI_OUTPUT_PATH') or '').strip()
    if comfy_output_path:
        roots.append(os.path.join(comfy_output_path, 'attachment', 'upload'))
    roots.append(current_app.config['UPLOAD_FOLDER'])

    file_path = resolve_comfy_image_file_path(filename, roots)
    if not file_path:
        return jsonify({'ok': False, 'msg': 'ComfyUI 图像不存在'}), 404

    return send_file(file_path)


@cases_bp.route('/stats', methods=['GET'])
@jwt_required()
def get_stats():
    """获取概览统计数据"""
    total = Case.query.count()
    approved = Case.query.filter(Case.status == 'approved').count()
    pending = Case.query.filter(Case.status == 'pending').count()
    desensitized = Case.query.filter(Case.is_desensitized == True).count()

    # 按类型统计
    type_stats = db.session.query(
        Case.type, Case.type_name, db.func.count(Case.id)
    ).group_by(Case.type).all()
    type_distribution = [
        {'type': t, 'name': n, 'count': c} for t, n, c in type_stats
    ]

    # 案例趋势统计
    from sqlalchemy import func
    time_range = request.args.get('range', '6m')  # 6m / 1y / all

    # 上传趋势
    upload_query = db.session.query(
        db.func.strftime('%Y-%m', Case.created_at).label('month'),
        db.func.count(Case.id).label('count')
    ).group_by('month').order_by('month').all()
    upload_trend = [{'month': m, 'count': c} for m, c in upload_query]

    # 入库趋势（从操作日志 approve 记录）
    approve_query = db.session.query(
        db.func.strftime('%Y-%m', OperationLog.created_at).label('month'),
        db.func.count(OperationLog.id).label('count')
    ).filter(OperationLog.action == 'approve').group_by('month').order_by('month').all()
    approve_trend = [{'month': m, 'count': c} for m, c in approve_query]

    # 合并月份
    all_months = sorted(set(
        [item['month'] for item in upload_trend] +
        [item['month'] for item in approve_trend]
    ))

    # 根据时间范围裁剪
    from datetime import datetime as dt
    if time_range == '1y' and all_months:
        cutoff = dt.utcnow().replace(month=1, day=1)
        cutoff_str = cutoff.strftime('%Y-%m')
        all_months = [m for m in all_months if m >= cutoff_str]
    elif time_range == '6m' and all_months:
        # 取最近6个月
        all_months = all_months[-6:]

    upload_map = {item['month']: item['count'] for item in upload_trend}
    approve_map = {item['month']: item['count'] for item in approve_trend}
    monthly_trend = [{
        'month': m,
        'uploadCount': upload_map.get(m, 0),
        'approveCount': approve_map.get(m, 0)
    } for m in all_months]

    # 最近活动（从操作日志获取）
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)
    if current_user and current_user.role == 'admin':
        recent_logs = OperationLog.query.order_by(OperationLog.created_at.desc()).limit(10).all()
    else:
        recent_logs = OperationLog.query.filter_by(user_id=user_id).order_by(OperationLog.created_at.desc()).limit(10).all()

    icon_map = {'create': 'upload', 'approve': 'approve', 'reject': 'reject', 'delete': 'delete', 'edit': 'edit', 'desensitize': 'desensitize'}
    activities = []
    for log in recent_logs:
        activities.append({
            'id': log.id,
            'type': icon_map.get(log.action, 'upload'),
            'content': f'{log.user.name if log.user else "未知"}{OperationLog.ACTION_NAMES.get(log.action, log.action)}《{log.case_title or "已删除"}》',
            'time': log.created_at.strftime('%Y-%m-%d %H:%M') if log.created_at else '',
            'caseId': log.case_id or '',
        })

    return jsonify({
        'ok': True,
        'stats': {
            'total': total,
            'approved': approved,
            'pending': pending,
            'desensitized': desensitized
        },
        'typeDistribution': type_distribution,
        'monthlyTrend': monthly_trend,
        'activities': activities
    })


@cases_bp.route('/pending', methods=['GET'])
@jwt_required()
def get_pending_cases():
    """获取待审核案例（仅管理员，不含已驳回）"""
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)
    if not (current_user and current_user.role == 'admin'):
        return jsonify({'ok': False, 'msg': '仅管理员可执行此操作'}), 403
    cases = Case.query.filter(
        Case.status == 'pending',
        Case.is_desensitized == False
    ).all()
    return jsonify({
        'ok': True,
        'cases': [c.to_dict(include_content=True) for c in cases]
    })


# ============ 文件管理接口 ============

@cases_bp.route('/<case_id>/files', methods=['POST'])
@jwt_required()
def upload_case_files(case_id):
    """为已有案例追加上传文件"""
    case = Case.query.get(case_id)
    if not case:
        return jsonify({'ok': False, 'msg': '案例不存在'}), 404

    uploaded_files = request.files.getlist('files')
    if not uploaded_files:
        return jsonify({'ok': False, 'msg': '未选择文件'}), 400

    saved_files = []
    for f in uploaded_files:
        if f and f.filename and allowed_file(f.filename):
            ext = f.filename.rsplit('.', 1)[1].lower()
            case_folder = _case_attachment_dir(case_id, ext)
            os.makedirs(case_folder, exist_ok=True)
            saved_name = f'{uuid.uuid4().hex}.{ext}'
            file_path = os.path.join(case_folder, saved_name)
            f.save(file_path)

            file_size = os.path.getsize(file_path)
            file_type = ext.upper()

            case_file = CaseFile(
                case_id=case_id,
                original_name=f.filename,
                saved_name=saved_name,
                file_path=file_path,
                file_size=file_size,
                file_type=file_type
            )
            db.session.add(case_file)
            saved_files.append(case_file)

    db.session.commit()

    return jsonify({
        'ok': True,
        'msg': f'成功上传 {len(saved_files)} 个文件',
        'files': [f.to_dict() for f in saved_files]
    })


@cases_bp.route('/<case_id>/files/<int:file_id>/download', methods=['GET'])
@jwt_required()
def download_case_file(case_id, file_id):
    """下载案例附件"""
    case_file = CaseFile.query.filter_by(case_id=case_id, id=file_id).first()
    if not case_file:
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404

    if not os.path.exists(case_file.file_path):
        return jsonify({'ok': False, 'msg': '文件已被删除'}), 404

    return send_file(
        case_file.file_path,
        download_name=case_file.original_name,
        as_attachment=True
    )


@cases_bp.route('/<case_id>/files/<int:file_id>', methods=['DELETE'])
@jwt_required()
def delete_case_file(case_id, file_id):
    """删除案例附件"""
    case_file = CaseFile.query.filter_by(case_id=case_id, id=file_id).first()
    if not case_file:
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404

    # 删除磁盘文件
    if os.path.exists(case_file.file_path):
        os.remove(case_file.file_path)

    db.session.delete(case_file)
    db.session.commit()
    return jsonify({'ok': True, 'msg': '文件已删除'})


@cases_bp.route('/<case_id>/files/<int:file_id>/preview', methods=['GET'])
def preview_case_file(case_id, file_id):
    """预览案例附件（支持图像、PDF、文本等）"""
    if not _check_case_file_preview_auth():
        return jsonify({'ok': False, 'msg': '未授权'}), 401

    case_file = CaseFile.query.filter_by(case_id=case_id, id=file_id).first()
    if not case_file:
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404

    original_name = case_file.original_name or ''
    default_ext = case_file.file_type or ''
    return _build_case_file_preview_response(case_file.file_path, original_name, default_ext)


# ============ 日志接口 ============

@cases_bp.route('/logs', methods=['GET'])
@jwt_required()
def get_logs():
    """获取操作日志（管理员看所有，普通用户看自己的）"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('perPage', 20, type=int)
    action_filter = request.args.get('action', '')

    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)

    query = OperationLog.query
    if not (current_user and current_user.role == 'admin'):
        query = query.filter_by(user_id=user_id)
    if action_filter:
        query = query.filter(OperationLog.action == action_filter)

    query = query.order_by(OperationLog.created_at.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    logs = [log.to_dict() for log in pagination.items]

    return jsonify({
        'ok': True,
        'logs': logs,
        'total': pagination.total,
        'page': page,
        'totalPages': pagination.pages
    })


@cases_bp.route('/notifications', methods=['GET'])
@jwt_required()
def get_notifications():
    """获取站内消息通知（仅未读消息显示在提醒中）"""
    user_id = int(get_jwt_identity())
    only_unread = request.args.get('unread', '0') == '1'

    query = Message.query.filter(Message.receiver_id == user_id)
    if only_unread:
        query = query.filter(Message.is_read == False)

    query = query.order_by(Message.created_at.desc()).limit(30)
    messages = [m.to_dict() for m in query.all()]

    # 统计未读数
    unread_count = Message.query.filter(
        Message.receiver_id == user_id,
        Message.is_read == False
    ).count()

    return jsonify({'ok': True, 'notifications': messages, 'unreadCount': unread_count})


@cases_bp.route('/notifications/<int:msg_id>/read', methods=['POST'])
@jwt_required()
def mark_notification_read(msg_id):
    """标记消息为已读"""
    user_id = int(get_jwt_identity())
    msg = Message.query.get(msg_id)
    if not msg:
        return jsonify({'ok': False, 'msg': '消息不存在'}), 404
    if msg.receiver_id != user_id:
        return jsonify({'ok': False, 'msg': '无权限'}), 403

    msg.is_read = True
    db.session.commit()

    unread_count = Message.query.filter(
        Message.receiver_id == user_id,
        Message.is_read == False
    ).count()
    return jsonify({'ok': True, 'unreadCount': unread_count})


@cases_bp.route('/notifications/read-all', methods=['POST'])
@jwt_required()
def mark_all_notifications_read():
    """标记所有消息为已读"""
    user_id = int(get_jwt_identity())
    Message.query.filter(
        Message.receiver_id == user_id,
        Message.is_read == False
    ).update({'is_read': True})
    db.session.commit()
    return jsonify({'ok': True, 'unreadCount': 0})
