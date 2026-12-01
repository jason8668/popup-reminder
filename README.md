# 弹框提醒 · 跨国版（v2）

两台电脑，一台在中国（Jason，Mac）、一台在马来西亚（Dr.Lou，Windows），互相弹小框提醒。
两端各装同一个客户端，都只向外连一台中转服务器（放自行车开发 ECS 上），
中转只转发、不存内容，不用改防火墙、不用开端口。

```
Jason 的 Mac ──→ 中转服务器（ECS 36.139.118.227，端口 8901） ──→ Dr.Lou 的 Windows
Dr.Lou 的 Windows ──→ 中转服务器 ──→ Jason 的 Mac
```

## 文件

| 文件 | 说明 |
|---|---|
| `relay.py` | 中转服务器，纯 Python 标准库，放 ECS 上跑 |
| `setup_relay.py` | 生成中转配置（口令），只在没有时生成 |
| `relay_config.example.json` | 中转配置样例（口令是占位符，别直接用） |
| `client.py` | 客户端，纯 Python 标准库，Mac / Windows 通用 |
| `config.example.json` | Jason 的客户端配置样例 |
| `config.lou.example.json` | Dr.Lou 的客户端配置样例 |
| `avatar-jason-small.gif` | Jason 的大头动图 |
| `avatar-lou-small.gif` | Dr.Lou 的大头动图 |
| `test_e2e.py` | 端到端测试（需中转先起在本地 8901，`xvfb-run -a python3 test_e2e.py`） |

设计预览页（已确认）：弹框提醒设计（artifact）。

## 功能（按确认的设计稿）

- **发送窗口**：对方（头像 + 在线/离线）、标题、内容、[直接弹] [定时弹]、定时时间 + 确认定时、定时列表（可取消）、记录、连接状态。
- **弹框**：屏幕中间正上方、置顶、半透明白卡、发件人大头动图头像、内容、回复框、[知道了] [稍后 10 分钟]、右上角 ×，弹出时响一声。
- **回执**：对方点知道了 / 稍后 / 回一句话，原路返回，记进发送方的记录。
- **稍后**：对方点“稍后 10 分钟”，发送方这边 10 分钟后自动再弹一次。
- **定时**：定时存在自己电脑上，到点自动发（软件要开着）。
- **离线**：对方不在线时中转暂存 30 分钟，对方一上线就弹；超过 30 分钟没送达，中转回告发送方“未送达”。
- **多条提醒**：一次来多条会排队，一条一条弹。

## 部署步骤

### 1. 中转服务器（ECS 36.139.118.227 上）

```
cd /opt/popup-relay && git pull && python3 setup_relay.py && nohup python3 relay.py > relay.log 2>&1 &
```

第一次部署（目录还不存在时）先拉代码：

```
git clone https://github.com/jason8668/popup-reminder.git /opt/popup-relay
```

然后进目录跑 `setup_relay.py` 生成口令（只生成一次，已有不覆盖），
再以后台方式启动。安全组放行 **TCP 8901**（入方向）。中转只认配置里的两个口令，别人连不上。

查看中转是否在跑：

```
curl -s http://127.0.0.1:8901/ping
```

### 2. 客户端（两台电脑各装一份）

- **Mac（Jason）**：自带 Python 3，直接跑。
- **Windows（Dr.Lou）**：去 python.org 装 Python 3，安装时勾上 **Add Python to PATH**。

把整个文件夹拷过去，改 `config.json`：

- Jason：复制 `config.example.json` 为 `config.json`，填 `relay_url`（`http://36.139.118.227:8901`）和 `my_token`（中转上 Jason 的口令）。
- Dr.Lou：复制 `config.lou.example.json` 为 `config.json`，填 `relay_url` 和 `my_token`（中转上 Dr.Lou 的口令）。

启动：

```
python3 client.py
```

### 3. 试一下

- 一边写一句点「直接弹」，另一边屏幕上方应立刻弹出。
- 对方点「知道了」，发送方记录里出现“Dr.Lou：知道了”。
- 对方关掉软件再发一条，对方重新打开后应立刻弹出（30 分钟内）。

## 已实测（2026-12-01 本机）

端到端 7/7 通过：对方发来 → 弹框出现 → 点知道了 → 回执到达；直接弹对方收到；
定时加入列表 → 到点对方收到；对方点稍后 → 10 分钟后自动重弹。
中转接口另测过：错误口令拒绝、离线暂存、超时未送达回告、重启后队列不丢。
截图核过主窗口和弹框：头像是干净大头动图、时间不被 × 挡住。

## 注意

- **软件要开着**才能收提醒、才能到点发定时。关掉就收不到（中转只暂存 30 分钟）。
- **口令**：`setup_relay.py` 生成的两个口令只在 ECS 上显示一次，分别填进两边客户端；
  丢了就到 ECS 上再跑一次 `python3 setup_relay.py`，它会显示现有口令（不重建）。
- 弹框是半透明白卡（Windows 下圆角）。Python 标准库做不出 iPhone 那种真毛玻璃模糊，
  真要模糊效果得换原生开发，以后再说。
- 中转重启不丢暂存的消息（存在 `relay_state.json`）。
- 以后 Dr.Lou 不想装 Python，可以再打包成 Windows 的 .exe（PyInstaller），现在先跑通。
- 局域网旧版在 `../popup_reminder.py`（已被本版取代，不用它）。
