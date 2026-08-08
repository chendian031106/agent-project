---
name: "nginx-proxy"
description: "Nginx 反向代理 & HTTPS 工具：自动生成 Nginx 配置文件，完成 FastAPI 后端端口转发、负载均衡、SSL 证书 HTTPS 配置。Invoke when user says /nginx-proxy or asks to configure Nginx/reverse proxy/HTTPS/gateway."
---

# Nginx Proxy — Nginx 反向代理 & HTTPS 工具

自动生成 Nginx 配置文件，完成 **FastAPI 后端端口转发、负载均衡、SSL 证书 HTTPS 配置**，支持 **配置校验、配置重载**，简化线上服务网关部署流程。

## 何时调用

- 用户说「配置 Nginx」「反向代理」「HTTPS 配置」「/nginx-proxy」等
- 需要将 FastAPI 后端部署到公网
- 需要配置 SSL 证书启用 HTTPS
- 需要配置负载均衡
- 需要检查 Nginx 配置语法或重载配置

## 工作流程

```
分析项目端口 → 选择部署模式 → 生成 Nginx 配置 → 配置校验 → 重载 Nginx → 验证 HTTPS
```

---

## 一、分析项目端口与服务

在执行任何操作前，先确定项目需要暴露的端口和服务：

| 服务 | 默认端口 | 说明 |
|------|---------|------|
| FastAPI 后端 | 8000 | API 服务（需要代理到公网） |
| Streamlit 前端 | 8501 | Web UI（可通过 Nginx 代理或直接访问） |
| MinIO API | 9000 | 对象存储 S3 API |
| MinIO Console | 9001 | 存储管理控制台 |

### 部署拓扑决策

根据用户需求选择部署模式：

```
模式 A: 单服务反向代理（仅代理 FastAPI 后端）
  Nginx → FastAPI (8000)

模式 B: 多服务反向代理（代理后端 + 前端）
  Nginx
    ├── /api/* → FastAPI (8000)
    └── /* → Streamlit (8501)

模式 C: 负载均衡（多后端实例）
  Nginx
    ├── FastAPI Instance 1 (8000)
    ├── FastAPI Instance 2 (8001)
    └── FastAPI Instance 3 (8002)
```

---

## 二、生成 Nginx 配置文件

### 2.1 单服务反向代理（基础模式）

适用于只将 FastAPI 后端暴露到公网的场景：

```nginx
# =============================================================================
#  /etc/nginx/sites-available/{project}-api.conf
#  由 nginx-proxy skill 自动生成
#  模式: 单服务反向代理
#  生成时间: {timestamp}
# =============================================================================

# ── HTTP → HTTPS 重定向 ──
server {
    listen 80;
    server_name {domain_name};
    return 301 https://$host$request_uri;
}

# ── HTTPS 服务 ──
server {
    listen 443 ssl http2;
    server_name {domain_name};

    # ── SSL 证书 ──
    ssl_certificate     /etc/nginx/ssl/{domain_name}.pem;
    ssl_certificate_key /etc/nginx/ssl/{domain_name}.key;

    # ── SSL 安全配置 ──
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;

    # ── 安全头 ──
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options nosniff;
    add_header X-Frame-Options DENY;
    add_header X-XSS-Protection "1; mode=block";

    # ── 请求体大小限制 ──
    client_max_body_size 50M;

    # ── FastAPI 后端代理 ──
    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # SSE 支持
        proxy_set_header Connection '';
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 86400s;
    }
}
```

### 2.2 多服务反向代理（前后端分离）

适用于同时代理 FastAPI 后端和 Streamlit 前端的场景：

```nginx
# =============================================================================
#  /etc/nginx/sites-available/{project}-full.conf
#  由 nginx-proxy skill 自动生成
#  模式: 多服务反向代理（前后端分离）
# =============================================================================

server {
    listen 80;
    server_name {domain_name};
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name {domain_name};

    ssl_certificate     /etc/nginx/ssl/{domain_name}.pem;
    ssl_certificate_key /etc/nginx/ssl/{domain_name}.key;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options nosniff;
    add_header X-Frame-Options SAMEORIGIN;
    add_header X-XSS-Protection "1; mode=block";

    client_max_body_size 50M;

    # ── API 路由：转发到 FastAPI 后端 ──
    location /api/ {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # SSE 支持
        proxy_set_header Connection '';
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 86400s;
    }

    # ── 健康检查 ──
    location /health {
        proxy_pass http://localhost:8000/health;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    # ── 前端静态文件 / Streamlit 代理 ──
    location / {
        proxy_pass http://localhost:8501;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Streamlit 需要 WebSocket 支持
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400s;
        proxy_buffering off;
    }

    # ── 静态资源缓存（可选） ──
    location ~* \.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2)$ {
        proxy_pass http://localhost:8501;
        proxy_set_header Host $host;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }
}
```

### 2.3 负载均衡模式（多实例）

适用于高并发场景，需要多 FastAPI 实例负载均衡：

```nginx
# =============================================================================
#  负载均衡配置
# =============================================================================

# ── 上游服务器组 ──
upstream {project}_api_backend {
    # 负载均衡算法: least_conn（最少连接）
    least_conn;

    server localhost:8000 weight=3 max_fails=3 fail_timeout=30s;
    server localhost:8001 weight=2 max_fails=3 fail_timeout=30s;
    server localhost:8002 weight=2 max_fails=3 fail_timeout=30s;

    keepalive 32;
}

server {
    listen 443 ssl http2;
    server_name {domain_name};

    ssl_certificate     /etc/nginx/ssl/{domain_name}.pem;
    ssl_certificate_key /etc/nginx/ssl/{domain_name}.key;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;

    client_max_body_size 50M;

    location / {
        proxy_pass http://{project}_api_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_set_header Connection '';
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 86400s;

        proxy_connect_timeout 10s;
        proxy_send_timeout 60s;
    }
}
```

---

## 三、SSL 证书配置

### 3.1 使用 Let's Encrypt（推荐）

```bash
# 安装 certbot
apt-get install -y certbot python3-certbot-nginx

# 获取证书（自动配置 Nginx）
certbot --nginx -d {domain_name} --non-interactive --agree-tos -m admin@{domain_name}

# 仅获取证书（手动配置）
certbot certonly --nginx -d {domain_name}

# 证书会自动续期（certbot 会添加 systemd timer）
# 手动测试续期
certbot renew --dry-run
```

### 3.2 使用自签名证书（测试环境）

```bash
# 生成自签名证书
mkdir -p /etc/nginx/ssl
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
    -keyout /etc/nginx/ssl/{domain_name}.key \
    -out /etc/nginx/ssl/{domain_name}.pem \
    -subj "/C=CN/ST=Beijing/L=Beijing/O=Project/CN={domain_name}"
```

### 3.3 使用已有商业证书

```bash
# 将证书文件复制到 Nginx 目录
cp {cert_file} /etc/nginx/ssl/{domain_name}.pem
cp {key_file} /etc/nginx/ssl/{domain_name}.key

# 设置权限
chmod 600 /etc/nginx/ssl/{domain_name}.key
chmod 644 /etc/nginx/ssl/{domain_name}.pem
```

---

## 四、配置校验

在重载配置前，必须校验 Nginx 配置语法：

```bash
# 校验配置文件语法
nginx -t

# 输出示例（成功）:
#   nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
#   nginx: configuration file /etc/nginx/nginx.conf test is successful

# 输出示例（失败）:
#   nginx: [emerg] invalid directive in /etc/nginx/sites-enabled/shortplay.conf:42
#   nginx: configuration file /etc/nginx/nginx.conf test failed

# 校验指定配置文件
nginx -t -c /etc/nginx/nginx.conf

# 查看配置文件中所有 server 块
nginx -T | grep "server_name"
```

---

## 五、配置重载

```bash
# 重载 Nginx 配置（不中断连接）
nginx -s reload

# 重启 Nginx
systemctl restart nginx

# 重新加载（通过 systemd）
systemctl reload nginx

# 检查 Nginx 状态
systemctl status nginx

# 启动 Nginx
systemctl start nginx

# 停止 Nginx
systemctl stop nginx

# 设置开机自启
systemctl enable nginx
```

---

## 六、Docker 环境中的 Nginx

当项目使用 Docker Compose 部署时，Nginx 可以作为独立容器运行：

```yaml
# 在 docker-compose.yml 中新增 Nginx 服务
services:
  # ── Nginx 反向代理网关 ──
  nginx-gateway:
    image: nginx:alpine
    container_name: {project}-nginx
    restart: always
    networks:
      - {project}-net
    volumes:
      - ./nginx/shortplay.conf:/etc/nginx/conf.d/default.conf:ro
      - ./nginx/ssl:/etc/nginx/ssl:ro
    ports:
      - "80:80"
      - "443:443"
    depends_on:
      - api-server
      - streamlit-web
```

对应的 Docker Compose 环境 Nginx 配置：

```nginx
# nginx/{project}.conf — Docker Compose 环境
# 使用服务名代替 localhost

upstream api_backend {
    server api-server:8000;
}

upstream web_backend {
    server streamlit-web:8501;
}

server {
    listen 80;
    server_name {domain_name};
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name {domain_name};

    ssl_certificate     /etc/nginx/ssl/{domain_name}.pem;
    ssl_certificate_key /etc/nginx/ssl/{domain_name}.key;

    client_max_body_size 50M;

    location / {
        proxy_pass http://web_backend;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 86400s;
        proxy_buffering off;
    }

    location /api/ {
        proxy_pass http://api_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection '';
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 86400s;
    }

    location /health {
        proxy_pass http://api_backend/health;
    }
}
```

---

## 七、完整部署流程示例

### 场景：全新服务器部署

```bash
# 1. 安装 Nginx
apt-get update && apt-get install -y nginx certbot python3-certbot-nginx

# 2. 创建配置目录
mkdir -p /etc/nginx/ssl /etc/nginx/sites-available

# 3. 生成 Nginx 配置文件（由 skill 自动生成）
#    写入 /etc/nginx/sites-available/{project}.conf

# 4. 启用站点
ln -sf /etc/nginx/sites-available/{project}.conf /etc/nginx/sites-enabled/

# 5. 获取 SSL 证书
certbot --nginx -d {domain_name} --non-interactive --agree-tos -m admin@example.com

# 6. 校验配置
nginx -t

# 7. 重载 Nginx
systemctl reload nginx

# 8. 验证 HTTPS
curl -I https://{domain_name}/health
```

---

## 八、故障排查

### 常见问题

| 问题 | 排查命令 | 解决方案 |
|------|---------|---------|
| 502 Bad Gateway | `nginx -t` + `systemctl status nginx` | 后端服务未启动或端口错误 |
| SSL 证书错误 | `openssl x509 -in /etc/nginx/ssl/{domain}.pem -text -noout` | 证书过期或域名不匹配 |
| 配置重载失败 | `nginx -t` 查看具体错误行 | 检查语法错误或缺少分号 |
| 端口被占用 | `ss -tlnp | grep ':80'` | 关闭占用进程或修改端口 |
| WebSocket 连接失败 | `curl -i -H "Upgrade: websocket" http://localhost:8501` | 检查 Upgrade/Connection 头配置 |

### 日志查看

```bash
# 访问日志
tail -f /var/log/nginx/access.log

# 错误日志
tail -f /var/log/nginx/error.log

# 查看特定域名请求
grep "{domain_name}" /var/log/nginx/access.log

# 查看 5xx 错误
grep " 5[0-9][0-9] " /var/log/nginx/access.log
```

---

## 验证标准

执行完成后检查以下内容：

1. ✅ `nginx -t` 配置语法校验通过
2. ✅ Nginx 服务正常运行（`systemctl status nginx`）
3. ✅ HTTP 自动重定向到 HTTPS（301）
4. ✅ HTTPS 证书有效（浏览器无安全警告）
5. ✅ API 接口通过域名可正常访问
6. ✅ 前端页面通过域名可正常访问
7. ✅ SSE/WebSocket 连接正常
8. ✅ 安全头正确设置（HSTS、X-Content-Type-Options 等）

## 依赖安装

```bash
# Ubuntu/Debian
apt-get update && apt-get install -y nginx certbot python3-certbot-nginx

# CentOS/RHEL
yum install -y nginx certbot python3-certbot-nginx

# 验证安装
nginx -v
certbot --version
```