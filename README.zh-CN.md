# lbkit

[English](README.md) | 简体中文

lbkit 提供可复用的 Logbook 协作技能、Markdown 契约和 `lb` 命令行工具，帮助人和智能体共同交付项目。当前版本见 [VERSION](VERSION)，也可运行 `bin/lb --version` 查看。发布记录见 [CHANGELOG.md](CHANGELOG.md)。

## 概览

**lbkit** 以 Git 子模块的形式挂载到使用它的仓库中，目录名为 `.lbkit`。项目负责人、协调智能体和执行智能体围绕一份 Markdown **Logbook（项目日志）** 协作，统一以其中的计划和进度安排工作。

- **Admiral（人类负责人）** 确定目标，决定是否接受风险，并负责不可逆的决策。
- **Captain（协调智能体）** 维护目标、路线和依赖，分派任务、跟踪进度，必要时接管范围明确的难题。
- **Sailors（执行智能体）** 根据完整的任务说明开展实现、调研、测试或评审，返回观察结果，无需访问 Logbook。

![用发布工作流创建项目日志。Captain 协调三个仓库中的接口、网页和测试任务。智能体可在授权范围内自主上线，Admiral 仅在必要时介入。](docs/guide/assets/overview.zh-CN.svg)

Captain 根据约定的验收标准和执行证据判断任务是否完成。制定计划不会自动授予执行权限。智能体可以记录人工评审已开始，但不能代替人完成归人负责的事项。

任务可以直接完成，也可以暂停、恢复或标记阻塞，无需强制创建 Run 或填写结果表。替换任务时，系统会在同一次原子操作中归档历史，并按明确的映射更新依赖。Herdr 支持核验会话的打开和关闭，并可在指定时限内等待多个目标。会话空闲、进程退出或消息送达都不能证明任务已经完成。

**示例：服务端与客户端联合发布。** 在测试和上线都已获授权的情况下，Captain 协调跨仓库发布。Sailor 用旧版客户端测试新版服务端，发现不兼容就修复并复测。Captain 核验通过后，Sailor 执行上线并回报服务运行状态。Admiral 仅在必要时介入。例如，若修复方案要求放弃对旧版客户端的支持，超出了原有授权，就由 Admiral 决定是否接受这项变更。

## 安装

详见[安装与升级指南](docs/guide/install.md)。请先准备 Git、Python 3.11+、uv 和 [mind-forge](https://github.com/alswl/mind-forge)（`mf`）。

在存放 Logbook 的 Git 仓库根目录执行以下命令。

```sh
git submodule add https://github.com/alswl/lbkit.git .lbkit
./.lbkit/bin/lbkit install
./bin/lb --version
```

## 技能

![从工作流创建项目日志，准备、执行并验收。检查失败则返工，通过后按授权上线并核验服务状态。复盘经验经确认后可用于后续模板，不改写现有项目。](docs/guide/assets/delivery.zh-CN.svg)

| 技能 | 用途 |
|---|---|
| [lb-init](skills/lb-init/SKILL.md) | 安装或刷新 lbkit，维护宿主仓库配置和可复用的技能组合 |
| [lb-cli](skills/lb-cli/SKILL.md) | 查询 CLI 命令，执行受保护的写入、经确认的人工任务状态变更和 Herdr 操作 |
| [lb-scaffold](skills/lb-scaffold/SKILL.md) | 根据工作流模板为实际项目创建 Logbook |
| [lb-workflow](skills/lb-workflow/SKILL.md) | 创建或完善可复用的工作流模板，保留现有实例 |
| [lb-plan](skills/lb-plan/SKILL.md) | 制定或调整目标、任务顺序、依赖、分工、技能和验收标准 |
| [lb-preflight](skills/lb-preflight/SKILL.md) | 预览下一步操作，记录准备情况、风险和缺口 |
| [lb-push](skills/lb-push/SKILL.md) | 在授权范围内执行、委派、等待、核验结果并继续推进 |
| [lb-takeover](skills/lb-takeover/SKILL.md) | 由 Captain 接管并处理范围明确的难题 |
| [lb-handback](skills/lb-handback/SKILL.md) | 将执行工作交还给 Sailor，并确认对方已收到交接信息 |
| [lb-guidance-handoff](skills/lb-guidance-handoff/SKILL.md) | 在 Herdr 中打开带有当前任务上下文的标签页，方便人直接指导 Sailor |
| [lb-update](skills/lb-update/SKILL.md) | 保持计划不变，记录事实、结果和任务状态。重读人工修改时默认只读 |
| [lb-status](skills/lb-status/SKILL.md) | 只读汇报当前状态，不写入或清理 |
| [lb-overview](skills/lb-overview/SKILL.md) | 展示完整交付路线、跨仓库交接和待人工决策的事项 |
| [lb-retro](skills/lb-retro/SKILL.md) | 跨 Logbook 汇总经验、反馈和技能采纳情况 |
| [lb-stack](skills/lb-stack/SKILL.md) | 查找可复用资源，在 Stacks 卡片上记录试用或验证结果 |

只有 `lb-plan` 可以改变路线。暂停、恢复和记录实际阻塞由 `lb-update` 处理，这些操作不授权跳过依赖或重新分工。如果同一请求既要改计划又要更新进度，先应用获准的计划变更，读回保存后的路线，再根据当前情况更新进度。已明确作出的决定无需重复确认。

```mermaid
flowchart LR
    Route["调整路线并更新进度"] --> Plan["lb-plan"]
    Plan --> Read["读回已保存的路线"]
    Read --> Update["lb-update"]
    Facts["当前事实或任务状态"] --> Update
    Update --> Log["保存 Markdown 后同步状态"]
```

只有同时调整路线和更新进度时才走图中的规划分支。如果只是要求重读人工修改，默认只读取并核对内容。

在已授权的执行过程中询问进度，不会撤销原有授权。智能体只读汇报后继续推进，仍须遵守明确的暂停要求、阻塞条件和人工检查点。

### 配置与技能组合

`lbkit.yaml` 保存配置和可启动的智能体。`lbkit-skills.yaml` 按工作类型记录技能组合，可引用任意来源的技能。使用 `lb config show/check/resolve`、`lb config agent` 和 `lb config recipe` 管理配置。每次写入注册表只修改一个对象，需预览并核对文件版本。数据模型、生命周期和示例见[配置契约](docs/installable/configuration.md)。智能体绑定属于运行时数据，实际技能使用情况记入 Thinking。

## CLI

在使用 lbkit 的仓库根目录运行 `bin/lb`。默认以当前目录为文档根目录，也可以用 `--root` 指定其他目录。

```sh
bin/lb log list                           # 查找项目日志
bin/lb log context LOG --json             # 查看文档和同步状态
bin/lb log briefing LOG                   # 查看进度和阻塞项
bin/lb log check LOG                      # 校验项目日志
bin/lb task list LOG                      # 列出任务，包括暂停的任务
bin/lb task next LOG                      # 查看下一个调度候选项
bin/lb task show LOG TASK_ID              # 查看指定任务
bin/lb config recipe list --status available
bin/lb config resolve --json
bin/lb config agent list
bin/lb skill extract                      # 计划使用的技能
bin/lb skill history                      # 获准读取的会话技能记录
```

执行任务生命周期操作前，请先登记任务标识。当验收标准和证据已支持完成任务时，先预览变更。将 `LOG` 换成 Logbook 路径，`TASK_ID` 换成任务标识，并用实际证据替换示例中的完成依据。

```sh
bin/lb task complete LOG TASK_ID --basis 'Applicable executor result checked' \
  --dry-run --json
```

核对预览后，去掉 `--dry-run` 再执行一次，应用已获授权的变更。如果编辑返回 `sync_required`，在本批编辑结束后刷新结构化视图。

```sh
bin/lb log sync-state LOG --json
bin/lb log context LOG --json
```

`task pause/resume/block/unblock/cancel/reopen` 用于更新已有任务的状态。暂停任务不会停止执行者。`task migrate` 可预览旧任务迁移，`task split` 拆分有标识的任务时需要提供引用映射。参数和保护机制见[领域命令](docs/installable/domain-commands.md)及 [CLI 参考](docs/installable/lb-cli.md)。

任务内容和状态[以 Markdown 为准](docs/installable/document-state.md#read-and-edit)。编辑文档和执行 `log sync-state` 无需调用方提供版本令牌。写入注册表、执行记录或监控状态时，仍需使用各自上下文中的最新令牌。运行时操作还会核验目标身份，报告部分成功的结果。文件事务无法回滚外部操作。

### 选择运行时

默认使用 Herdr。选用 Orca 时，在 `lbkit.yaml` 中设置 `settings.runtime.adapter: orca`。lb 调用本机官方 Orca CLI。可用 `settings.runtime.orca.cli_command` 指定绝对路径，也可通过进程级的 `ORCA_CLI_COMMAND` 覆盖，或将 `orca` 放在 PATH 中。通过配置启动还需要为该智能体明确填写 Orca 映射。详见[配置契约](docs/installable/configuration.md)。

在宿主仓库根目录运行以下命令，可核对构建身份、解析配置和查看帮助，不启动运行时或修改项目状态。

```sh
bin/lb --build-identity
bin/lb config resolve --runtime orca --json
bin/lb agent herdr --help
bin/lb agent orca --help
```

Captain 可以把同一 Logbook 的不同任务派给 Herdr 和 Orca 中的不同 Sailor。发送按各任务已核验的目标绑定选择运行时。获授权的 Herdr Captain 可通过 [Orca 通知协议](docs/installable/lb-cli.md#orca-notification-transport)派给本机 Orca Sailor。获授权的 Orca 调用方可通过[单次操作桥接](docs/installable/lb-cli.md#authorize-one-orca-to-herdr-operation)派给 Herdr Sailor，此时须有在线的托管 Herdr 协调器。两条路径都要求核验原生身份并可访问本机运行时，且继续受现有 Run 权限约束。

发现会话或投递失败时，先核对解析后的配置与构建身份，再核验原生会话和任务绑定。投递结果未知时，按原操作核对后再决定是否重试。详见 [Orca 绑定与检查](docs/installable/lb-cli.md#local-orca-task-binding-and-inspection)和 [Herdr 工作流](skills/lb-push/references/herdr.md)。

### 等待 Herdr 会话

使用托管的 Observation 持久化事件，以便恢复。先读取上下文。只有在目标缺失或发生变化，且已有监听器退出后，才需要重新配置。

```sh
bin/lb agent observation context LOG --json
bin/lb agent observation configure LOG --input-file targets.json --expect-version TOKEN
bin/lb agent observation context LOG --json
bin/lb agent wait --log LOG --timeout 45 --expect-version FRESH_TOKEN
```

将 `LOG` 换成实际的 Logbook 路径，每次用上一步读取的 `version_token` 替换对应的令牌占位符。`targets.json` 使用 `{"targets": [...]}` 格式，包含完整且经过核验的绑定。Claude Code 优先通过原生 Monitor 运行带 `--stream` 的等待命令，必要时改用前台等待。配置和处理步骤见 [Herdr 工作流](skills/lb-push/references/herdr.md#wait-and-continue)。收到通知后重新读取上下文，找回未解决的事件和待处理的答复。观察结果不会自动完成业务任务。

旧命令 `bin/lb agent wait --input-file wait.json --timeout 45 --json` 仍为只读。请保留完整的 `next_input`，包括 `unresolved_events`。此模式不提供托管持久化或监听器归属保证。

```mermaid
sequenceDiagram
    participant C as Captain
    participant W as lb agent wait
    participant H as Herdr
    C->>W: 已配置的观察目标、最新令牌和超时时间
    loop 在共同截止时间内
        W->>H: 读取状态或限时等待
        H-->>W: 状态和会话身份
    end
    W-->>C: 已持久化的事件通知或等待结果
    opt 事件需要处理
        C->>W: 读取最新的观察上下文
        C->>H: 读取相关执行者的回复
        Note over C: 更新进度前先核验任务结果
    end
```

两次观察之间由进程等待，模型负责处理返回的事件。事件可能表示任务受阻，或会话身份仍需核验。实现见[等待服务](src/logbook_cli/services/agent_wait.py)和[观察状态处理逻辑](src/logbook_cli/wait_state.py)。

### Admiral 指导交接

Admiral 明确要求直接指导 Sailor 时，Captain 可将操作焦点切到该 Sailor 已核验的本机 Herdr 窗格。暂停适用于同一本机操作员配置下该 Captain 的各个 Run 和仓库。Admiral 签署交还后，由原 Captain 核对会话，将恢复的指导记录到绑定的任务，再继续推进。

开始前应同步任务，确认当前本机 Herdr 绑定和 Sailor 就绪回执。所有可写启动器须使用同一本机操作员配置，并登记由 Admiral 独占控制的 OpenSSH 签名密钥。用 `bin/lb agent guidance-handoff --help` 查看命令，具体流程见[交接技能](skills/lb-guidance-handoff/SKILL.md)和 [CLI 手册](docs/installable/lb-cli.md#captain-guidance-handoff)。

### Stacks 元数据

在宿主仓库根目录创建 `stacks/catalog.yaml`，并在 `stacks/cards/` 下添加 Markdown 卡片，即可选用 Stacks。目录登记用于提供证据的主 Logbook，卡片记录工具、资源及试用或验证观察。添加卡片后，在宿主仓库根目录运行以下命令，将 `CARD_ID` 替换为 `find` 返回的标识。

```sh
bin/lb stack find
bin/lb stack resources CARD_ID
bin/lb stack check
```

`find` 查找卡片，`resources` 列出资源入口，`check` 校验源文件并报告过期产物。用 `bin/lb stack build` 刷新 `stacks/index.json` 和 `stacks/README.md` 的托管区块。其余内容由宿主仓库维护。目录、卡片示例、查询条件和证据规则见 [Stacks 契约](docs/installable/stacks.md)。

### 升级使用 lbkit 的仓库

选定子模块的目标版本后，重新运行安装器。在使用 lbkit 的仓库根目录执行以下命令。

```sh
git -C .lbkit status --short
git -C .lbkit fetch origin
git -C .lbkit switch --detach TARGET_REV
./.lbkit/bin/lbkit install --dry-run
./.lbkit/bin/lbkit install
./bin/lb --version
```

切换前先处理本地变更。将 `TARGET_REV` 替换为已拉取的提交或标签。检查并提交宿主仓库中的 `.lbkit` 指针变更，以固定升级版本。

[安装器](bin/lbkit)会刷新锁定的依赖和共享链接，补齐缺少的模板。它以经过核验的基线合并 AGENTS 模板更新，保留本地新增内容。使用 `--dry-run` 可以预览补丁。遇到冲突时安装器会拒绝应用，缺少基线时会提示人工核对。安装器不会自行拉取新版本或覆盖现有宿主配置。

转换旧记录前，请阅读[旧版 Run 迁移指南](docs/installable/lb-cli.md#legacy-run-migration)。检查迁移或回滚时，请将文档与对应的状态文件一起处理。

## 共享契约（安装到使用 lbkit 的仓库）

[文档索引](docs/README.md)汇集了用户指南、开发文档和参考资料。只有 `docs/installable/` 下的文档会安装到宿主仓库的 `docs/` 目录。

- [生命周期与技能入口](docs/installable/lifecycle.md)
- [协作契约](docs/installable/coordination.md)
- [Logbook 格式](docs/installable/logbook-format.md)
- [配置与运行时适配器](docs/installable/configuration.md)
- [`lb` CLI 参考](docs/installable/lb-cli.md)

## lbkit 开发

以下文档供 lbkit 开发者使用，不会安装到宿主仓库。

- [开发指南](docs/dev/development.md)

[核心概念](docs/guide/concept.md)介绍 Logbook、阶段和任务的层级关系、三种角色，以及机器和会话调度。可以通过简报或已有的 CLI 查询查看状态。写入操作不会额外生成 TODO 文件。业务原件和检查材料遵循宿主仓库的规则，无需强制建立证据或来源索引。
