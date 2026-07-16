#!/bin/bash
# 公安院校案例管理系统 — 启动脚本

echo "🚀 启动公安院校案例管理系统..."

cd "$(dirname "$0")"

# 检查 Python
if ! command -v python3 &> /dev/null; then
    echo "❌ 未找到 Python3，请先安装"
    exit 1
fi

# 检查依赖
if ! python3 -c "import flask" &> /dev/null; then
    echo "📦 正在安装依赖..."
    pip3 install -r backend/requirements.txt
fi

echo "✅ 启动服务器 (http://127.0.0.1:5001)"
echo "📌 默认管理员账号: admin / admin123"
echo ""

cd backend && python3 app.py
