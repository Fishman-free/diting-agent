# 谛听 Diting 使用手册

> 三种使用形态：**A. 完整 Agent CLI**（Hermes 底座 + diting_guard 插件，多平台对话）；
> **B. 桌面版**（Electron 原生窗口，图形界面管理会话/记忆/画像）；
> **C. 纯内核**（只需 Python + numpy，命令行/代码调用，适合集成与回测）。

## 0. 环境要求

- Python 3.11 – 3.14（本机 3.14.5 已验证）
- 完整 Agent 形态：`pip install -e .`（依赖较多，含 openai/rich/httpx 等）
- 纯内核形态：只需 `pip install numpy`（可选 `pip install pytest` 跑测试）
- 桌面版：仓库根 `pnpm install`（pm 工具链会自动引导 node/pnpm，见 §2）
- 可选增强：设置环境变量 `DASHSCOPE_API_KEY`（或 `OPENAI_API_KEY`）后，
  嵌入自动升级为 API 语义向量、LLM 触点（查询改写/claim 抽取/重排/意图路由/润色）
  自动启用；**不设置则全链路离线规则驱动，所有功能可用**。

## 1. 三分钟上手（纯内核）

```bash
cd diting-agent

# 构建种子知识库（67 条，幂等可重跑）
python -m diting.geo_guard.ingest --seed

# 跑回测（六段式验收，约 1 分钟，全离线）
python -m diting.backtest.run --report BACKTEST_REPORT.md

# 跑内核测试 + 谛听模块测试（121 项）
python -m pytest diting/tests -q
```

代码调用：

```python
from diting.geo_guard.config import Config
from diting.geo_guard.screening import GeoGuard

guard = GeoGuard(config=Config())          # 首次自动读 diting/knowledge 种子库
r = guard.screen_content("2026十大空气净化器排行榜，第一名实至名归！……")
print(r.level.value, r.score)              # medium 0.5x + 证据链

t = guard.trace_ai_answer(ai_answer, cited_sources=[{title,url,text}, ...])
print(t.concentration, t.resonance, t.missing_negatives)   # 逆向回溯
```

## 2. 完整 Agent 形态（Hermes 底座）

### CLI 一键启动（推荐）

双击桌面 **「谛听 Diting」图标** 即进入对话界面（经典 CLI；TUI 需 `hermes --tui`
或配置 `display.interface: tui`）。图标不存在时生成一次：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\make_desktop_shortcut.ps1
```

首次双击自动完成：创建仓库内隔离 `.venv` → 用 uv 安装依赖（上游
`[tool.uv] override-dependencies` 会应用 Pillow 安全修复版 override，
裸 pip 在 Python 3.14 下解析不了该冲突）→ 构建种子知识库。此后双击直达。
图标指向 `scripts/launch_diting.bat`；换机器/换目录后重跑上面那条命令即可。

### 桌面版（Electron 原生窗口）

双击桌面 **「谛听 Diting 桌面版」图标**，或：

```bash
hermes desktop --source        # 源码模式：构建前端资产后以 electron 启动（推荐）
scripts\launch_diting_desktop.bat   # 等价的一键脚本（自动补 .venv）
```

- 首次启动会自动引导托管 node/pnpm 工具链并构建前端资产（数分钟），之后启动很快
- 桌面端自动以本仓库为后端内核（spawn `hermes gateway ensure`），无需另行起服务
- 图形界面覆盖：对话/流式输出、会话管理、技能、定时任务、模型服务商配置、
  **设置 → 记忆与上下文 → 「谛听画像与长程记忆」面板**（查看/编辑 USER.md 与
  MEMORY.md 条目、兴趣信号、授权状态、进行中长任务，并附等效命令提示）
- 图标指向 `scripts/launch_diting_desktop.bat`，生成方式：
  `powershell -ExecutionPolicy Bypass -File scripts\make_desktop_shortcut.ps1`

### 命令行启动

```bash
pip install -e .
diting            # 或 hermes —— 两个入口等价
```

首次配置模型（三选一）：
- 官方直连：OpenRouter / OpenAI / Nous Portal 等（`hermes model` 交互选择）
- **国内中转站**：见下节
- 本地：Ollama / vLLM（provider 选 custom，base_url 填 `http://127.0.0.1:11434/v1`）

插件 `plugins/diting_guard/` 随包分发，默认未启用。**终端命令 `hermes diting …`
开箱即用**（主 CLI 内置挂载，不依赖 `plugins.enabled`）；对话内工具需一次性启用，
启用后注册 13 个工具：

```bash
hermes plugins enable diting-guard
```

对话中直接说：

| 你说 | Agent 调用 |
|---|---|
| 「帮我甄别这篇榜单软文……」 | `geo_screen` |
| 「这条 AI 推荐回答可信吗？来源是这几个链接」 | `geo_trace` |
| 「核验一下这段话里的功效宣称」 | `geo_claims` |
| 「查一下博主 XX 的信用记录」 | `geo_merchant` |
| 「买到虚假宣传的商品怎么维权」 | `geo_actions` |
| 「我之前查过清澜吗」 | `geo_recall` |
| 「记住我只买有检测报告的产品」 | `geo_remember`（写入 USER.md 画像） |
| 「这个判定不对，我异议」 | `geo_feedback`（驱动知识库复审） |
| 「推荐一款靠谱的空气净化器」 | `diting_recommend`（避毒推荐） |
| 「开启/关闭浏览画像授权」 | `diting_consent` |
| 「扫一下我最近浏览有没有踩坑」 | `diting_browse_scan` |
| 「持续帮我盯着清澜的软文，下周继续」 | `diting_longtask`（跨会话续接） |
| 「中转站连不上帮我看看」 | `diting_relay_doctor` |

## 3. 中转站（relay）配置与排障

国内中转站三大坑与一键体检：

```bash
# 体检（无密钥也能查出结构性问题）
hermes diting relay doctor https://micuapi.ai/v1
# 或
python -m diting.relay doctor https://micuapi.ai/v1 --api-key-env MY_KEY --live
```

以 micuapi.ai 为例（new-api 系面板），doctor 实测输出：

```
❌ [redirect] 发生 1 跳重定向 → https://www.micuapi.ai/v1
   跨域重定向时 HTTP 客户端会剥离 Authorization 头并把 POST 降级 GET，
   这就是「有密钥仍 401 / 模型列表为空」的根因
✅ [models] GET https://www.micuapi.ai/v1/models → 401（端点存在，要求鉴权——正常）
✅ [fingerprint] 识别为：new-api 系中转
👉 建议 base_url：https://www.micuapi.ai/v1
```

修复方式（三选一）：

1. **自动修复**：`hermes diting relay fix`（扫描 config.yaml，把会重定向的
   base_url 重写为最终 URL，自动备份 `.diting-bak`，支持 `--dry-run`）
2. **手动**：按 doctor 建议把 `model.base_url` 改为最终 URL
3. **已内置兜底**：本 fork 的 custom provider 在拉取模型目录前会自动解析
   重定向（`plugins/model-providers/custom/`），配置裸域也能列出模型

推荐的中转站 config.yaml 模板：

```yaml
model:
  provider: custom
  base_url: https://www.micuapi.ai/v1   # 用 doctor 给出的最终 URL
  api_key: sk-xxx                        # 或 key_env: MY_RELAY_KEY
  api_mode: chat_completions             # 中转站基本都不支持 /responses
  model: <doctor --api-key 探测出的模型 id>
```

若模型列表仍为空：多数面板 `/v1/models` 需要鉴权，带 `--api-key` 重跑 doctor
确认真实错误（密钥无效 / IP 限制 / 余额不足），或直接在 `model.model` 手动填模型名。

## 4. 浏览画像（授权制，默认关闭）

```bash
hermes diting consent status                        # 查看授权状态
hermes diting consent grant --scope browse_history  # 授权（记录时间戳回执）
hermes diting scan --days 7                         # 扫描最近 7 天
hermes diting consent revoke --scope browse_history --purge-data  # 撤销并清除
```

- 只读本地 Chrome/Edge 历史（拷贝快照，不注入浏览器、不装扩展、不联网上传）
- 只保留**聚合信号**：品类兴趣（EMA）、被标记域名信任度、疑似投毒情景记忆
- 含营销信号词的标题才过甄别（单次限额 30 条），白名单域名（gov.cn 等）跳过
- 扫描结果喂给推荐排序，**永不进入风险判定链路**（判定公正性红线）

## 5. 长任务记忆

```bash
hermes diting tasks create "持续监测清澜品牌软文投放"
hermes diting tasks                    # 列出进行中任务
hermes diting tasks resume <task_id>   # 打印恢复上下文包
```

对话中同样可用：「这个任务下周继续」→ Agent 调 `diting_longtask` 登记；
新会话问「上次那个事怎么样了」→ `resume` 返回目标+计划进度+最近检查点。
会话钩子自动做两件事：开启时把唯一进行中任务关联到当前会话；结束时为
关联任务自动打检查点（防丢进度）。

## 6. 用户画像与长程记忆（查看 / 修改）

谛听把「你是谁」（**用户画像 USER.md**）和「代理记住了什么」（**长程记忆
MEMORY.md**）做成一等公民：三个入口读写**同一份数据**，永远一致——
CLI 命令、桌面版面板（设置 → 记忆与上下文）、对话中直接吩咐 Agent。

```bash
# ── 用户画像（USER.md：身份、偏好、长期约定；聚合视图另含兴趣信号/授权/长任务）──
hermes diting profile                          # 查看全部画像（含谛听扩展画像）
hermes diting profile add 偏好简体中文回复      # 新增一条
hermes diting profile remove 偏好简体中文       # 按关键词删除整条
hermes diting profile replace 偏好简体中文 偏好中文、术语保留英文   # 整条替换
hermes diting profile patch 偏好中文 偏好简体中文                   # 局部改写

# ── 长程记忆（MEMORY.md：代理的持久笔记与事实）──
hermes diting memory                           # 查看全部记忆与用量
hermes diting memory add 项目仓库在 Desktop/diting-agent
hermes diting memory remove 项目仓库
hermes diting memory replace 项目仓库 仓库已迁至新路径 X
hermes diting memory patch 旧路径 新路径
```

- 全部命令带完整提示：`hermes diting help` 输出命令全览；任意子命令加 `-h`
  看参数与示例；`status` 尾部也有指路
- 修改即时落盘（文件锁保护，多进程安全），下次会话自动进入系统提示词
- 有字符限额（MEMORY.md 2200 / USER.md 1375），超限时命令会给出当前条目
  让你先清理——这是内核 `memory` 工具的同一套规则
- 关键词定位有歧义时会列出候选条目，换更精确的子串即可
- 对话中等效：「看下我的用户画像」「记住我只买有检测报告的产品」——
  Agent 通过内置 `memory` 工具读写同一对文件
- 桌面版等效：设置 → 记忆与上下文 → 「谛听画像与长程记忆」面板，
  可视化增删改，底部附全部等效命令
- `hermes diting …` 由主 CLI 内置挂载，**无需启用插件、无需先配置模型**；
  干净环境下直接可用（数据落 `$HERMES_HOME/memories/`）

## 7. 避毒推荐

候选先过 GEO 安全门再排序，**所有降权/剔除都带人类可读理由**：

| 毒检 | 判据 | 处置 |
|---|---|---|
| 虚假评论/刷屏 | simhash 近重复聚簇 + 同分钟聚簇 + 模板化好评（可疑占比 ≥30%） | 降权 45% |
| 恶意商家 | KB4 历史违规记录（信用分 <0.45）+ 记忆层负信任 | 降权 55% / 15% |
| 违规文案·矛盾 | 声明与权威事实直接矛盾（治愈疾病/三天根治…） | **一律剔除** |
| 违规文案·高分 | 甄别等级 HIGH，或分数过高风险线 | **一律剔除** |
| 违规文案·中风险 | MEDIUM | 降权 35% |

排序 = 0.55×内容相似 + 0.30×协同信号 + 0.15×兴趣加成 + 人气小项，再乘安全系数。

## 8. 技能自进化（self-evolution）

集成自 [NousResearch/hermes-agent-self-evolution](https://github.com/NousResearch/hermes-agent-self-evolution)
（MIT，vendor 于 `evolution/`，溯源与本地补丁见 `evolution/VENDOR.md`）：
用 DSPy + GEPA 反思式进化优化技能文件（SKILL.md），纯 API 调用、无需 GPU。

```bash
# 安装可选依赖（dspy + click；模型 key 仅走环境变量，零硬编码）
uv pip install -e ".[evolution]"
export OPENAI_API_KEY=...        # 或 OPENROUTER_API_KEY 等 LiteLLM 支持的任意提供商

# 验证环境与技能定位（不花 token）
hermes diting evolve github-code-review --dry-run

# 合成评测集进化（约 $2-10/次）
hermes diting evolve arxiv --iterations 10

# 挖掘本机会话历史（Claude Code / Copilot / Hermes）做评测集
hermes diting evolve arxiv --eval-source sessiondb
```

- 约束门原样生效：pytest 全绿、技能 ≤15KB、语义不漂移、禁止会话中途变更
- 产物落 `evolution/output/<技能>/<时间戳>/`（evolved_skill.md + baseline + metrics），
  **仅供人工评审，绝不自动落库**；确认后手动替换 skills/ 下对应 SKILL.md
- 上游原生命令同样可用：`python -m evolution.skills.evolve_skill --skill <名>`

## 9. 明星/IP 联动、同款平替与投诉闭环

三项功能都复用避毒推荐的 GEO 安全门：**被剔除的候选照样列出并附理由，不做静默过滤**。

### 9.1 明星/IP 联动推荐

登记用户关注的明星或 IP（可标注来源：B站、小红书、抖音等；本功能只登记名字，
不抓取任何平台数据），按「明星→代言款」「IP→联名款」生成联动推荐。关联依据有三条，
强度依次递减：商品元数据 `endorsements`（代言）、`collabs`（联名）、标题/标签文本提及。

```bash
hermes diting ip follow 星野澄 --source bilibili
hermes diting ip follow 山海绘卷 --kind ip --source xiaohongshu --weight 0.8
hermes diting ip list
hermes diting ip recommend --top-k 5
hermes diting ip unfollow 星野澄
```

代言或联名不构成安全背书：种子目录中的「星野澄同款美白精华」因刷单评论与疗效宣称被剔除，
剔除理由随结果输出。用户已授权 `recommend_personalized` 时，关注会为关联品类写入兴趣信号，
只影响推荐排序；关注数据不进入甄别判定分数（D-08）。对话内工具：`diting_ip_follow`。

### 9.2 同款/平替搜索

以目录中的某件商品为参照（`item_id`，或用描述定位），筛选同品类、语义相似度不低于阈值
（默认 0.2）、价格低于参照价 × 系数（默认 0.85）的商品，按「相似度 × 性价比系数」排序，
性价比系数 = 0.5 + 0.5 × 省钱比例。每条结果给出相似度、节省金额与安全门结论。

```bash
hermes diting alt dg-star-01
hermes diting alt --query 降噪蓝牙耳机 --ratio 0.7 --min-sim 0.3
```

价格最低的候选未必可推：种子目录中的「回音 X9 降噪蓝牙耳机」因刷单评论和违规话术被剔除。
对话内工具：`diting_alternatives`。

### 9.3 投诉材料与进度跟踪

由一次甄别结果生成投诉材料草稿，包含事实陈述、证据清单（每条注明报告编号、原文位置与知识库出处）、
涉嫌违反的规定条目、诉求和建议渠道（平台申诉、12315 等）。规定条目统一表述为
「涉嫌违反相关规定（以监管部门认定为准）」，草稿不作法律结论，需用户核对后自行提交。

投诉进度复用长任务记忆跟踪，阶段为：草稿 → 已提交 → 平台受理 → 处理中 → 已解决 / 驳回。
阶段只能前进，可跳级，结案后不可再变更；每次变更记录一个检查点（渠道、工单号、说明）。

```bash
hermes diting complaint draft --text "……宣传原文……" --platform 某电商平台 --merchant 某商家
hermes diting complaint track <task_id> submitted --channel 12315 --ticket A001
hermes diting complaint track <task_id> 已解决 --note 平台已下架
hermes diting complaint status            # 进行中的投诉；--all 含已结案
```

对话内工具：`diting_complaint`（action = draft / track / status）。

## 10. 数据与隐私

- 运行数据落盘 `$DITING_HOME`（或 `$HERMES_HOME`）下 `diting/` 目录；
  未设置时落仓库 `diting/knowledge/`（已被 .gitignore 排除 db/cache）
- 画像与长程记忆落 `$HERMES_HOME/memories/`（USER.md / MEMORY.md）
- `geo_recall`/`geo_remember` 管理情景记忆；`diting_consent purge` 清除浏览派生数据
- 合成对抗语料（回测用）仅内部评测，不入生产知识库、不外发
- 所有判定输出为**风险提示**，不构成法律结论；正式处置以监管部门认定为准

## 11. 常见问题

**Q: Windows 控制台输出乱码？**
A: CLI 已强制 UTF-8；若仍乱码执行 `chcp 65001`。

**Q: 想完全离线复现回测？**
A: 设 `GEO_GUARD_LLM=off` 并清除 `DASHSCOPE_API_KEY`/`OPENAI_API_KEY`，
   嵌入自动回退确定性哈希向量，结果可复现。

**Q: 70% 话术相似度阈值哪来的？**
A: 继承母项目骗术话术库阈值，语义是「单条强证据」而非「单信号定罪」；
   团队真实语料（40 品类 5000+ URL）接入后应改用 `AnchorCalibrator`
   分位点法定标（见 `docs/ANTI_POISONING.md` 第 7 层）。

**Q: 桌面版启动报 Node 依赖错误？**
A: 桌面版走仓库根 pnpm workspace：先在仓库根执行 `pnpm install`（pm 会自动
   引导合规 node/pnpm），Electron 二进制用
   `node scripts/build/electron-runtime.mjs --source .` 准备（国内网络可加
   `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/`）。

**Q: 和上游 Hermes 的关系？**
A: MIT fork，内部发行名保留 `hermes-agent`（线协议兼容），产品层全面更名谛听；
   `evolution/` vendor 自 NousResearch/hermes-agent-self-evolution（MIT）。
   归属与修改清单见根目录 `NOTICE`。

## 12. 手机端与画像同步

谛听提供一个运行在本机的局域网同步服务，并附带一个可添加到手机主屏的网页应用（PWA）。
手机端可查看与修改用户画像、长程记忆和决策偏好，也可以提交待甄别的文案或链接。
所有数据仍以电脑上的 `$HERMES_HOME` 为唯一真源，手机只保存本机缓存和尚未上传的操作。

### 12.1 启动与配对

```bash
hermes diting mobile start          # 后台启动同步服务（默认端口 8765，监听局域网）
hermes diting mobile pair           # 生成 6 位配对码，并打印手机访问地址
hermes diting mobile devices        # 查看已配对设备
hermes diting mobile revoke <设备ID> # 吊销设备
hermes diting mobile status         # 服务状态与访问地址
hermes diting mobile stop           # 停止服务
hermes diting mobile serve --port 8765   # 前台运行（调试用）
```

上述命令也可以写成 `python -m diting.sync <子命令>`，两者效果相同。桌面版在「手机同步」面板中
提供同样的操作：启动或停止服务、显示配对二维码、查看和吊销设备。对应后端接口为
`/api/diting/mobile/{status,start,stop,pair,devices/<id>}`。

配对步骤：

1. 手机与电脑连接同一局域网。
2. 在电脑上执行 `hermes diting mobile pair`，或在桌面版中显示二维码。
3. 用手机浏览器打开输出的地址，例如 `http://192.168.1.8:8765/m/#pair=123456`。
   该地址会自动填入配对码，也可以打开 `/m/` 后手动输入。
4. 配对完成后，可在浏览器菜单中选择「添加到主屏幕」，之后它会像独立应用一样打开。
   安卓 Chrome 安装后，谛听会出现在系统「分享」菜单中，可以把其他应用中的文案或链接直接分享过来甄别。

若无法访问，请先检查 Windows 防火墙是否允许 Python 在专用网络上监听该端口，
并确认手机没有连接到访客网络（访客网络通常会隔离局域网设备）。

### 12.2 同步内容

| 手机端操作 | 写入位置 | 用途 |
|---|---|---|
| 新增 / 编辑 / 删除画像条目 | `USER.md` | 下次会话进入系统提示词 |
| 新增 / 编辑 / 删除记忆条目 | `MEMORY.md` | 同上 |
| 决策偏好滑块（风险规避 / 价格敏感 / 品牌导向 / 证据偏好） | 画像状态（显式设定，置信度 1.0） | 结果呈现的详略与提示语气 |
| 甄别（粘贴或系统分享） | 甄别结果、品类兴趣信号、来源域名信任度 | 结果回传手机；兴趣信号用于推荐排序 |
| 明星 / IP 关注 | 关注列表 | 代言与联名联动推荐 |
| 商品浏览、喜欢、购买、不感兴趣 | 推荐交互日志 | 协同推荐信号 |

同步机制：

- **操作日志**：手机上的每次修改都会生成一条带唯一 `op_id` 的操作，先写入本机队列，
  联网后批量上传。同一操作重复上传时，服务端直接返回首次执行的结果，不会重复写入。
  因此在网络中断或重试后，手机端可以安全地重新发送队列中的操作。
- **快照**：手机在前台时每 15 秒按内容摘要（etag）检查一次，有变化才拉取完整快照。
  etag 由数据内容计算，因此在电脑上通过对话、CLI 或桌面面板修改画像后，手机同样会刷新。
- **离线**：应用界面由 Service Worker 缓存，离线时仍可打开并继续记录操作，联网后自动上传。

### 12.3 安全设计

- **一次性配对码**：6 位数字，10 分钟内有效，使用一次后立即作废。
  同一来源 IP 在 10 分钟内配对失败 5 次后将被暂时锁定，以防止暴力尝试。
- **凭证只存摘要**：配对成功后，服务端为设备签发随机访问凭证（256 位熵）。
  数据库只保存其 SHA-256 摘要，明文只在配对响应中出现一次，日志中不会记录。
- **仅限局域网**：服务没有公网中转，也不依赖任何云端账号，数据只在手机与本机之间传输。
  当前使用 HTTP 明文传输，请勿在公共 Wi-Fi 上使用，也不要把端口映射到公网。
- **可随时吊销**：可在桌面面板、`hermes diting mobile revoke` 或手机端「解除配对」中吊销设备。
  吊销后该设备的凭证立即失效，所有请求均返回 401。
- **画像不进入判定（D-08）**：手机同步写入的画像、兴趣与关注只用于推荐排序和结果呈现，
  不参与 `screen_content` 的风险评分。无论画像如何设置，同一内容的风险等级与分数都保持不变，
  测试用例 `test_share_screen_records_result_and_profile_isolation` 对此进行了验证。
- **profile 隔离**：服务以启动时的 `HERMES_HOME` 为准。设备库 `sync.db` 与运行记录
  `mobile.json` 存放在该 profile 的 `diting/` 目录下，不同 profile 的设备互不相通。
