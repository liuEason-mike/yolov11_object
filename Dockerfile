FROM python:3.12-slim

# =========================
# 基础环境
# =========================
ENV LANG=zh_CN.UTF-8 \
    LC_ALL=zh_CN.UTF-8 \
    PYTHONIOENCODING=utf-8 \
    TZ=Asia/Shanghai \
    FONTCONFIG_PATH=/etc/fonts \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_NO_CACHE_DIR=1

# =========================
# APT 国内源（稳定写法）
# =========================
RUN printf "deb https://mirrors.tuna.tsinghua.edu.cn/debian bookworm main contrib non-free non-free-firmware\n\
deb https://mirrors.tuna.tsinghua.edu.cn/debian-security bookworm-security main\n\
deb https://mirrors.tuna.tsinghua.edu.cn/debian bookworm-updates main\n" > /etc/apt/sources.list

# =========================
# 安装系统依赖 + 中文环境
# =========================
RUN apt-get update && apt-get install -y --no-install-recommends \
    locales \
    fontconfig \
    fonts-wqy-zenhei \
    fonts-noto-cjk \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxrender1 \
    libxext6 \
    && echo "zh_CN.UTF-8 UTF-8" > /etc/locale.gen \
    && locale-gen \
    && fc-cache -fv \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# =========================
# 工作目录
# =========================
WORKDIR /app/backend

# =========================
# PIP 国内源 + 稳定策略
# =========================
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple && \
    pip config set global.timeout 100

# =========================
# 依赖安装（最大化缓存利用）
# =========================
COPY backend/requirements.txt .

RUN pip install --prefer-binary -r requirements.txt

# =========================
# 拷贝代码（最后一步）
# =========================
COPY . /app

# =========================
# 运行
# =========================
EXPOSE 5001

CMD ["python", "app.py"]