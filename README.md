# SpirePilot · 游戏 CLI、单人 AI 训练与局域网合作

在浏览器里操作本机安装的《杀戮尖塔 2》。单人模式支持自己玩、观看 AI、托管到下一次选牌。2–4 人房间通过局域网邀请朋友，每人一个角色，空位可由本地 AI 补齐。AI 使用随附的单人权重，所有推理和训练在房主电脑上进行。

`main` 包含 CLI、浏览器房间、单人训练框架和默认权重。`ai/pomdp-mcts` 用于后续训练和搜索实验。六个职业各有过渡专家和流派专家，开局后的抓牌、删牌和遗物会改变专家权重。战斗搜索只使用玩家能看到的信息，整局单向推进。详见[单人训练指南](TRAINING.md)。

本项目独立实现了房间、浏览器界面、AI、终端和 C# 适配器。游戏规则由房主本机安装的游戏程序集执行。项目不包含游戏程序、卡图、音频或本地化资源。使用前请准备自己有权使用的游戏安装。

## 从源码开始

先安装 Git 和 [uv](https://docs.astral.sh/uv/)。以下命令在 macOS 终端和 Windows PowerShell 中通用。只查看模型或运行默认单元测试时，无需游戏和 .NET。

```sh
git clone https://github.com/ChtJT/SpirePilot.git
cd SpirePilot
uv run --locked -m spirepilot.ai info --hero Regent
uv run --locked -m unittest discover -s tests -q
```

实际对局和训练需要房主安装游戏。源码首次构建适配器还需要 64 位 .NET SDK 10 或 11。运行 `doctor` 检查游戏版本并启动一次临时对局。随后可以用终端手动操作，或让 AI 自动跑一局。

```sh
uv run --locked -m spirepilot doctor
uv run --locked -m spirepilot play --hero Regent --seed PILOT
uv run --locked -m spirepilot auto --hero Regent --seed PILOT --ai hybrid
```

### 微调抓牌偏好

下面的例子从默认模型开始，六个职业各跑 4 局，再用新种子和原模型做配对评估。输出保存在本机 `.local/`，不会替换默认权重。重复实验时请更换输出目录和种子前缀。

```sh
uv run --locked -m spirepilot.ai train --preferences --init spirepilot/ai/weights.json --episodes 24 --jobs 2 --group 12 --simulations 768 --prefix FIRST-TRAIN --save-every 12 --output .local/first/prefs.json --results .local/first/runs.csv --metrics .local/first/metrics.csv
uv run --locked -m spirepilot.ai evaluate --model .local/first/prefs.json --against spirepilot/ai/weights.json --strategies hybrid --runs 2 --simulations 768 --prefix FIRST-CHECK --csv .local/first/eval.csv
uv run --locked -m spirepilot room --seats 1 --model .local/first/prefs.json --open
```

这个短实验适合检查流程。判断强度请使用更多独立种子。仓库内的 `spirepilot/ai/weights.json` 可用于推理和初始化新训练。个人训练记录、优化器快照和已编译的程序集不随仓库分发。

## 开浏览器房间

1. 房主使用上面的源码目录，或完整解压自行构建的 `SpirePilot-AI.zip`，保留 `prebuilt-ai` 和 `spirepilot` 目录。项目使用 uv 固定 Python 3.14，无第三方 Python 依赖。已有独立 Python 3.10 或更新版本也可直接运行。请选择与游戏架构匹配的 64 位 Python。
2. Mac 双击 `Start.command`，Windows 双击 `Start.cmd`。按回车默认开启单人房间。选择角色和 AI 策略后，可自行操作或观看 AI。「托管到下次选牌」会在下一次卡牌奖励时归还控制权。单人默认只监听本机。
3. 多人时输入 2、3 或 4，人数包含 AI。房主填写昵称、选角色并点「房主入座」。浏览器没有自动打开时，用终端里的「房主专用」地址。
4. 把 **邀请链接** 或二维码发给同一局域网的朋友。队友只用浏览器，无需下载此工具。房主可为每个空位设置职业和策略，直接一人带三个 AI 开局。朋友稍后加入时，可以接手其中的角色。
5. 整局保持房主的终端窗口运行。结算后点「返回房间」可保留已入座的玩家并换一个种子。

便携包会优先使用游戏自带的 .NET 运行时。无需单独安装 .NET SDK。源码仓库不跟踪编译产物，首次从源码运行需要 .NET SDK 10 或 11。

### 也可以从终端启动

两个启动脚本均优先使用 uv。在项目目录运行以下命令，Mac 与 Windows 通用。首次运行会在当前项目创建独立的 `.venv`，无需手动激活。uv 若找不到 Python 3.14，首次可能需要联网下载解释器。已安装相应版本的电脑可使用 `uv run --offline --locked`。

```sh
uv run --locked -m spirepilot doctor
uv run --locked -m spirepilot room --seats 1 --open
uv run --locked -m spirepilot auto --hero Regent --seed PILOT
```

已有 uv 管理的 3.12 或 3.13 时，也可以用 `uv run --python 3.13 -m spirepilot doctor` 指定版本。直接运行 `python3` 用的是当前终端的解释器，未必来自 uv。苹果开发工具附带的系统 Python 在本机测试时无法载入游戏，请选 uv 或独立 Python。

**没有 uv 时**，Mac 可以使用独立的 Python。在包含本说明的目录中运行。Mac 若没有执行权限，可用 `sh Start.command`。

```sh
python3 -m spirepilot doctor
python3 -m spirepilot room --seats 3 --open
```

Windows 在 PowerShell 或命令提示符中运行以下命令。如果没有 `py` 启动器，可用 `python` 替代 `py -3`。

```powershell
py -3 -m spirepilot doctor
py -3 -m spirepilot room --seats 3 --open
```

`doctor` 会定位游戏、启动一个临时单人进程并读取第一次决策。输出中的 `runtime` 为 `game` 时使用游戏自带运行时。若自动定位失败，用 `--game` 指定安装根目录、Mac 的 .app 或包含 `sts2.dll` 的数据目录。也可以设置环境变量 `STS2_DIR`。

```powershell
py -3 -m spirepilot room --game "D:\SteamLibrary\steamapps\common\Slay the Spire 2" --seats 4 --open
```

## 合作方式

- 每个席位有自己的生命、格挡、能量、手牌、牌组、遗物、药水与金币。队伍共享路线和敌人。所有队员可以看到当前决策，只有行动者能提交。
- 战斗时每人轮流操作一次。选择「结束回合」后，这个角色暂时停止行动。全员结束后敌人行动。游戏授予的额外回合仅交给对应角色。回合结束时，若多名玩家需要选牌，选择会交给对应卡牌的持有者。
- 牌面基础数值受状态影响时，界面会显示游戏预览的伤害或格挡。多目标攻击请点选目标编号，实际结算还可能受到连锁效果影响。
- 路线由存活角色轮流决定。数字对应下方按钮，路线图从下往上展示接下来最多五排可达房间。个人事件、商店、营地、选牌和宝箱按角色依次处理。
- 共享事件由队伍投票，票数最多的选项生效。平票时按本层领队起始的投票顺序决定。若全队只有一个可用选项，由领队确认一次。
- 水晶球事件可选「范围」或「单格」。点选迷雾格子预览，再点「揭开」提交。奖励和次数由游戏计算，已揭开的信息会同步给队友。
- 点「托管」让本地 AI 操作自己的角色，点「接管」恢复手动。默认 `hybrid` 组合了单人训练的 PPO 流派专家和战斗 MCTS。也可以逐席切换为 `ppo`、`mcts` 或 `heuristic`。无需模型服务或 API 密钥。多人沿用单人权重，未对团队配合单独训练。
- 房主可以给掉线的队友开启托管。约 12 秒没有刷新状态会显示离线，席位仍然保留。用原浏览器、相同地址重开链接可回到原席位。无痕窗口或清空站点数据会丢失凭证。
- 朋友晚到时，使用同一邀请链接即可接手无人认领的 AI 角色，继承其进度。主动「离座」会释放席位并交给 AI。房主也可释放已离线的客人席位。每名玩家使用独立的浏览器用户配置或设备。
- 关闭启动器或按下 Ctrl+C 会结束服务。刷新重连需要原房主进程仍在运行。打算下次继续时，请先保存进度。

## 保存与继续

1. 在等待玩家选择时，房主点「保存进度」下载 JSON 文件。文件包含角色顺序、种子、版本、语言、进阶等级、每步选择及局面校验值，不含昵称或房间凭证。
2. 下次用相同人数、游戏版本、进阶等级和语言开房。房主入座后点「导入进度文件」。房主固定为 P1，所有角色按保存时的席位顺序还原。可以先导入，再发送新邀请，让队友选择对应席位。
3. 点「恢复并继续」。主机会从种子重新执行保存的操作并核对每一步。若游戏更新或随机事件造成局面不同，恢复会停止并报告差异。请保留原文件。
4. 进度文件仅用于本工具，无法在原版客户端中载入。服务器不会自动备份。浏览器下载的 JSON 与终端的 JSONL 回放记录用途不同。

保存和恢复属于手动房间功能。AI 训练、评估和搜索均单向推进。续训文件中只保存模型、训练配置、统计与优化器状态。

## 网络和隐私

房主专用链接包含管理凭证，请只分享「邀请链接」或对应的二维码。二维码直接在浏览器里生成。席位凭证保存在本地浏览器。局域网服务使用普通 HTTP，无传输加密，请只在可信网络使用，不要转发到公网。

- 朋友打不开页面时，确认两台设备在同一个可互访的网络，防火墙允许该程序在私有网络收取连接。访客 Wi-Fi 若开启客户端隔离，设备之间可能无法访问。
- 终端若只显示 `127.0.0.1`，该地址只能在房主电脑使用。多网卡或 VPN 环境可显式绑定房主的局域网 IPv4。下面的 IP 需要换成房主实际地址。
- 默认端口为 8765。端口被占用时改用 `--port 8766` 或 `--port 0` 让系统分配空闲端口。

```sh
uv run -m spirepilot room --bind 192.168.1.25 --port 8766 --seats 4 --seed WEEKEND --open
```

## 终端与本地 AI

```sh
uv run -m spirepilot play --hero Silent --seed DEMO
uv run -m spirepilot play --hero Ironclad,Silent --lang en
uv run -m spirepilot auto --hero Defect,Regent --seed TEST --runs 3 --record runs.jsonl
uv run -m spirepilot replay runs.jsonl
```

可用角色为 `Ironclad`、`Silent`、`Defect`、`Regent`、`Necrobinder`、`Fool`。用英文逗号分隔 1–4 个角色。终端手动模式由同一终端轮流操作所有角色。`--lang en` 切换游戏文本与终端提示，浏览器界面保留中文。`--ascension` 取 0–10，默认 0。`--limit` 默认为 12,000 步。每位角色的每次选择计一步。

`room` 和 `auto` 支持 `--model 路径`、`--ai hybrid` 和 `--simulations 1536`。省略 `--model` 使用 `spirepilot/ai/weights.json`。`room` 命令不传 `--seats` 时创建 4 人房间，双击启动器的回车默认值为单人。

| 输入 | 用途 |
| --- | --- |
| `1` 或 `1,3` | 按显示编号选择，支持中文逗号 |
| `e`、`s`、`leave` | 结束回合、允许时跳过、离开商店 |
| `deck`、`relics`、`potions` | 查看牌组、遗物、药水 |
| `party`、`map`、`show` | 查看队友、最近一次路线图、当前决策 |
| `F6`、`s F6` | 水晶球中选择范围或单格，坐标按列、行输入 |
| `?`、`q` | 帮助、退出 |

`--record` 只创建新文件，已存在的同名文件会受到保护。记录包含每步的状态和选择，可能含有本地游戏文本，请妥善保存。`replay` 逐步打印记录，无需安装游戏，也不会恢复可继续操作的存档。

## 实现和边界

- 本工具使用独立的本地游戏进程和内存存档。不会启动 Steam 联机大厅、载入现有进度或写回正式存档。使用测试环境的全解锁状态，跳过模组加载。多人由房主的单个游戏实例统一结算，房间轮换规则与官方联机存在差异。
- 适配器和训练使用 Steam 的 [Beta v0.115.0](https://store.steampowered.com/news/app/2868840/view/737064457493021249)，分支 `public-beta`，Build `27301894`。启动前用 `doctor` 核对本机版本和构建号。游戏更新可能改变内部接口，必要时需重新构建或更新适配器。已在 macOS Apple Silicon 与 Windows x64 上验证便携运行、完整对局和单人训练。
- 少数动态说明可能留空。音效和特效不播放。战斗、事件和小游戏展示游戏结算所需的信息。
- 战斗后的金币、可携带的药水和部分奖励自动领取，选牌可手动完成。浏览器服务不提供公开匹配或原版联机互通。

## 开发与验证

| 路径 | 职责 |
| --- | --- |
| `spirepilot/room.py`、`server.py` | 认证、席位、轮次、AI 托管、HTTP 静态资源 |
| `spirepilot/web/` | 原生 HTML、CSS、JavaScript 与 SVG 界面 |
| `spirepilot/client.py`、`policy.py` | 子进程通信、动作校验、本地决策 |
| `spirepilot/ai/` | 公开观察、职业专家、PPO、选牌偏好、模型选择和评估 |
| `search/` | 独立 CPU 搜索进程，只接收经过筛选的数值信息 |
| `host/` | C# 游戏适配器，加载本机游戏、维护队伍并输出决策 |
| `metadata/`、`ports/` | 从本机读取依赖类型签名，提供无图形环境所需接口 |
| `spirepilot/runtime.py`、`bundle.py` | 加载本机运行时、构建可移植程序集和压缩包 |

子进程标准输出每行一个 JSON 对象，标准错误输出诊断。决策包含递增的 `id`、从 1 开始的 `seat`、`choices`、`min` 和 `max`。回复如 `{"id":1,"pick":[0]}`，数组从 0 开始。房间额外检查游戏编号、席位令牌和是否已提交。同一步只接受一次。30 秒超时仅限等待引擎响应，真人思考不计时。

```sh
uv run -m unittest discover -s tests -v
SPIREPILOT_INTEGRATION=1 SPIREPILOT_HTTP_TESTS=1 uv run -m unittest discover -s tests -v
uv run -m tests.matrix --jobs 4
uv run -m tests.matrix --jobs 4 --varied
uv run -m spirepilot.bundle
```

默认单元测试无需游戏。部分集成测试使用 `v0.115.0` 的固定种子验证换幕、共享投票、水晶球和回合末的选牌归属，游戏更新后路线可能改变。开启 `SPIREPILOT_INTEGRATION` 会使用本机游戏，开启 `SPIREPILOT_HTTP_TESTS` 会临时监听回环地址。PowerShell 可先执行 `$env:SPIREPILOT_INTEGRATION = "1"` 和 `$env:SPIREPILOT_HTTP_TESTS = "1"`。矩阵测试分别运行固定策略和随机合法选择，可用 `--seed` 限定种子。

浏览器端到端测试为可选项。本机已有 Node.js、Playwright 和 Chromium 时，可运行 `node tests/browser.cjs`。测试使用临时回环房间，覆盖单人托管、抓牌暂停、流派展示、朋友接管 AI、刷新和恢复。可通过 `PYTHON` 或 `CHROMIUM_PATH` 指定可执行文件。

`bundle` 需要 .NET SDK 和本机游戏，在 `dist/SpirePilot-AI.zip` 打包本项目源码、说明、权重、启动器、测试和三个自行编译的程序集。`prebuilt-ai/GodotSharp.dll` 是本项目的无图形接口实现，游戏安装中的同名文件不会被复制。完整训练快照与统计单独存放在 `dist/solo/`。

环境变量 `SPIREPILOT_RUNTIME` 可以设为 `auto`（默认）、`game`（仅便携版）或 `sdk`（从源码构建）。修改 C# 源文件后，便携包的一致性检查会让默认模式转用 SDK 构建。可设置 `DOTNET` 指定 dotnet 可执行文件。
