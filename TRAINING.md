# 单人 AI 训练

使用电脑上已安装的《杀戮尖塔 2》结算完整对局。训练从一名角色开局，到胜利、战败或操作上限结束。未指定 `--hero` 时依次轮换六个职业，每局仍只有一个人。

从 GitHub 下载的源码包含默认模型、流派定义和训练代码。首次运行请看[环境准备](README.md#从源码开始)，然后可以直接[自行训练](#自己训练)。下文的 `dist/solo/` 指作者本地的实验归档，未随源码分发。需要这些路径的示例可以改用自己生成的同类快照和评测文件。完整续训需要 `train` 生成的快照，默认模型可以用 `--init` 启动新实验。

## 本次实测

主训练共 4,320 局，每职业 720 局，共 1,020,359 次操作。第一阶段练 1,080 局，第二阶段练 1,440 局，第三阶段练 1,800 局。主训练中通关 1 次，没有达到步数上限的对局。另行开展的储君四项专项练习、冻结实验和专家扩展示例单独记录。解压配套训练包后，双击 `dist/solo/report.html` 可以离线查看报告和抓牌变化。

独立评测使用 `SOLO-FINAL-1` 到 `SOLO-FINAL-64`。六个职业各运行 64 局，搜索预算为每次 1,536 次模拟。每行使用相同的 384 个职业与种子组合。完整数据在训练包的 `dist/solo/release.csv` 和 `reference.csv`。

| 策略 | 平均层数 | 中位层 | 通关数 |
| --- | ---: | ---: | ---: |
| 规则策略 | 19.43 | 17 | 0 |
| PPO | 23.17 | 17 | 0 |
| MCTS，规则先验 | 24.01 | 23 | 1 |
| 第三阶段前的混合策略 | 24.99 | 25 | 0 |
| 发布的混合策略 | 25.47 | 25 | 0 |

混合策略有 238 局到达第二幕、19 局到达第三幕。相对规则策略，平均多爬 6.04 层，按种子重采样得到的 95% 区间为 +4.86 到 +7.28 层。单独看第三阶段，平均变化为 +0.48 层，区间为 −0.09 到 +1.09 层，仍需更多对局确认效果。当前模型尚不能稳定通关。

可以在对应 Beta 版本上从头复跑本次 MCTS 的通关对局。实测为储君第 48 层获胜，完成 470 步，剩余 11 点生命。该种子已用于评测，重复运行不计入新的独立样本。

```sh
uv run --locked -m spirepilot auto --hero Regent --seed SOLO-FINAL-53 --ai mcts --simulations 1536
```

## 先看一局

在有 `pyproject.toml` 的 SpirePilot 目录内运行。首次使用请先核对 `doctor` 输出中的游戏版本和 Steam 构建号。训练和实机验证使用 `v0.115.0`、`public-beta`、Build `27301894`、进阶 0、中文。

```sh
uv run --locked -m spirepilot doctor
uv run --locked -m spirepilot.ai info --hero Regent
uv run --locked -m spirepilot room --seats 1 --open
```

选择储君和「PPO + MCTS」。自行操作时可以点「托管到下次选牌」。AI 打到卡牌奖励后会暂停，等你决定拿牌或跳过。再点一次就能交给 AI 继续打。页面显示三种不同的信息。

- **流派权重**描述当前牌组由哪些专家参与判断。初始牌组由均衡过渡专家主导。新获得的启动牌、配合牌和遗物会改变分配，删牌后也可以转向。
- **选牌倾向**是混合策略给每个合法选项的概率。推理通常取最高项，训练则按概率采样。此处没有预测胜率。
- **流派变化**用当前可见的候选牌计算。箭头只展示预计提升最大的专属流派。实际结算可能受到遗物、变化效果等影响。计算预览不会操作游戏。

快速跑局或保存一份自己的分析记录可以用下面的命令。`--record` 要求文件名尚未使用。记录可能包含游戏内文本，请自行保管。

```sh
uv run --locked -m spirepilot auto --hero Regent --seed GLASS --ai hybrid --runs 6
uv run --locked -m spirepilot auto --hero Regent --seed FIRST --record first.jsonl
uv run --locked -m spirepilot replay first.jsonl
```

## 三个训练阶段

| 阶段 | 可更新部分 | 采样决策 |
| --- | --- | --- |
| 默认 | 共享动作参数、价值函数、各流派专家与路由 | 包括战斗在内的可学习动作 |
| `--campaign` | 各职业的长期策略和长期价值函数 | 奖励、路线、事件、商店、营火等 |
| `--preferences` | 各职业对具体选项的偏好和长期价值函数 | 出现过的卡牌、升级目标、商店遗物和事件选项 |

后两阶段用固定的混合策略处理战斗。战斗结果会影响回报，搜索选中的动作不作为 PPO 采样标签。偏好以职业、选择类别、公开编号区分，例如 `pick/Regent/card/GLOW`。没见过的选项增量为零，同一选择重复出现时共享参数。偏好限制在 ±2.5 的对数分数范围内。

模型是轻量的混合专家策略，包含显式规则和可学习的线性参数。每个职业有一个过渡专家和多个专属专家，合计 25 个。路由根据已有牌组和遗物分配权重，各专家只在合法动作中给出概率。PPO 对混合后的概率求梯度，配合 GAE、Adam、梯度裁剪及 KL 上限。多选、空间谜题和部分特殊提示由规则处理。

| 角色 | 默认专属专家 |
| --- | --- |
| 铁甲战士 `Ironclad` | 力量连击、消耗循环、格挡反击 |
| 静默猎手 `Silent` | 小刀连打、中毒叠层、弃牌循环 |
| 故障机器人 `Defect` | 冰霜集中、闪电激发、零费回收 |
| 储君 `Regent` | 铸剑、星星、仆从造牌、无色 |
| 亡灵契约师 `Necrobinder` | 召唤协战、灾厄、灵魂循环 |
| 愚者 `Fool` | 瞄准射击、旋律、扎穿松脱 |

### 自己训练

这组小规模命令用于确认流程。每条从上一步输出开始。第一条从零参数和预设规则开始。若要直接微调随附模型，可以在第二、三条里使用 `--init spirepilot/ai/weights.json`。

```sh
uv run --locked -m spirepilot.ai train --episodes 24 --jobs 2 --prefix MY-A --output .local/full.json --metrics .local/full.csv --results .local/runs.csv --save-every 12
uv run --locked -m spirepilot.ai train --campaign --init .local/full.json --episodes 24 --prefix MY-B --simulations 768 --output .local/route.json
uv run --locked -m spirepilot.ai train --preferences --init .local/route.json --episodes 24 --prefix MY-C --simulations 768 --output .local/picks.json
uv run --locked -m spirepilot room --seats 1 --model .local/picks.json --open
```

`--jobs` 控制并行局数，默认为 2，范围 1–8。`--group` 是更新一次之前用同一组参数采集的新对局数。`--epochs`、`--batch`、`--lr` 分别控制训练轮数、小批量和学习率。电脑同时开着游戏或内存紧张时可用 `--jobs 1`。

每批结束会原子替换输出文件。`--save-every 12` 在跨过指定间隔的批次结束时另存编号文件，例如 `.local/full-12.json`。`--metrics` 记录每批的局数、步数、胜场、截断、平均层数和优化指标。`interactions` 包含全部游戏操作，`total_steps` 只统计进入训练轨迹的步骤，`decisions` 是本批有多个选项的步骤数。`simulations` 是累计搜索模拟次数。训练指标受探索影响，不能直接当作独立评测成绩。

`--results` 逐局记录序号、种子、职业、胜负、楼层、操作数、训练样本数和搜索模拟次数，适合检查哪些职业需要补练。每份 CSV 请使用未占用的文件名。断点续训会沿用序号，只向新表写本次追加的数据。只学习罕见选项时，整批都没遇到相关选择也可以正常计入进度，这一批的参数更新数为零。

### 续训

`--resume` 读取已有训练任务的模型、优化器、职业、种子前缀、进阶、语言、阶段、预算及超参数。`--episodes` 指追加局数。前一批完成到第 24 局时，下一批从第 25 局开始。可以调学习率、并行度和批大小。另给一个 `--output` 路径即可保留原文件。要原地续训时，让 `--resume` 和 `--output` 指向同一文件。

```sh
uv run --locked -m spirepilot.ai train --resume .local/picks.json --episodes 24 --output .local/picks-more.json
```

独立的 `SpirePilot-Training.zip` 完整解压到项目根目录后，训练快照位于 `dist/solo/`。第一阶段使用 `full-1080.json`，长期策略使用 `climb-1440.json`，具体选项偏好使用 `prefs-1800.json`。要从已发布的推理模型开始一个新任务，使用 `--init`，会重置优化器和计数。续训不会读入游戏存档。

```sh
uv run --locked -m spirepilot.ai train --resume dist/solo/prefs-1800.json --episodes 24 --jobs 2 --output .local/continuation.json
```

## 新增或单独训练一个流派

`examples/regent-dual.json` 示范如何新增「星剑双修」。使用新的稳定 ID。`sources` 代表启动牌，`payoffs` 代表配合牌，`relics` 是相关遗物。`colorless` 允许额外统计当前拥有的无色牌。编号来自本机游戏公开的 `key`，无需拷贝游戏资源。每个角色最多 32 个专家，含过渡专家。

```sh
uv run --locked -m spirepilot.ai train --init spirepilot/ai/weights.json --add examples/regent-dual.json --only Regent.dual --episodes 24 --prefix DUAL --output .local/dual.json
uv run --locked -m spirepilot.ai experts --hero Regent --model .local/dual.json
uv run --locked -m spirepilot.ai train --init spirepilot/ai/weights.json --only Regent.colorless --episodes 24 --prefix COLORLESS --output .local/colorless.json
```

`--only` 仅更新该专家的路由参数和动作参数，并自动使用对应职业单人开局。其他参数冻结。加入新专家会改变混合比例，因此仍需比较新旧模型。可重复使用 `--add` 导入多个配置。模型内嵌专家清单，直接编辑 `styles.json` 只会改变新建模型的初始清单。每次新增流派先从已有模型 `--init`，之后对新文件使用 `--resume`。

### 稀有流派的专项练习

如果某个流派长期拿不到启动牌，可以用 `--practice` 单独训练。它只在奖励或商店实际给出相关牌时采样，训练时临时提高相关牌的探索概率。除了爬层和终局回报，首次获得启动牌、首次获得配合牌、首次同时持有两者分别加 2.5、1.25、4 分。每局每项只触发一次。删牌后重新取得同种证据不会重复计分。以实际获得的牌组证据为准。

```sh
uv run --locked -m spirepilot.ai train --practice Regent.minions --init spirepilot/ai/weights.json --episodes 120 --group 24 --epochs 5 --lr .035 --batch 48 --simulations 768 --prefix MINIONS --output .local/minions.json
uv run --locked -m spirepilot.ai evaluate --hero Regent --strategies hybrid --model .local/minions.json --against spirepilot/ai/weights.json --runs 24 --prefix CHECK-MINIONS --csv minions.csv
```

与 `--only` 的冻结范围有区别，`--practice` 会一起更新这个专家与相关卡牌的职业偏好。同一张牌可以影响多个流派。探索加成不写入推理流程。练习模型需单独评估成形频率和生存表现。仅想冻结其他一切参数时，请使用 `--only`。

### 直接试储君的四个专项版本

训练包中每份专项快照都从发布权重独立起步，单独练了 480 局。使用 `practice-forge.json` 试铸剑，`practice-stars.json` 试星星，`practice-minions.json` 试仆从造牌，`practice-colorless.json` 试无色。每个文件都含完整模型，也可以直接 `--resume`。默认推理不会叠加四个专项结果。

用 `DRAFT-TEST-1` 至 `DRAFT-TEST-100` 做了同种子对照。下表的两列局数都只看前七次卡牌奖励。每行从左到右分别是默认版和对应的专项版。

| 储君专项 | 选过相关牌 | 同时持有启动和配合牌 | 专项平均层数 | 专项通关 |
| --- | ---: | ---: | ---: | ---: |
| 铸剑 | 39 → 59 | 2 → 23 | 26.58 | 0 |
| 星星 | 85 → 87 | 44 → 50 | 25.73 | 0 |
| 仆从造牌 | 4 → 36 | 0 → 3 | 26.10 | 0 |
| 无色 | 18 → 33 | 9 → 13 | 27.53 | 1 |

同组默认版本平均 26.20 层，通关 0 局。无色专项平均高 1.33 层，配对重采样 95% 区间为 −0.23 至 +2.89 层。证据还不足以替换默认版本。`DRAFT-TEST-82` 中无色专项第 48 层获胜，实测 528 步，剩余 25/88 生命。前七次卡牌奖励后星星权重 67.7%、无色 28.3%，不能把胜因单独归给某个流派。报告内可以点「查看通关样本」，再点各模型名对照。

```sh
uv run --locked -m spirepilot room --seats 1 --model dist/solo/practice-colorless.json --open
uv run --locked -m spirepilot auto --hero Regent --seed DRAFT-TEST-82 --ai hybrid --model dist/solo/practice-colorless.json --simulations 1536
uv run --locked -m spirepilot.ai train --resume dist/solo/practice-colorless.json --episodes 24 --output .local/colorless-more.json --results .local/colorless-runs.csv
```

### 看前几次抓牌怎么改变流派

`openings` 从同一批种子开始，对比当前模型和一个或多个 `--candidate`。每局都使用混合策略打到终局。前 `--rewards` 次卡牌奖励分别统计有没有遇到和选过相关牌、结算后有没有同时持有启动和配合牌，以及该流派权重有没有超过 50%。基于开局牌组的初始证据会扣掉，先天携带的牌不会让路由直接锁定。权重过半仅表示该专家在参与决策时占比高。局数包含提前战败的对局，同一局重复触发同一指标只计一次。

```sh
uv run --locked -m spirepilot.ai openings --hero Regent --runs 12 --rewards 7 --candidate dist/solo/practice-forge.json --candidate dist/solo/practice-colorless.json --prefix MY-OPEN --output .local/openings.json --csv .local/openings.csv
```

`openings.json` 包含汇总和每次奖励后的权重，不保存战斗状态。传给报告生成器的 `--openings` 后，就可以按流派统计、按种子逐局查看。`openings.csv` 的每行是一局终局结果。

## 同种子对照与选模

每个模型与策略均从头独立开局。评估、选模和训练应使用不同的种子前缀。`--runs` 指每职业、每策略的局数。传一个 `--hero Regent` 只测储君，省略职业则逐个测六个角色。CSV 包含每局的种子、角色、结果、幕数、楼层、步数、搜索量及耗时。新版导出还包括游戏版本、进阶、语言、搜索预算和策略指纹。`info` 可查看指纹，它由特征、流派配置与参数计算，不受优化器状态和文件路径影响。

```sh
uv run --locked -m spirepilot.ai evaluate --runs 8 --prefix REVIEW --csv review.csv
uv run --locked -m spirepilot.ai evaluate --hero Regent --model .local/dual.json --against spirepilot/ai/weights.json --strategies hybrid --runs 24 --prefix COMPARE --csv compare.csv
uv run --locked -m spirepilot.ai select --model .local/route.json --candidate .local/picks.json --candidate .local/picks-more.json --runs 12 --prefix CHOOSE --csv choose.csv --output .local/chosen.json
uv run --locked -m spirepilot.ai evaluate --model .local/chosen.json --strategies hybrid --runs 24 --prefix UNSEEN --csv unseen.csv
```

`select` 适用于战斗和专家参数相同的长期策略候选。它按职业优先比较通关数，同分再比较总楼层，完全相同时保留较早候选。输出只用于推理或初始化下一个任务。发生引擎错误、对照缺失或超出步数时不会导出选模结果。评测遇到出错或截断会以非零状态结束，摘要单独统计两者。

### 离线看报告

训练包中的 `dist/solo/report.html` 可以直接用浏览器打开，支持切换职业和实际开局样本。需要为自己的实验生成报告时，使用同一批种子的完整评测 CSV。`--metrics` 可选，接受从第一批开始的完整训练统计。`--reference` 可附上使用同一批种子、单一 `hybrid` 策略跑出的另一份结果。

```sh
uv run --locked -m spirepilot.ai.report --csv review.csv --output review.html
uv run --locked -m spirepilot.ai.report --csv review.csv --openings .local/openings.json --output review-with-openings.html
```

报告按种子重采样，同一种子下的不同角色一起抽取。少于 10 个种子时只给出样本差值。模型选择会引入偏差，请保留一组完全未参与训练和选模的种子，并记录游戏版本、搜索预算、进阶和软件版本。`--recheck` 可传入覆盖同一批职业、使用不同种子的独立 `hybrid` 复测 CSV。自定义模型请加 `--model`。生成器会检查新版导出中的参数和指纹，旧版 CSV 缺少这些字段时需自行核对。

## 信息边界与性能

| 模式 | 决策方式 |
| --- | --- |
| `heuristic` | 原有确定性规则 |
| `ppo` | 流派专家、长期策略和已学偏好 |
| `mcts` | 使用相同特征和规则先验，学习参数置零，战斗中搜索 |
| `hybrid` | 默认策略，以训练模型提供动作先验，战斗中搜索 |

`observation.py` 只接收公开字段。手牌、牌组多重集合、抽弃牌数量和已见敌人意图用于构造近似信念。搜索进程只接收数值消息，无法调用游戏、读取种子或查询真实牌序。它采样未知抽牌和敌人意图，按动作与新揭示的信息建立 PUCT 历史树。默认每个可搜索的战斗决策模拟 1,536 次，最多展开约两个回合。部分状态、连锁效果、敌人模式、药水、生成牌和特殊机制只能估算。真实结算只执行一个选中的动作。训练、搜索和评估均不通过存档、复制游戏或回滚探路。

```sh
uv run --locked -m spirepilot.ai bench --hero Regent --repeat 250 --simulations 1536
```

基准测试先获得一帧公开战斗观察，再关闭游戏进程，在同一帧上预热和重复推理。`core_simulations_per_second` 衡量搜索核心，`end_to_end_simulations_per_second` 包含特征编码、策略、通信和搜索，二者单位均为近似模拟次数每秒。完整游戏对局速度还包括引擎启动和真实结算。

## 接到其他客户端

```sh
uv run --locked -m spirepilot.ai advise --ai ppo
```

进程从标准输入逐行读取 UTF-8 JSON。用 `{"frame": ...}` 包装当前决策，字段见 `host/Decisions.cs` 与 `spirepilot/ai/observation.py`。返回值包含 `id`、从 1 开始的 `seat`、从 0 开始的 `pick` 列表、流派和搜索统计。客户端需自行验证行动仍合法。每局维护独立进程或在换局前发送 `{"op":"reset"}`。纯 PPO 可脱离游戏运行，`--ai hybrid` 还需要能启动本地搜索进程。这是供后续 Mod 使用的接口，尚未接入正式游戏大厅。
