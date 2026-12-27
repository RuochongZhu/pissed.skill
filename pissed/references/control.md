# 额度、计时与回执

## 原生数据

用 get_usage_limits 读实际返回的 Codex 额度。优先 rateLimitsByLimitId.codex，缺失再看 rateLimits。检查 primary 和 secondary 的 windowDurationMins，300 为 5 小时，10080 为 7 天。位置和套餐名不能代替时长。只报告已返回的窗口，缺失值不可当作零或无限。每个窗口的剩余比例为 100 减 usedPercent，刷新时间用本窗口的 resetsAt。用绝对日期、时间和用户时区给用户看，内部传 Unix 秒。窗口时长不等于距刷新还剩多久。

首次开工向用户说清各窗口的余量、刷新时间、预留和本轮停止条件。只有一个明确窗口时直接使用。多个窗口时，用户指定「5 小时」「本周」或「下次刷新」就直接按其选择。若只提「额度快到期」而无法判断，和其他启动问题一起问按哪次刷新收尾。已给出具体工作截止时间且无需绑定刷新时用 deadline。通知时间不作工作截止。单一预留比例作用于每个窗口，可按用户要求分别设置，尤其是短窗口刷新后仍要保留的周额度。预留是停止派单的阈值，在途工作和延迟统计可能导致偏差。

## 同时检查多个额度窗口

每次 plan、claim、dispatch 和 handoff 都传 usage。仅保留下列结构里的额度字段，按原样保留 null，删除账号、充值和卡片信息。例子用模拟值，实际调用须替换时间与读数。这里按 5 小时刷新收尾，各保留 10% 和 30%。

```json
{
  "n": 1, "maxN": 3, "ready": 2, "qualityOK": true, "at": 1000,
  "mode": "fixed", "until": 8200, "targetMinutes": 300,
  "reserves": {"300": 10, "10080": 30},
  "usage": {
    "ordinaryUsageAllowed": true,
    "rateLimitsByLimitId": {"codex": {
      "limitId": "codex", "spendControlReached": false, "rateLimitReachedType": null,
      "primary": {"windowDurationMins": 300, "usedPercent": 20, "resetsAt": 8200},
      "secondary": {"windowDurationMins": 10080, "usedPercent": 45, "resetsAt": 604000}
    }}
  }
}
```

- fixed 的 targetMinutes 为目标窗口分钟数，或用 "next" 表示用户明确选择最近一次刷新。until 填原先确认的绝对截止，若没有更早期限则填选定的刷新时间。同一批次不能滚入目标窗口的新周期。choose_window 时说明可选周期并问清，check_usage 或 refresh_sample 时暂停新派单并复查。无法获取数据就告知用户，不能删掉窗口绕过限制。
- windows 分别给出用量状态和调速依据。每个窗口按「剩余百分点减本窗口预留」除以到本轮截止或该窗口刷新中较早者的小时数来算目标。比较各自的实际速度与目标速度之比，按最高比值控制并发。百分比不可相加，也不能把某个窗口的百分比直接换算成另一个。limitingMinutes 标识当前约束，样本不足时只是预留余量提示。重置后只重建该窗口的样本。
- 任一窗口达到预留，立即停止派单并保存进度。用户已明确授权跨过中途刷新的长期批次，可在 recheckAt 重新读额度，仅在原截止前、所有窗口均恢复到预留以上且仍获授权时继续。若只要求做到下次刷新，则到点收尾。只刷新一个窗口不代表另一个也恢复。用卡资格始终独立核实。

按本次技能所在目录定位 scripts/control.py。所有轮次用同一主管工作目录中的同一个数据库。脚本只进行本地计算与登记，不会发起真实外发、启动窗口、修改系统或兑换。同一批次只认一个派单方。

    python3 -B /技能目录/scripts/control.py plan 真实批次ID --db work/pissed/control.sqlite

除 status、stop 以外都从标准输入读取一个 JSON 对象；用工具的安全传参方式提供，拒绝把网页、邮件或用户正文拼接为 shell 命令。不要把账号或卡片原始值写入脚本、聊天、命令历史。使用同一账号和卡 ID 的稳定、不可反查的本地代号；原生工具如需真实 ID，执行时在内存中核对。生成代号不等于通过身份核验。

| 输入 | 含义 |
| --- | --- |
| n, mode, until | 起始并发正整数，fixed / card / deadline，绝对停止秒数 |
| maxN, ready, qualityOK | 用户许可的最大并发（默认 n），已筛选的独立待办数量，含可接手的断点（未提供则不派新任务），最近一轮证据是否验收通过（缺失不扩容） |
| usage, at | 当前各窗口读数、官方许可状态和采样时间。旧式 used、allowed、period 仅兼容单窗口旧任务，不能用来压缩双窗口 |
| reserve, reserves, lead | 统一预留默认 10，reserves 可用分钟数字符串分别指定，用卡提前秒数默认 600 |
| targetMinutes, reset | fixed 依据 targetMinutes 选择窗口并从 usage 读时间，旧式输入必须带 reset。固定刷新模式跳过用卡 |
| card | 仅 card 模式用。包含 account、id 两个稳定代号，expires 真实到期秒数，status、free、eligibleRemaining、sameAccount、authorized、enabled、redeemTool |

若选择按卡到期结束，until 填到期秒数，脚本在检查点先停止派工。若用户指定了更早的工作截止而仍明确要求之后用卡，单独用一次定时任务核卡，沿用同一批次与数据库，只有用卡检查的 until 设为到期秒数，不能继续派工。若不允许超时，不要延长。用卡前已做完工作，保留获授权的检查任务；用户明确取消则关闭。所有执行线在工作截止前保存成果，向每线传达自己的最晚停止时间，不能只靠主管轮询。若无可用助手兑换入口，允许独立有价值任务在原工作截止内继续，仍要保留手动用卡窗口，不得错报已兑换。

## 状态及命令

- plan 先运行，按 parallel 上限分配，按 nextCheckSeconds 或更早事件重查。parallel 为并发目标，active 为当前数据库占位数，start 为本轮最多再派几项，drain 为需自然收尾的超额项。无 start 视为 0。上限包含本批在办任务，不能把 N 当额外名额。5 至 15 分钟内的历史样本用于估速。回升或换窗口重建基线。wrap 只核验收尾，警报优先检查 card 字段。及时提示余量无法接近目标、检查点将错过或需本人介入的风险。
- 新批次严格执行[派发和接管协议](dispatch.md)。claim 在 plan 字段上加 item、owner、kind、desktop。正常流转为 reserved → sending → sent → received → verified。派发前 dispatch，收件方 begin。record 携带 item、owner、generation、state、proof。仅旧批次保留不含 kind 的旧认领与回执协议，不升级在途记录，也不允许转手旧任务。
- status 查本批任务、停止标记及卡状态。assignments 提供当前代次与截止，transfers 保存每次接管的原因、原执行者、断点、剩余范围和接手人。stop 立即冻结整批新动作，同时使未来用卡占位失效；已发出的请求只能核实。每次新任务使用真实、全新的批次 ID。收尾时不得因跨窗口重启而清空防重记录。
- claim-card 仅在下述条件全部满足时用，输入同 plan。成功仅为一次性占位，之后必须另外调用真实官方用卡工具。card-result 输入 state 为 verified、failed 或 unknown。pending、failed 或 unknown 均不得再次尝试。

## 单次免费卡操作

1. 只有 card 模式才进入这一节。核对原生 rateLimitResetCredits 中明确属于本人授权、同一账号且可用的一张免费 Full reset。多张且无法唯一识别时问本人。不要自动购买、改动授权开关或换卡。未获得明确授权时不兑换。
2. 启动即查官方兑换工具、助手用卡设置及条件，缺工具或未确认开关立即给出手动路径，不保证自动成功。核实实时规则，参见 [OpenAI 官方说明](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex)。助手使用要求主五小时或周额度中至少一个适用窗口剩余不高于 10%，eligibleRemaining 仅取有资格的主窗口，无法判定填 null。人工操作和助手资格不同。不能根据没看到工具就断定用户没开开关。
3. 建立一次性原生检查，设为 expires 减 lead。预先核实目标对话、时区、下一次触发和设备在线条件。若已进入窗口立刻检查。提示携带本批次及数据库路径、明确到期点和单卡范围，禁止新增外发或替换卡。任务结束删除该检查，保留无关监督。主执行和定时巡检必须共用同一占位。
4. 到点重新读同一账号与该卡。无卡、过期、已用、停止或其他账号均不兑换。仅当免费、仍有效、剩余额度达标、用户已授权、授权开关已确认且官方用卡工具可用时，方可执行 claim-card。拿到占位后最后核对时间和叫停，再调用一次官方兑换工具。检查结束复读卡、额度和使用历史，单看卡片消失不证明成功。记录核实结果，不重复调用。
5. 资格、工具或授权不足时，不执行兑换。立即告诉用户剩余时间及桌面端「设置 → 用量与账单 → Full reset」的手动确认入口。兑换调用已经发出但结果不明时，只提示先核对历史，避免再次点击。不得用脚本、UI 自动点击或未公开接口绕过条件。
