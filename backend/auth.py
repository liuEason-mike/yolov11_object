from flask import Blueprint, request, jsonify
from flask_jwt_extended import create_access_token, jwt_required, get_jwt_identity
from datetime import datetime
from db_instance import db
from models import User

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/login', methods=['POST'])
def login():
    """用户登录"""
    data = request.get_json()
    account = data.get('account', '').strip()
    password = data.get('password', '')

    if not account or not password:
        return jsonify({'ok': False, 'msg': '请填写账号和密码'}), 400

    user = User.query.filter_by(account=account).first()
    if not user or not user.check_password(password):
        return jsonify({'ok': False, 'msg': '账号或密码错误'}), 401

    if user.status != 'active':
        return jsonify({'ok': False, 'msg': '账号已被禁用，请联系管理员'}), 403

    # 更新最后登录时间
    user.last_login = datetime.now().strftime('%Y-%m-%d %H:%M')
    db.session.commit()

    token = create_access_token(identity=str(user.id))
    return jsonify({
        'ok': True,
        'token': token,
        'user': user.to_dict()
    })


@auth_bp.route('/me', methods=['GET'])
@jwt_required()
def get_current_user():
    """获取当前登录用户信息"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({'ok': False, 'msg': '用户不存在'}), 404
    return jsonify({'ok': True, 'user': user.to_dict()})


@auth_bp.route('/change-password', methods=['POST'])
@jwt_required()
def change_password():
    """修改密码"""
    user_id = int(get_jwt_identity())
    data = request.get_json()
    old_pwd = data.get('oldPassword', '')
    new_pwd = data.get('newPassword', '')

    user = User.query.get(user_id)
    if not user.check_password(old_pwd):
        return jsonify({'ok': False, 'msg': '原密码错误'}), 400

    if len(new_pwd) < 6:
        return jsonify({'ok': False, 'msg': '新密码长度不能少于6位'}), 400

    user.set_password(new_pwd)
    db.session.commit()
    return jsonify({'ok': True, 'msg': '密码修改成功'})


@auth_bp.route('/forgot-password', methods=['POST'])
def forgot_password():
    """忘记密码 — 仅返回联系信息"""
    return jsonify({
        'ok': True,
        'msg': '请联系系统管理员重置密码',
        'contact': {
            'phone': '010-12345678',
            'email': 'admin@police.edu.cn'
        }
    })
