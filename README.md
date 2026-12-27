# SnowTime · 雪之时

一个围绕“爬树、采果、伏击与诈唬”展开的 3–5 人桌游网页实现。项目使用纯
Python 规则引擎，提供三档 AI、双语响应式界面，以及服务端权威的联机房间。

## 已实现

- 完整回合状态机：暗出、同时亮牌、观察者换牌、治疗师取牌、战斗与计分
- [原创雪林插画](docs/artwork.md)、七层雪树棋盘与响应式手牌；选中数字牌可预览目标层和果实数
- 单机与联机共用选牌、积分和亮牌控件，支持键盘操作、焦点提示与减少动态效果
- Easy / Normal / Hard 三档 AI，固定种子与模拟预算、关闭时限后可复现，且不会读取对手隐藏牌
- 3–5 人联机房间、AI 补位、旁观、断线重连、房主接管与邀请链接
- 中英文界面、事件日志、可访问棋盘描述及颜色之外的玩家编号标识
- 服务端视角过滤、会话安全配置和较完整的规则/安全回归测试

## AI 难度

| 难度 | 行为 | 适合 |
|---|---|---|
| Easy | 在合法动作中随机选择 | 初次熟悉规则、轻松对局 |
| Normal | 按果实分布和可用牌估算同层风险，在得分接近的选项中加权选择 | 日常快速对局 |
| Hard | 用启发式与随机策略模拟对手，比较结算分差、胜负及留牌价值 | 希望获得更强挑战 |

Normal 和 Hard 都会在其他人已全部亮牌时，用规则引擎比较观察者的换牌结果。
治疗师会考虑结算后仍有果实的层级，以及能埋伏这些层级的牌。

Hard 在线程中计算，默认最多 200 次模拟、200 ms，按完整批次比较动作。每批共用相同的
对手选择和模拟骰子，默认推演到这一轮结束。它不会用真实对局的未来骰子来选牌。
在竞技场用固定模拟预算、不设时间上限，可以复现策略结果。

## 本地运行

需要 Python 3.11+ 与 [uv](https://docs.astral.sh/uv/)：

```bash
uv sync
uv run python -m ui.app
```

打开 <http://localhost:8080>。开发环境未配置密钥时，每次启动都会生成新的随机
会话密钥，因此重启后浏览器会话失效。如需保留会话，可设置至少 32 个字符的
`SNOWTIME_STORAGE_SECRET`：

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 如何游玩

每回合所有玩家暗出一张牌，再同时亮开并从树顶向下结算：

1. 同层多人发生混战并全部坠落。
2. 独占一层的玩家会击落紧邻下一层的玩家。
3. 存活者采走所在层果实；位置最低的存活者额外获得能量分。
4. 到达奖励格且本回合获得对应类型的分数时，继续前进。
5. 第一位到达积分轨终点的玩家获胜。

特殊牌包括暴风雪、观察者和治疗师。完整裁定见
[docs/rules.md](docs/rules.md)，机器状态转移见
[docs/state-machine.md](docs/state-machine.md)。

联机时，房主创建房间并复制邀请链接；凑满至少 3 个座位后即可开始，空位可以
用 AI 补齐。刷新页面会凭当前标签页保存的座位令牌自动回到原座位。

## 项目结构

```text
engine/   不可变数据模型、合法动作、纯函数结算与可见性规则
ai/       随机、启发式与确定化蒙特卡洛 AI
server/   服务端权威房间、座位生命周期与玩家视角投影
ui/       NiceGUI 页面、共享主题/组件、双语文案与单机会话
tests/    规则、属性、AI 信息安全、房间安全及 UI 纯函数测试
docs/     规则权威文档与状态机说明
```

## 测试与检查

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

AI 强度或性能调试可使用内置竞技场：

```bash
uv run python -m ai.arena --bots hard,easy,easy --games 60
```

## 生产部署

### Render 免费实例

[用 snowtime-deploy 分支部署到 Render](https://render.com/deploy?repo=https://github.com/optpessmistic/SnowTime/tree/snowtime-deploy)

在 Render 登录后确认分支为 `snowtime-deploy`、区域为新加坡、只有一个 Free Web Service，
费用为 $0。仓库根目录的 `render.yaml` 会配置启动命令、健康检查和随机会话密钥。
等状态为 Live，用 Render 给出的 HTTPS 地址访问 `/online`。部署入口是管理链接，
玩家只需打开游戏网址或房主复制的邀请链接。此配置不自动发布后续提交。

房主创建房间后，把房间链接发给朋友。访客点“加入这个房间”即可入座，
3–5 人可以开局，缺人可添加 AI。服务上的 `/healthz` 返回 `{"status":"ok"}` 表示进程可用。
[免费实例](https://render.com/docs/free)在无流量 15 分钟后会休眠，重新打开可能需要约一分钟。
休眠、重启和重新部署后请新建房间。

### 自行托管

生产环境必须设置：

```text
SNOWTIME_ENV=production
SNOWTIME_STORAGE_SECRET=<至少 32 个字符的随机密钥>
SNOWTIME_SECURE_COOKIES=true
PORT=8080
```

可选配置：

- `HOST`：监听地址，默认 `0.0.0.0`
- `SNOWTIME_RECONNECT_TIMEOUT`：断线后保留页面状态的秒数，默认 `15`

请继续通过以下入口启动，以确保会话检查和 Cookie 配置生效：

```bash
uv run python -m ui.app
```

服务应位于支持 WebSocket 的 HTTPS 反向代理之后。当前房间注册表是单进程内存
实现，因此只能使用单 worker、单副本；进程重启会清空房间。若要横向扩容，应
先把房间状态、锁和事件通知迁移到 Redis/数据库与跨进程发布订阅。
