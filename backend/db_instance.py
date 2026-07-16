# 共享 db 实例，避免循环导入
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
