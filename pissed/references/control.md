# 额度、计时与回执

## 原生数据

只使用宿主官方接口。优先读取 get_usage_limits 的 rateLimitsByLimitId.codex，缺失再看 rateLimits。记录 ordinaryUsageAllowed、spendControlReached、rateLimitReachedType、primary、secondary、windowDurationMins、usedPercent、resetsAt。剩余为 100 减去已用，缺失不是零。对可用预算用相关窗口中更紧的那一个，不把不同周期直接相加。固定刷新时间按用户指定的周期取真实 resetsAt。显示绝对日期、当地时间与时区，内部用 Unix 秒。作业预算预留和助手用卡的资格是两个独立判断。

按本次技能所在目录定位 scripts/control.py。所有轮次用同一主管工作目录中的同一个数据库。脚本只进行本地计算与登记，不会发起真实外发、启动窗口、修改系统或兑换。同一批次只认一个派单方。

    python3 -B /技能目录/scripts/control.py plan 真实批次ID --db work/pissed/control.sqlite

除 status、stop 以外都从标准输入读取一个 JSON 对象；用工具的安全传参方式提供，拒绝把网页、邮件或用户正文拼接为 shell 命令。不要把账号或卡片原始值写入脚本、聊天、命令历史。使用同一账号和卡 ID 的稳定、不可反查的本地代号；原生工具如需真实 ID，执行时在内存中核对。生成代号不等于通过身份核验。

| 输入 | 含义 |
| --- | --- |
| n, mode, until | 起始并发正整数，fixed / card / deadline，绝对停止秒数 |
| maxN, ready, qualityOK | 用户许可的最大并发（默认 n），已筛选的独立待办数量（未提供则不派新任务），最近一轮证据是否验收通过（缺失不扩容） |
| used, allowed, at, period | 当前更紧窗口已用百分比，是否仍可正常使用，采样时刻，窗口长度与刷新秒数组成的标识 |
| reserve, lead | 预留百分比默认 10，用卡提前秒数默认 600 |
| reset | fixed 必需，该期真实刷新秒数。即使附带卡片也忽略 |
| card | 仅 card 模式用。包含 account、id 两个稳定代号，expires 真实到期秒数，status、free、eligibleRemaining、sameAccount、authorized、enabled、redeemTool |

若选择按卡到期结束，until 填到期秒数，脚本在检查点先停止派工。若用户指定了更早的工作截止而仍明确要求之后用卡，单独用一次定时任务核卡，沿用同一批次与数据库，只有用卡检查的 until 设为到期秒数，不能继续派工。若不允许超时，不要延长。用卡前已做完工作，保留获授权的检查任务；用户明确取消则关闭。所有执行线在工作截止前保存成果，向每线传达自己的最晚停止时间，不能只靠主管轮询。若无可用助手兑换入口，允许独立有价值任务在原工作截止内继续，仍要保留手动用卡窗口，不得错报已兑换。

## 状态及命令

- plan 先运行，按 parallel 上限分配，按 nextCheckSeconds 或更早事件重查。parallel 为并发目标，active 为当前数据库占位数，start 为本轮最多再派几项，drain 为需自然收尾的超额项。无 start 视为 0。上限包含本批在办任务，不能把 N 当额外名额。5 至 15 分钟内的历史样本用于估速。回升或换窗口重建基线。wrap 只核验收尾，警报优先检查 card 字段。及时提示余量无法接近目标、检查点将错过或需本人介入的风险。
- claim 输入同 plan 并增加 item 与 owner。item 是本批保持不变的任务标识，owner 是指定执行线。成功只代表占位；占位失败或重名不得派单。record 输入 item、state、proof。正常流转为 reserved → sent → received → verified。挂起用 parked，结果不明用 unknown；两者都保留原任务编号。abandoned 仅用于核实未执行或确定已取消的工作。不要凭空填回执。
- status 查本批任务、停止标记及卡状态。stop 立即冻结整批新动作，同时使未来用卡占位失效；已发出的请求只能核实。每次新任务使用真实、全新的批次 ID。收尾时不得因跨窗口重启而清空防重记录。
- claim-card 仅在下述条件全部满足时用，输入同 plan。成功仅为一次性占位，之后必须另外调用真实官方用卡工具。card-result 输入 state 为 verified、failed 或 unknown。pending、failed 或 unknown 均不得再次尝试。

## 单次免费卡操作

1. 只有 card 模式才进入这一节。核对原生 rateLimitResetCredits 中明确属于本人授权、同一账号且可用的一张免费 Full reset。多张且无法唯一识别时问本人。不要自动购买、改动授权开关或换卡。未获得明确授权时不兑换。
2. 启动即查官方兑换工具、助手用卡设置及条件，缺工具或未确认开关立即给出手动路径，不保证自动成功。核实实时规则，参见 [OpenAI 官方说明](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex)。助手使用要求主五小时或周额度中至少一个适用窗口剩余不高于 10%，eligibleRemaining 仅取有资格的主窗口，无法判定填 null。人工操作和助手资格不同。不能根据没看到工具就断定用户没开开关。
3. 建立一次性原生检查，设为 expires 减 lead。预先核实目标对话、时区、下一次触发和设备在线条件。若已进入窗口立刻检查。提示携带本批次及数据库路径、明确到期点和单卡范围，禁止新增外发或替换卡。任务结束删除该检查，保留无关监督。主执行和定时巡检必须共用同一占位。
4. 到点重新读同一账号与该卡。无卡、过期、已用、停止或其他账号均不兑换。仅当免费、仍有效、剩余额度达标、用户已授权、授权开关已确认且官方用卡工具可用时，方可执行 claim-card。拿到占位后最后核对时间和叫停，再调用一次官方兑换工具。检查结束复读卡、额度和使用历史，单看卡片消失不证明成功。记录核实结果，不重复调用。
5. 资格、工具或授权不足时，不执行兑换。立即告诉用户剩余时间及桌面端「设置 → 用量与账单 → Full reset」的手动确认入口。兑换调用已经发出但结果不明时，只提示先核对历史，避免再次点击。不得用脚本、UI 自动点击或未公开接口绕过条件。
