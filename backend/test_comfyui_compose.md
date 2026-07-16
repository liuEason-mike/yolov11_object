services:
  comfyui-env:
    image: registry.cn-beijing.aliyuncs.com/marmot/jaq-comfyui-env:0.3.63-20260304
    restart: always
    container_name: comfyui-env
    shm_size: "32g"
    ports:
      - "50051:50051"
      - "50052:50052"
    environment:
      - PYTHONPATH=/app/ComfyUI  # 设置环境变量
      - OUTPUT_PATH=/app/ComfyUI/output
        #- NVIDIA_VISIBLE_DEVICES=0
      - PG_HOST=192.168.1.10
      - PG_PORT=5432
      - PG_USER=postgres
      - PG_PASSWORD=4hPVz87GBoShJ2jP
      - PG_DBNAME=jaq
      - PGVECTOR_TABLE=jaq_document
      - DEBUG=1
        # - DEVICE=CPU
      - PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True,max_split_size_mb:128
    volumes:
      - /usr/share/fonts:/usr/share/fonts #安装中文字体
      - /data/models/comfyui:/app/ComfyUI/models
      - /data/attachment/comfyui:/app/ComfyUI/output
      - /data/attachment/comfyui:/app/ComfyUI/input/output_bind
      - marmot:/app/ComfyUI/marmot  # 挂载代码镜像到环境容器
      - /data/models:/data/models
      - /data/attachment/upload/:/app/ComfyUI/output/attachment/upload
      - /data/attachment/upload/:/app/ComfyUI/input/output_bind/attachment/upload
    working_dir: /app/ComfyUI  # 设置工作目录
    #command: tail -f /dev/null
    command: python marmot/run_grpc.py  # 保持容器运行，不执行具体命令
    #command: python marmot/run_grpc.py --cpu
    runtime: nvidia  # 启用 NVIDIA GPU 支持
    networks:
      - jaq-application
    depends_on:
      - marmot-datacontainer

  marmot-datacontainer:
    image: registry.cn-beijing.aliyuncs.com/marmot/jaq-comfyui-marmot-datacontainer:20260428
    container_name: marmot-datacontainer
    volumes:
      - marmot:/marmot  # 将代码镜像挂载到指定路径
volumes:
  marmot:  # 声明数据卷用于共享代码

networks:
  jaq-application:
    external: true
