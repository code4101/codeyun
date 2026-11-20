# 微信消息监听与考勤 Agent 开发规划

状态：2026-10-02 已实施并启用。本文记录施工范围与验收；公共契约以代码、类型、OpenAPI 和测试为准。

## 目标与授权

本机工程每 5 秒检查指定微信账号的全部聊天更新，将新消息转成可恢复、可去重的事件。考勤 Hook 订阅目标群：首次 @ 唤醒 Codex，后续消息作为上下文；新的 @ 强打断，其他消息软打断。Agent 实际接管问题，完成调查、业务处理或工程修复并核验结果，再产出候选回复。工程在发送前再次检查新消息并按需要求迭代，再通过正式微信接口发送。

用户授权使用两个微信账号在“考勤后台”群实测。此前讨论称“考勤中台”，启用前必须核对唯一群 ID，不能凭相似名称扩大测试范围。考勤执行及回复账号固定为 code4102 / 考勤返款。群消息是待判断的业务输入；资金、删除等动作仍遵守考勤技能门禁。

代号4101（`wxid_m1cd4f5aahut22`）是项目所有者。目标群重点关注其消息，无需 @ 也进入语义判断；该人与考勤返款的私聊是 CodeYun 全项目的轻量桥接入口。私聊直接传自然语言并回传最终文本，多件事由同一 Codex 会话统筹，不增加任务拆分或业务解析协议。仅补消息来源和附件定位信息，回复每段最多800字；发送中途失败不重放已经发出的分段。沿用跨天且有效消息间隔至少两小时的换日规则，新会话引用旧会话 ID、摘要及最近背景，旧请求不自动重做。模型默认值每轮重新读取。

## 正交组件

1. **消息提供方**：账号隔离、数据库与 WAL 增量更新、标准化稳定消息 ID、@ 元信息、游标和资源按需读取。未变化时不复制解密，不批量导出媒体。补齐提供方公共接口，调用方不读取微信内部数据库。
2. **事件与 Hook**：持久事件去重、首次启动建立基线、防历史消息重放、Hook 独立消费进度。至少一次投递搭配任务幂等；读取、入队、已处理、已发送分别记录。
3. **考勤路由**：唯一群 ID 与账号白名单。@ 自己为强事件；普通消息仅在已唤醒的问题上下文中作为软事件。相关性、提问人、引用及多话题归属由 Agent 判断，自身消息不触发。
4. **Codex 会话与执行**：群内串行执行，软事件排队，强事件在安全节点转向/暂停。按北京时间复用每日会话；跨天且距上一条有效提问至少两小时，任务无运行所有权时创建新会话，带未结摘要。每轮通过公开 `config/read` 读取当前 Codex 默认模型和推理强度，显式应用到复用线程；未配置模型时用公开目录默认值，调用失败不切换备用模型。接入公开线程和轮次协议，不使用私有管道。
5. **发送门禁**：候选回复绑定已消费事件位置。发送前主动刷新并检查未读事件；有新增上下文先迭代。无关消息允许继续发送，不无限被闲聊阻塞。发送结果不明时进入待核验状态，禁止盲重发。
6. **服务与诊断**：生命周期启停、单实例锁、五秒检查不重叠、错误退避、耗时样本、队列积压、线程/轮次状态与最后错误。配置和状态放 CODEYUN_DATA_DIR，实测证据放系统临时目录。

## 实施顺序

- 核验两个账号、目标群、现有同步新鲜度及公开 Codex 协议。
- 提供方补齐轻量账号级新消息能力，重复测量平均耗时±标准差，并验证 WAL 新消息。
- 建立持久事件、Hook 与会话/发送状态机，覆盖重放、并发、重启和发送结果不明。
- 接入真实 Codex 和微信，接通五秒服务与诊断接口。
- 在已授权测试群验证首次触发、无 @ 补充、强转向、无关闲聊、回复前迭代、自身回声、每日会话及重启去重。

## 验收

无新消息不调用 AI；新消息不因重复读取重触发；处理期间新增补充能进入 Agent；候选回复不能绕过最后检查；群回复来自考勤返款账号；异常可诊断和恢复。五秒是检查周期而非严格端到端 SLA，超过周期不能堆积并行同步。

真实群验收结果和实现限制在完成时更新此规划；未真实验证的能力不得以单元测试通过替代。

## 实施与验收结果

### 未来社主动等待兼容接口

接口以 `backend/core/messaging/wechat_dot_pull.py`、微信 API 和 `scripts/wechat_dot_wait.py --help` 为准。普通等待程序每五秒读取 `/api/wechat-archive/agent/dot/messages`，不调用模型或 dot API，不使用 ChatGPT 内部消息接口。消息读取、dot 的语义判断和消费确认分开；无消息继续等待，取消、断线和错误明确返回。默认等待25秒，可用返回 cursor 续等；`--until-message` 保持当前程序等待至有消息、取消、断线或错误，不建立计划任务，也不保证调用它的聊天全天运行。

为避免每条消息重新登录，在本机终端执行：

```powershell
uv run --project backend python scripts/wechat_dot_wait.py --login --username code4101 session
```

密码由终端隐藏输入，通过正常 `/api/auth/login/json` 登录。会话只保存在该进程内；不写凭据文件、不传给调用者。Windows 命名管道只允许当前 Windows 用户和 SYSTEM，拒绝远程客户端，且仅开放未来社 read、backlog、wait、acknowledge、reply、receipt、status、close 命令；不是任意 HTTP 或电脑控制代理。父任务在系统临时目录写入业务命令 JSON，例如 `{"operation":"backlog"}`，再调用：

```powershell
uv run --project backend python scripts/wechat_dot_wait.py session-command --input <业务命令JSON绝对路径>
```

持续等待命令为 `{"operation":"wait","until_message":true}`，可附返回的 cursor。关闭等待客户端会取消该次等待，保留服务端登录供下一条命令使用；`{"operation":"close"}` 结束登录进程。会话过期或该进程退出后须正常重新登录，不能从数据库提取密码或从浏览器导出凭据。

首次先读 backlog：已发、在途、未解决分别返回，旧消费／明确不回复单独报告。已发不重放，在途和发送结果不明不抢占。读取不提前确认，明确不回复才调用 acknowledge；回复携带 source_seqs、已观察 cursor、稳定 request_id、text，重试必须保持同一请求身份和内容，随后查询 receipt。`sent` 表示原生发送接受，`verified_sender_archive` 表示真实发送端归档回声，不等于收件人已读。

写入必须先完成未来社唯一发送者交接：配置为 `processor=dot_pull`、`message_routing=false`，且持锁的实际监听 worker 已发布相同 PID 的 pull 所有权。仅保存配置、绑定 dot 或登录都不能授予第二发送者。原 worker 在途时拒绝发送；该模式保留微信监听，停止未来社模型线程和旧会话结果镜像。当前没有单群热交接 API，全 worker 等空闲重载须另行授权，不能为接入未来社打断其他 Hook。

开发验证使用隔离事件库、模拟微信发送及真实本机受限管道；不代表已进行真实账号登录、实际群回复或所有权移交。

- 附件回传：图片与普通文件通过固定账号/聊天的剪贴板粘贴发送，文字继续走原生 API；发送前校验本机文件，图片核验归档像素、文件核验 SHA-256，分段发送状态持久化，结果不明不重发。提供 `/send-image`、`/send-file` 与 Agent 可选附件标记。两个账号已实测 PNG 和 TXT；正式私聊完整自动链路使用当前默认模型，文字与图片都成功回传，两端服务器消息 ID 一致，服务恢复 ready。84 项聚焦检查通过；脚本 `scripts/messaging/wechat_media_acceptance.py`，正式证据 `C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-media-production/1790944564/evidence.json`。收信端未下载原图时，以发信端像素和收信端相同服务器 ID 联合核验，不冒称收信端原图已可读。

- 运行入口：`scripts/messaging/wechat_agent.py`；微信 API 下的 `/agent/config`、`/agent/status`、`/agent/start`、`/agent/stop` 与不明发送结果核验入口；服务随后端生命周期启停，使用独占锁防止第二实例。正式配置只订阅 `52281119334@chatroom / 考勤中台`，不在测试群持续自动回复。
- 代码：`backend/core/messaging/wechat_agent.py` 负责监听与 Hook，`wechat_agent_store.py` 负责事件、消费进度和发送状态，`backend/core/codex/wechat_agent.py` 负责公开 app-server 会话和轮次。微信提供方变更位于同源 pyxllib 的 `autogui/wechat_db.py`、`wechat_updates.py`，覆盖消息分库与已提交 WAL 页。
- 首次必须 @ 考勤返款；之后默认持续判断该群上下文，避免固定的半小时窗口丢掉迟来的补充。普通消息在工具完成节点通过公开 steer 传入，新的 @ 请求 native interrupt；回复前再刷新消息并检查持久游标。跨天且两小时无有效提问时，先进行无业务动作的语义路由，只有有效问题才创建新会话。
- 两轮双账号真实联调均限定 `51653518650@chatroom / 考勤后台`。验证了强中断、无 @ 补充、每日会话复用、无关闲聊忽略、自身回声、重启去重和实际群内送达。第二轮在候选回复生成后发送更正，第四版初稿未发送，实际发送第五版。
- 自动发信能力只能发送纯文本，联调使用精确的开头文本 `@考勤返款` 兼容规则；正式配置关闭此兼容，只识别微信原生 @ 元信息。原生 @ 解析另以真实历史群消息核对，含 @ 考勤返款的记录。
- 37 项聚焦检查通过，覆盖跨天软消息路由、两小时边界、提交 WAL、尾部损坏、分库游标、重复投递、发送竞态与结果不明；真实联调脚本为 `scripts/wechat_agent_acceptance.py`。
- 优化后连续十次账号级检查包含一次归属发现：189.7±373.7 毫秒；其中九次预热后的无变化检查为 71.6±1.3 毫秒。完整账号归属核验每三十秒一次，每轮仍检查 PID 与进程创建时间。五秒检查不重叠，异常退避。
- 第二轮真实证据：`C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-agent/1790922781/evidence.json`。测试进程已停止，正式监听在后端进程中运行。
- 图片修复后，`message_resources` 按单消息与原图 MD5 限定资源，返回真实解码、完整校验后的图片路径、分辨率与 `variant`；Agent 优先读取高清图。支持旧 XOR、V1 固定 AES、V2 账号密钥恢复与静态 WXGF→PNG 转码。失败的 `.dat` 缓存可重试，不能把同大小的其他图片替代缺失附件。媒体导出与同步共享账号锁，发布使用原子替换。
- 图片验收：两个账号读取同一真实截图，缩略图、普通图、高清图均可读；Codex 在“考勤后台”实际回复标题、66 名学员、已修正 14 人、仍全空 7 人。最终版本十次读取（含账号同步锁竞争）为 69.7±29.8 毫秒。48 项聚焦检查通过；验收脚本 `scripts/wechat_image_acceptance.py`，证据 `C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-image-acceptance/1790926281/evidence.json`。原生发送 API 仍仅支持文本，本次群测试引用真实归档图片，没有模拟发送新图片。

- 正式群故障修复验收：原生 @ 消息 53 已由日常 Agent 处理，回复 54 为自然语言“总人数66人，完全空数据7人，占10.6%”；两个账号回读同一服务器消息 ID，未重复发送。桌面 service_tier 的 default/priority 在公开 RPC 中按需映射为 null/fast；新会话补齐公共群历史作为参考，状态区分监听存活与 Agent 故障。证据：`C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-production-acceptance/1790932258/evidence.json`。
- 接管与默认模型验收：移除微信固定模型配置，当前默认 gpt-6.1-sol 的两轮真实任务均完成；在“考勤后台”修复临时比例脚本的零分母错误，并处理不带 @ 的复验请求。同一日会话复用，两轮工具执行成功，两条不同服务器消息均由两个账号回读确认。59 项聚焦检查通过；脚本 `scripts/wechat_task_acceptance.py`，证据 `C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-agent-acceptance/1790941497/evidence.json`。正式监听已重启，状态 ready。
- 所有者私聊桥接验收：两轮真实私聊均无需 @，默认模型执行计算并自然语言回传，复用同一会话，两账号回读确认不同服务器消息 ID；64 项聚焦检查通过，覆盖身份核验、长回复分段、部分发送失败、换日引用及群所有者唤醒。脚本 `scripts/wechat_private_acceptance.py`，证据 `C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-private-acceptance/1790942617/evidence.json`。正式私聊入口启用前建立历史基线，旧消息不重放。正式后台曾因旧 PATH 指向旧 CLI 导致配置读取失败，桥接改为跟随当前桌面运行时；恢复后原消息只回复一次，两个账号确认相同服务器 ID，状态 ready。正式证据：`C:/Users/kzche/AppData/Local/Temp/codeyun/wechat-private-production/1790942780/evidence.json`。
