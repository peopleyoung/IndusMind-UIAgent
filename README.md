# IndusMind 视觉检测平台

工业视觉检测运行时 + A2UI 自然语言编排看板。后端直接执行 `.improject` 方案，通过 REST API 与 WebSocket 向前端推送 A2UI v1.0 消息；前端使用 React + `@a2ui/react` 渲染可拖拽微调的自由画布，并支持发版进入实时监控模式。

## 目录结构

```text
UIAgent/
├── backend/                        # Python 后端子工程（可独立打包安装）
│   ├── indusmind/
│   │   ├── cli.py                  # CLI 参数、依赖装配、服务启动入口
│   │   ├── core/                   # 根路径发现（paths.py）、配置加载（config.py）
│   │   ├── engine/                 # 方案导入、执行内核、算子、数据队列、TCP 通讯
│   │   ├── agent/                  # OpenAI 兼容流式客户端、布局 Agent、对话编排服务
│   │   ├── a2ui/                   # Intent -> A2UI v1.0 编译器
│   │   └── server/                 # 传输与状态层：app（装配）、hub（状态/WS）、http（REST/静态资源）、params
│   ├── tests/                      # pytest 单元与集成测试（上传测试写入临时目录）
│   ├── main.py                     # 直接运行入口：python backend/main.py
│   ├── requirements.txt            # 后端运行时依赖（含 Python 版本标记）
│   ├── requirements-dev.txt        # 测试/打包依赖（-r 引用运行时依赖）
│   ├── setup.py / setup.cfg        # setuptools 打包配置（提供 indusmind-server 命令）
│   └── pyproject.toml
├── frontend/                       # 前端子工程（React 18 + TypeScript + Vite）
│   ├── src/
│   │   ├── api/client.ts           # 统一 HTTP API 与运行时配置获取
│   │   ├── ws/bridge.ts            # WebSocket 客户端：地址自动推导、断线重连、离线消息队列
│   │   ├── catalog/                # A2UI 工业视觉自定义组件目录与自由画布
│   │   ├── components/             # 参数面板等业务组件
│   │   ├── App.tsx                 # 页面骨架、对话流式渲染、模式切换
│   │   └── styles.css
│   ├── vite.config.ts              # 开发代理：/api -> 8080，/ws -> 8765
│   └── package.json
├── config/
│   ├── config.json                 # 本地运行配置（含私有 api_key，不入库）
│   └── config.example.json         # 脱敏配置模板
├── requirements.txt / requirements-dev.txt  # 根目录依赖入口（引用 backend/ 清单）
├── scripts/
│   ├── start.ps1                   # 生产模式一键构建并启动（8080）
│   ├── dev.ps1                     # 开发模式一键启动后端 + Vite（5173）
│   ├── run_server.py               # 旧入口兼容包装
│   └── generate_test_images.py     # 生成测试图像到 testdata/images
├── testdata/                       # 测试图像目录
├── uploaded_projects/              # 运行时上传的方案文件（不入库）
├── data/                         # 运行时持久化数据：chat_history.json 对话记录（最多保留最近 100 条，不入库）
└── pytest.ini                      # pytest 配置（testpaths = backend/tests）
```

## 依赖安装与环境要求

- Python 3.7+（当前代码兼容 Python 3.7），Node.js 18+ 与 npm 9+（版本约束同步声明在 `frontend/package.json` 的 `engines`）
- 前端依赖锁定在 `frontend/package-lock.json`（与 `package.json` 同步，支持 `npm ci` 可复现安装）

```bash
# 后端运行时依赖（在仓库根目录执行，也可 cd backend 后执行）
pip install -r requirements.txt

# 后端开发与测试依赖（含 pytest）
pip install -r requirements-dev.txt

# 前端依赖（推荐用锁文件安装）
cd frontend && npm ci
```

## 快速开始

### 1. 配置

复制 `config/config.example.json` 为 `config/config.json`（或直接使用现有配置），填写方案路径 `project_file`、路径映射 `path_mappings`、TCP 与 OpenAI 兼容接口 `openai`。

`openai` 支持环境变量覆盖：`OPENAI_BASE_URL`、`OPENAI_API_KEY`、`OPENAI_MODEL`。也可用 `INDUSMIND_CONFIG` 指定其它配置文件路径、`INDUSMIND_HOME` 指定项目根目录。

### 2. 生产模式（推荐，单进程托管 API、WS 与前端静态资源）

```powershell
# 一键构建并启动
powershell -ExecutionPolicy Bypass -File scripts/start.ps1

# 或手动执行
cd frontend; npm ci; npm run build; cd ..
python backend/main.py --http-port 8080 --ws-port 8765 --tcp-port 5000
```

打开 `http://127.0.0.1:8080/`。生产模式下前端会从 `/api/config` 获取 WebSocket 端口并自动连接 `ws://<当前主机>:<wsPort>`。

### 3. 前端联调开发模式（Vite 热更新 + 代理）

```powershell
# 方式一：一键启动后端与 Vite
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1

# 方式二：分别启动
python backend/main.py
cd frontend; npm run dev
```

打开 `http://127.0.0.1:5173/`。开发模式下 `/api` 与 `/ws` 均由 Vite 代理到后端。

### 前端 WS 地址优先级

1. URL 参数外的显式覆盖：`wsBridge.urlOverride`
2. 环境变量 `VITE_WS_URL`（见 `frontend/.env.example`）
3. Vite 开发模式：`ws(s)://<location.host>/ws`（走 `/ws` 代理）
4. 生产模式：`ws(s)://<location.hostname>:<wsPort>`（`wsPort` 来自 `/api/config`，默认 8765）

## 后端打包安装（可选）

```bash
pip install -r backend/requirements.txt
pip install --no-build-isolation -e ./backend
indusmind-server --http-port 8080 --ws-port 8765
```

## 测试

```bash
# 后端单元 + 集成测试（从项目根目录执行）
python -m pytest

# 前端类型检查与生产构建
cd frontend && npm run build
```

## 主要接口与协议

- `GET /api/health`：健康检查与当前 surfaceId
- `GET /api/config`：运行时公开配置（`wsPort`、`version`）
- `GET /api/manifest`：方案流程与节点清单
- `GET /api/params`：节点参数定义与当前值
- `GET /api/project_info`：当前方案名称、流程名、监控模式
- `GET /api/frames/<id>.jpg`：运行产物 JPEG 图像
- `POST /api/upload?filename=xxx.improject`：上传并热切换方案
- WebSocket（默认 8765）：双向 JSON 信封
  - 下行：`a2ui`（A2UI 消息批次）、`catalog`、`project_info`、`monitor_state`、`chat_delta`、`chat_done`、`chat_reply`、`chat_history`、`toast`、`error`、`params_changed`、`pong`
  - 上行：`chat`（含 `text`、`chatId`）、`run_flow`、`set_param` / `set_params`、`reset_params`、`set_widget_boxes`、`edit_widget`、`set_intent`、`publish_monitor`、`set_auto_run`、`tcp_trigger`、`clear_chat`、`ping`

## 对话记录持久化

服务端默认将对话记录原子写入 `data/chat_history.json`（路径可通过环境变量 `INDUSMIND_CHAT_HISTORY` 或 CLI 参数 `--chat-history-file` 覆盖）。每次 WebSocket 连接/重连建立时会收到 `chat_history` 快照并恢复气泡，因此刷新页面或重启后端都不会丢失；点击「对话编排」页签右侧「清空」可发送 `clear_chat` 清空内存与磁盘记录。
