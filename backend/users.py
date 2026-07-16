import os
import uuid
from flask import Blueprint, request, jsonify, current_app, send_file
from flask_jwt_extended import jwt_required, get_jwt_identity
from db_instance import db
from models import User

users_bp = Blueprint('users', __name__)


def admin_required():
    """管理员权限校验，返回 (user, error_response)"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user or user.role != 'admin':
        return user, (jsonify({'ok': False, 'msg': '仅管理员可执行此操作'}), 403)
    return user, None


@users_bp.route('/', methods=['GET'])
@jwt_required()
def get_users():
    """获取用户列表"""
    _, err = admin_required()
    if err:
        return err
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('perPage', 10, type=int)
    keyword = request.args.get('keyword', '')

    query = User.query
    if keyword:
        query = query.filter(
            db.or_(
                User.name.contains(keyword),
                User.account.contains(keyword),
                User.email.contains(keyword)
            )
        )

    pagination = query.order_by(User.id).paginate(page=page, per_page=per_page, error_out=False)
    users = [u.to_dict() for u in pagination.items]

    return jsonify({
        'ok': True,
        'users': users,
        'total': pagination.total,
        'page': page,
        'totalPages': pagination.pages
    })


@users_bp.route('/<int:user_id>', methods=['GET'])
@jwt_required()
def get_user(user_id):
    """获取单个用户"""
    _, err = admin_required()
    if err:
        return err
    user = User.query.get(user_id)
    if not user:
        return jsonify({'ok': False, 'msg': '用户不存在'}), 404
    return jsonify({'ok': True, 'user': user.to_dict()})


@users_bp.route('/', methods=['POST'])
@jwt_required()
def create_user():
    """添加用户"""
    _, err = admin_required()
    if err:
        return err
    data = request.get_json()
    name = data.get('name', '').strip()
    account = data.get('account', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')
    role = data.get('role', 'student')
    department = data.get('department', '')

    if not name or not account or not email or not password:
        return jsonify({'ok': False, 'msg': '姓名、账号、邮箱、密码为必填项'}), 400

    if User.query.filter_by(account=account).first():
        return jsonify({'ok': False, 'msg': '该账号已存在'}), 400

    user = User(
        name=name, account=account, email=email,
        role=role, department=department, status='active'
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()

    return jsonify({'ok': True, 'user': user.to_dict()}), 201


@users_bp.route('/<int:user_id>', methods=['PUT'])
@jwt_required()
def update_user(user_id):
    """编辑用户"""
    _, err = admin_required()
    if err:
        return err
    user = User.query.get(user_id)
    if not user:
        return jsonify({'ok': False, 'msg': '用户不存在'}), 404

    data = request.get_json()
    if 'name' in data:
        user.name = data['name']
    if 'email' in data:
        user.email = data['email']
    if 'role' in data:
        user.role = data['role']
    if 'department' in data:
        user.department = data['department']
    if 'status' in data:
        user.status = data['status']
    if 'avatar' in data:
        user.avatar = data['avatar']
    if 'password' in data and data['password']:
        user.set_password(data['password'])

    db.session.commit()
    return jsonify({'ok': True, 'user': user.to_dict()})


@users_bp.route('/<int:user_id>', methods=['DELETE'])
@jwt_required()
def delete_user(user_id):
    """删除用户"""
    _, err = admin_required()
    if err:
        return err
    user = User.query.get(user_id)
    if not user:
        return jsonify({'ok': False, 'msg': '用户不存在'}), 404

    # 不允许删除自己
    current_id = int(get_jwt_identity())
    if user_id == current_id:
        return jsonify({'ok': False, 'msg': '不能删除当前登录用户'}), 400

    db.session.delete(user)
    db.session.commit()
    return jsonify({'ok': True, 'msg': '用户已删除'})


@users_bp.route('/<int:user_id>/toggle-status', methods=['POST'])
@jwt_required()
def toggle_user_status(user_id):
    """切换用户启用/禁用状态"""
    _, err = admin_required()
    if err:
        return err
    user = User.query.get(user_id)
    if not user:
        return jsonify({'ok': False, 'msg': '用户不存在'}), 404

    user.status = 'inactive' if user.status == 'active' else 'active'
    db.session.commit()
    return jsonify({'ok': True, 'user': user.to_dict()})


@users_bp.route('/<int:user_id>/avatar', methods=['POST'])
@jwt_required()
def upload_avatar(user_id):
    """上传用户头像"""
    user = User.query.get(user_id)
    if not user:
        return jsonify({'ok': False, 'msg': '用户不存在'}), 404

    if 'file' not in request.files:
        return jsonify({'ok': False, 'msg': '未选择文件'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'ok': False, 'msg': '未选择文件'}), 400

    # 只允许图片
    allowed_ext = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'}
    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in allowed_ext:
        return jsonify({'ok': False, 'msg': '仅支持 png/jpg/jpeg/gif/webp/svg 格式'}), 400

    # 删除旧头像文件
    if user.avatar and user.avatar.startswith('/api/users/'):
        old_path = os.path.join(current_app.config['UPLOAD_FOLDER'], 'avatars', user.avatar.split('/')[-1])
        if os.path.exists(old_path):
            os.remove(old_path)

    # 保存新头像
    avatar_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'avatars')
    os.makedirs(avatar_dir, exist_ok=True)
    saved_name = f"{user_id}_{uuid.uuid4().hex[:8]}.{ext}"
    saved_path = os.path.join(avatar_dir, saved_name)
    file.save(saved_path)

    user.avatar = f"/api/users/{user_id}/avatar"
    db.session.commit()

    return jsonify({'ok': True, 'avatar': user.avatar, 'user': user.to_dict()})


@users_bp.route('/<int:user_id>/avatar', methods=['GET'])
def get_avatar(user_id):
    """获取用户头像"""
    user = User.query.get(user_id)
    if not user or not user.avatar:
        return jsonify({'ok': False, 'msg': '无头像'}), 404

    # 从 avatar 路径中提取文件名
    avatar_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'avatars')
    # 查找该用户的头像文件
    for fname in os.listdir(avatar_dir):
        if fname.startswith(f"{user_id}_"):
            return send_file(os.path.join(avatar_dir, fname), mimetype='image/' + fname.rsplit('.', 1)[-1])

    return jsonify({'ok': False, 'msg': '头像文件不存在'}), 404
