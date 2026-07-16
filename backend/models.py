from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
from db_instance import db


class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    account = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    email = db.Column(db.String(120), default='')
    role = db.Column(db.String(20), default='student')  # admin / teacher / student
    department = db.Column(db.String(100), default='')
    status = db.Column(db.String(20), default='active')  # active / inactive
    avatar = db.Column(db.String(500), default='')  # 头像路径
    last_login = db.Column(db.String(30), default='从未登录')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        # 兼容 macOS 自带 Python 3.9，强制使用 pbkdf2:sha256
        self.password_hash = generate_password_hash(password, method='pbkdf2:sha256', salt_length=16)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        role_map = {'admin': '超级管理员', 'teacher': '教师', 'student': '学员'}
        return {
            'id': self.id,
            'name': self.name,
            'account': self.account,
            'email': self.email,
            'role': self.role,
            'roleName': role_map.get(self.role, self.role),
            'department': self.department,
            'status': self.status,
            'avatar': self.avatar or '',
            'lastLogin': self.last_login,
        }


class OperationLog(db.Model):
    __tablename__ = 'operation_logs'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    case_id = db.Column(db.String(30), nullable=True)
    case_title = db.Column(db.String(200), default='')  # 冗余存储，避免案例删除后丢失
    action = db.Column(db.String(50), nullable=False)  # create / approve / reject / delete / edit / desensitize
    detail = db.Column(db.String(500), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User', backref='logs')

    ACTION_NAMES = {
        'create': '上传案例', 'approve': '审核入库', 'reject': '驳回案例',
        'delete': '删除案例', 'edit': '编辑案例', 'desensitize': '脱敏处理'
    }

    def to_dict(self):
        action_name = self.ACTION_NAMES.get(self.action, self.action)
        return {
            'id': self.id,
            'userId': self.user_id,
            'userName': self.user.name if self.user else '未知',
            'caseId': self.case_id,
            'caseTitle': self.case_title or '已删除',
            'action': self.action,
            'actionName': action_name,
            'detail': self.detail,
            'time': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else '',
            'createdAt': self.created_at.isoformat() if self.created_at else '',
        }


class CaseFile(db.Model):
    __tablename__ = 'case_files'

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.String(30), db.ForeignKey('cases.id'), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    saved_name = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    file_size = db.Column(db.Integer, default=0)
    file_type = db.Column(db.String(50), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    case = db.relationship('Case', backref=db.backref('files', cascade='all, delete-orphan'))

    def to_dict(self):
        return {
            'id': self.id,
            'caseId': self.case_id,
            'originalName': self.original_name,
            'savedName': self.saved_name,
            'fileSize': self.file_size,
            'fileType': self.file_type,
            'createdAt': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else '',
        }


class Message(db.Model):
    __tablename__ = 'messages'

    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    case_id = db.Column(db.String(30), nullable=True)
    case_title = db.Column(db.String(200), default='')
    msg_type = db.Column(db.String(30), default='system')  # system / reject / approve
    title = db.Column(db.String(200), default='')
    content = db.Column(db.String(500), default='')
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    sender = db.relationship('User', foreign_keys=[sender_id], backref='sent_messages')
    receiver = db.relationship('User', foreign_keys=[receiver_id], backref='received_messages')

    def to_dict(self):
        return {
            'id': self.id,
            'senderId': self.sender_id,
            'senderName': self.sender.name if self.sender else '系统',
            'receiverId': self.receiver_id,
            'caseId': self.case_id or '',
            'caseTitle': self.case_title or '',
            'msgType': self.msg_type,
            'title': self.title,
            'content': self.content,
            'isRead': self.is_read,
            'time': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else '',
            'createdAt': self.created_at.isoformat() if self.created_at else '',
        }


class Case(db.Model):
    __tablename__ = 'cases'

    id = db.Column(db.String(30), primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    type = db.Column(db.String(30), nullable=False)
    type_name = db.Column(db.String(50), nullable=False)
    location = db.Column(db.String(200), default='')
    date = db.Column(db.String(20), default='')
    description = db.Column(db.Text, default='')
    keywords = db.Column(db.String(500), default='')  # 逗号分隔
    status = db.Column(db.String(20), default='pending')  # approved / pending / rejected
    uploader_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    views = db.Column(db.Integer, default=0)
    is_desensitized = db.Column(db.Boolean, default=False)
    content = db.Column(db.Text, default='')
    upload_time = db.Column(db.String(30), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    uploader = db.relationship('User', backref='cases')

    def to_dict(self, include_content=False):
        uploader_name = self.uploader.name if self.uploader else '未知'
        if not self.upload_time and self.created_at:
            self.upload_time = self.created_at.strftime('%Y-%m-%d %H:%M')

        result = {
            'id': self.id,
            'title': self.title,
            'type': self.type,
            'typeName': self.type_name,
            'location': self.location,
            'date': self.date,
            'description': self.description,
            'keywords': self.keywords.split(',') if self.keywords else [],
            'status': self.status,
            'uploader': uploader_name,
            'uploaderId': self.uploader_id,
            'uploadTime': self.upload_time,
            'views': self.views,
            'isDesensitized': self.is_desensitized,
            'files': [f.to_dict() for f in self.files] if self.files else [],
        }
        if include_content:
            result['content'] = self.content
        return result
