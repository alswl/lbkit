# #318 Stacks 单卡资源工程设计

状态为待评审。基线为 lbkit 主干 `27cdb4835b593821d1238e1e5b1dfb13db65d2ac`。适用行为以现行 [Stacks 契约](../../docs/installable/stacks.md) 与 [lb-stack Skill](../../skills/lb-stack/SKILL.md) 为基准。背景见 [#318](https://github.com/alswl/issues/issues/318)。

## 数据权威

`stacks/cards/<id>.md` 是卡片事实来源。严格 YAML 保管卡片 ID、查找字段、adoption 和 uses。正文保存适用边界、实施、验收和作者选择公开查询的资源。卡片可以引用外部说明，理解方案所需的信息可直接在卡片维护。保留 catalog 的主日志注册及现行 uses 主键。已有 `resources` 可原样保留，新卡可省略或设为空数组。此设计无需改动采用、计分、ready 或证据更新的语义。

普通正文和 README 仍按既有规则校验链接。资源声明只来自 YAML 或下述显式区，普通正文引用、图片、锚点和代码示例不进入查询。README 手写区保持原样。README 生成区与 index 都从同一投影生成。

## 正文语法

资源区由一个顶层、独占整行的 `<!-- lb-stack:resources -->` 标记开始。建议在 `## Resources` 或本地化标题下放置，标题不参与识别。只有随后紧接的一组顶层无序列表是资源区，允许中间的空行。下一顶层块即结束资源区。每卡至多一个标记。忽略代码围栏、引用块、嵌套列表中的标记。误放在空列表前的标记或区内格式错误应带卡路径和行号报错。使用 CommonMark token 边界和原始行偏移，不按 Markdown 源字符串全局搜索 URL。

```markdown
## Resources

<!-- lb-stack:resources -->

- docs: [Handbook][handbook]
- repo: [Source](https://code.example.org/pine/relay)
- skill: Review delivery — `example/review`
- cli: Run import — `cedar ingest`

[handbook]: https://docs.example.org/relay
```

每项为无嵌套的单段列表项。允许四种现有 kind。docs 和 repo 的冒号后必须是一枚有可读标签的普通 Markdown 链接，支持 inline 或 reference link。拒绝图片、链接标题、嵌套标记、原始 HTML、无法解析的引用和额外尾随内容。skill 和 cli 用单行纯文本标签、分隔符 ` — `、单枚行内代码，代码内容为目标，继续使用 YAML 同样的标签限制。资源区外绝对文件链接仍按普通正文规则校验。公共卡片写入的原文可被 Git 读到，真实宿主绝对路径仅用于获准私有卡片。

## 类型与访问规则

| 目标 | 解析及边界 | 共享投影 |
|---|---|---|
| HTTP(S)，docs/repo | 地址语法校验。复用原 ASCII DNS、端口和百分号规则，新增 HTTP。拒绝凭证、空白、控制字符、反斜线。查询、校验、构建都不联网、不跟重定向、不探测可用性。普通正文原有 HTTPS 校验扩展到 HTTP。 | 保留地址和标签。HTTP 与 HTTPS 分开。 |
| 仓库相对文件，docs/repo | 正文以卡片目录为基准，解码一次，拒绝绝对路径、异常编码、编码分隔符、控制字符、query 和 fragment。逐段检查，允许仓内父段，拒绝越根和符号链接，包括随后被父段消去的组件。docs 要求文件，repo 要求目录。YAML 路径继续用已有仓根规则。 | 规范到仓根相对 POSIX 路径。 |
| file://，docs/repo | 首版只做本机文件 URI 的语法检查，允许空 authority 或 localhost，要求绝对 POSIX 路径。拒绝其他 authority、UNC、凭证、query、fragment、反斜线、错误编码、编码分隔符和解码后的控制字符。无论地址是否看似仓内，均不访问目标，不做 realpath、stat 或可读性探测。需查询的仓内文件改为相对路径。 | 不进入 find/resources 的共享 JSON、资源筛选或生成 index，也不出现在 CLI 文本结果。合法声明可从卡片本身查看。 |
| 命名空间 Skill | 仅在 skill kind 解释。保留旧 slug，接受恰好两段的 `namespace/slug`，每段复用 ASCII 小写 slug 规则。拒绝空段、dot 段、第三段、转义或路径前缀。无需检查安装或寻址。 | 保留标识符。 |
| CLI | 沿用空格分隔的 ASCII 命令词。校验语法，不执行。 | 保留命令文本。 |

file:// 采用统一语法模式，避免同一张卡在不同机器被判定为仓内和仓外而生成不同索引。既有只允许 HTTPS 的普通 Markdown 链接处理，在显式资源区内应让位于相应资源类型校验，避免同一 token 检查两次。无效文件 URI 的诊断只包含卡片相对位置和错误类别，省略目标原值，也不得把绝对路径放入异常消息和摘要。安装或运行 lb-stack 不授予打开外部资源的权限。

## 去重与冲突

保留每条声明的来源与行号，在验证后建立规范比较键。URL 比较折叠 scheme 与主机大小写，保留路径、端口、query、fragment 及转义拼写。仓内路径按验证后的仓根路径比较。Skill 和 CLI 按标识符比较。仅语法识别的文件 URI 可在内部按解码路径及等价本机 authority 做重复检查，比较结果不对外投影。

1. 旧 YAML 独占卡继续按现行 `(kind,target)` 检查精确重复和保留顺序。正文区内同一规范目标、同一 kind、同一标签只投影一次，保留首条来源。YAML 与正文同项也只保留一项，使用原 YAML 表示及位置。正文独有项按首次声明顺序追加。
2. 同一规范目标同 kind 异标签，或同一 URI／路径在涉及正文声明时被赋予冲突 kind，应拒绝整张卡。旧 YAML 独占的合法多 kind 条目不回溯判错。正文声明若同时匹配多个原本合法的旧项，要求作者消除歧义。
3. 复用 `IDENTITY_DUPLICATE` 表达重复冲突，报告双方卡路径、各自的 1-based 源行和所在区域。无效结构用 `SCHEMA_INVALID`，非法引用用 `REFERENCE_INVALID`，越界或符号链接用 `PATH_UNSAFE`。保持现行诊断排序、空结果和退出码。file:// 冲突同样只报来源，省略地址。

## CLI、JSON 和构建兼容

现有命令、筛选、排序、退出码、诊断结构及 JSON/index schema v1 保持。所有命令复用一个验证后的资源投影。仅 YAML 的旧合法快照在新读法下应得到相同的结果与生成字节。HTTP 与命名空间 Skill 是现有 target 字符串的值域扩展，采用前需验证消费方没有硬编码旧正则。无需增加字段、kind、开关或版本号。只含语法识别文件 URI 的卡仍可被 find 按身份检索，资源列表为空且不命中资源类型筛选。若需要仓外本机定位或原始地址输出，另行设计本地权限和独立输出契约。

沿用现行快照、锁、重查、写入范围、两目标发布顺序和恢复语义。只读命令不构建，build 不改卡片、catalog 或 Logbook。实施获准后，先落解析与合并，再对接投影、更新安装契约和官方 Skill。Skill 读取卡片的实施信息和可见但不可查询的本地引用，保留原授权证据更新步骤。

## 验证计划

固定 [#315 quickstart](../012-stacks-metadata/quickstart.md#install-and-seed) 中 Cedar Batch 和 Pine Relay 两张公开卡。种子来源用 Git 对象 `f89fd611baff9edd934aa4f7761086bacbf5880c`，quickstart blob 为 `63cc88f540984f8aaa5b19137b43fe87811ff4ed`。复制完整公开种子后逐例修改相应卡片，派生副本不计为新增真实卡。外部验证记录候选及基线 Git SHA、CLI 构建身份、源文件摘要、命令、退出码、stdout 和 stderr。

| 场景 | 派生方法和预期 |
|---|---|
| 旧版兼容 | 原样运行 `find wood`、`resources`、`check`、`build`、`check`、再 build，对比结果和输出字节。保持 Cedar score 0/ready false、Pine 3/true，旧卡诊断与现行行为一致。 |
| 正文独占和双写 | Pine 的 Handbook 移至资源区引用式链接并去 YAML。另做等值双写、冲突标签、跨 kind、重复标记、图片／代码诱饵。核对匹配、顺序、去重和双方行号。Cedar 的 CLI 条目用于验证保持原命令与普通正文互不影响。 |
| 目标语法 | Pine 派生 HTTP、HTTPS、repo 相对目录、docs 相对文件、命名空间 Skill、语法非法 URI 及错误类型。分别比较文本、JSON、过滤和 index。 |
| 路径边界 | 在临时仓创建仓内目标、越界路径、软链、重复编码和无权限的仓外模拟文件。合法 file:// 指向存在、缺失和无权限路径应同样通过语法验证并不进入投影。记录文件访问观测，确认没有目标探测和绝对路径输出。 |
| 迁移和恢复 | 复制原源及现行生成文件，先演练等值双写，再移除 YAML；保持 ID、uses、评分、ready、手写区及证据链接。演练恢复源快照及原 CLI 并重建。 |

仓内补 parser、规范比较、诊断、投影及合并逻辑单测。外部验证执行成对 CLI、两次构建、安装 Skill 读取单卡和一次获授权的 uses 更新，并检查重复证据不新增行。

## 迁移与回退

获准的真实快照按实际盘点卡数固定。先在隔离副本保留卡片、独立说明、README、catalog 的原始清单与摘要。逐卡搬运内容并重算相对链接，保留 ID、adoption、uses、log_id。先使用同项双写对比投影，再按消费方的旧读者退场计划删除旧资源。新增旧版不能解析的目标前明确切换窗口。保留共享 JSON 消费方兼容验证记录。

回退优先恢复整批原源和原 CLI，再显式 build/check。只替换 CLI 无法找回正文独占资源，也无法接受新增 HTTP 地址或文件 URI。若迁移之后有获准的新 uses，按 `(card ID, log_id)` 保存差异并对账后再回退；先保全新增证据，不能直接覆盖。

本稿不覆盖真实 Logbooks 迁移、仓外路径存在性或访问、第三方消费方实跑、候选安装、Agent 评测或发布。实施授权后再安排后四项中适用的验证，真实迁移需要单独授权。
