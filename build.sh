#!/bin/bash

docker-compose down -v

docker-compose up -d --build

echo -e "\n✅ 所有命令执行完成！"