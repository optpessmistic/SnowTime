# SnowTime

SnowTime 是一个使用纯 Python 规则引擎、三档 AI、NiceGUI 页面和服务端权威
联机房间实现的桌游网页原型。

## 本地运行

```bash
uv sync
uv run python -m ui.app
```

默认地址为 <http://localhost:8080>。开发环境未配置密钥时，每次启动都会生成
新的随机会话密钥，因此重启后浏览器会话会失效；如需保留会话，可自行设置
`SNOWTIME_STORAGE_SECRET`（至少 32 个字符）。

可用下面的命令生成密钥：

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 测试与检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## 生产环境配置

生产部署必须设置以下环境变量：

```text
SNOWTIME_ENV=production
SNOWTIME_STORAGE_SECRET=<至少 32 个字符的随机密钥>
SNOWTIME_SECURE_COOKIES=true
PORT=8080
```

可选项：

- `HOST`：监听地址，默认 `0.0.0.0`
- `SNOWTIME_RECONNECT_TIMEOUT`：断线后保留页面状态的秒数，默认 `15`

生产环境仍应通过以下入口启动，以确保上述检查和 Cookie 配置实际生效：

```bash
uv run python -m ui.app
```

请在 HTTPS 反向代理之后运行，并确保代理支持 WebSocket 转发。不要直接使用
`uvicorn ui.app:app`，因为那会绕过 `ui.run` 中的会话安全配置。

当前房间注册表仍是单进程内存实现。部署时必须使用单 worker、单副本；进程
重启会清空房间。若要横向扩容，应先把房间状态、锁和事件通知迁移到
Redis/数据库与跨进程发布订阅。
