# pissed.skill · 尿急

**Take a break. Codex can take it from here.**

> *Humans have to piss. Well, GPT never gets pissed.*

**It’s 1 am. You’re ready for bed. You have 60% of your weekly quota left, and it refreshes at 6 am.**

Open the chat where you’ve been looking for work or researching a question. Tell `$pissed` which lead to follow and how much quota to keep in reserve. Codex can spend the next five hours building on what you’ve already learned.

- **1 am · Pick a direction.** Check your shortlist of employers for new openings, or follow up on two papers in your notes that disagree.
- **By 6 am · Save the work.** As the night goes on, `$pissed` adjusts the number of parallel chats based on time, usage and review results. It saves new findings, evidence and next steps before the refresh.
- **8 am · Get the update you scheduled.** Wake up to a short note in the same chat. See what changed, decide which lead is worth pursuing and pick up the conversation there.

[Download the skill](https://github.com/RuochongZhu/pissed.skill/releases/latest/download/pissed.zip) · [Quick start](#quick-start) · [Pacing demo](#pacing-demo) · [Workflow](#workflow) · [Parallel work](#long-running-parallel-work) · [中文](README.md)

![A cartoon Jensen Huang takes a bathroom break while a computer in sneakers types at full sprint on a treadmill.](assets/pissed.png)

*AI-generated parody. No endorsement by the person depicted or his company is implied.*

## Which skill do I need?

| Your situation | What to use |
| --- | --- |
| Your quota refreshes soon and you’d like to make progress overnight. | **Use `$pissed` on its own.** Choose a lead in your ongoing chat and wrap up by your account’s scheduled refresh. |
| Following announcements about extra resets takes time, and it’s easy to forget one. | **Use `$pedal` (Pedal Shoes Off) on its own.** It tracks Tibo’s public posts and reminds you in local time. With cross-chat reminders enabled, you can also see a notice when you next message another local chat. |
| You hear about an extra reset and want to use your remaining quota for research. | **Start with `$pedal`, then use `$pissed`.** The alert starts no work. You pick the question to pursue in your research chat. |

This repository’s download contains only `$pissed`. It works independently. The optional companion skill `$pedal` is installed separately.

## Quick start

1. [Download pissed.zip](https://github.com/RuochongZhu/pissed.skill/releases/latest/download/pissed.zip). Unzip it and place the `pissed/` folder in `~/.codex/skills/`. Check any existing version before replacing it.
2. Make sure Python 3.9 or later is available. The scripts use only the standard library.
3. In an ongoing chat where `$pissed` is available, specify the notes and sources it can use this time. If you need to start a new chat, share your last progress file.

**For a job search**

```text
$pissed Continue the job search in this chat using my previous role and location
preferences. Check my application tracker for duplicates. Start with the employers
on my shortlist, then use terms from promising openings to find related roles.
Keep the original links, reasons each role fits and any conditions I need to review.
Screen only. Do not apply or contact anyone.
```

**For research**

```text
$pissed Pick up the two papers with conflicting results from our literature notes.
Compare their samples and methods, then follow citations for possible explanations.
Record evidence on both sides, with sources and locations in the original papers.
If a full text is unavailable, mark it unverified and keep checking other sources.
```

**Add tonight’s instructions to either prompt.** This example assumes it’s 1 am and your account shows a 6 am refresh. All times are local.

```text
Keep 10% of my quota in reserve. Start with one worker chat and use up to three.
Wrap up before the 6 am refresh or sooner if you reach the reserve. Append the
findings and open questions to progress.md in this project. Preserve prior entries.
At 8 am, send an update in this chat only. Do not restart work.
Confirm before I go to bed that the reminder is scheduled.
```

The 8 am notification requires scheduled tasks in Codex and a separate reminder set before bed. Sleep or quitting the app may delay it. Each run uses only the sources and permissions you specify.

## What you might see at 8 am

These are illustrative updates from two ongoing chats.

| Chat | Overnight progress | Where to pick up |
| --- | --- | --- |
| Job search | Four new openings remain after removing duplicates and past applications. Two use job titles you hadn’t searched for. | Review those two roles and decide whether to add the titles to future searches. |
| Research | One paper measured effects after 7 days and the other after 90. Both passages are marked in the notes. Whether timing explains the disagreement remains open. | Look for a study reporting both time points to test the explanation. |

Next time, ask `$pissed` to read `progress.md` and follow the lead you chose. Each run has a deadline, and the record grows from one session to the next.

## Pacing demo

**2 → 4 → 6 → 3 → 1 → 0**. These are the target chat counts from the offline demo. At minute 25 there’s still plenty of quota, but a review fails. Only one chat gets a repair assignment.

| Time elapsed | Target chats | Decision |
| --- | ---: | --- |
| 0 min | 2 | Start with the count you chose. |
| 5 min | 4 | Usage is below target, the last review passed and independent tasks remain. |
| 10 min | 6 | There’s room for more work. Reach the cap you set. |
| 20 min | 3 | Usage climbed. Assign less work and let active tasks finish. |
| 25 min | 1 | A review failed. Fix the problem first. |
| 120 min | 0 | The deadline arrived. Stop assigning work. |

Actual launches depend on available windows and independent tasks. If you give only a starting count, it also sets the maximum. When the queue is done, you get the results early.

<details>
<summary><strong>See the math and run the demo</strong></summary>

With two hours left, 80% remaining and a 10% reserve, the target is **(80 − 10) ÷ 2 = 35 percentage points per hour**. Codex normally reviews the last 5 to 15 minutes of usage every 5 minutes and on key events. Pace changes are at least 5 minutes apart.

- **Below 80% of target**, add up to two chats per round if recent work passed review, independent tasks remain, more than 10 minutes are left and the remaining quota exceeds the reserve by more than two percentage points.
- **At 80% to 120%**, usually hold steady. Insufficient usage samples or missing review evidence prevent expansion.
- **Above 120%**, assign less work. Only short tasks get assigned in the final five minutes. New assignments stop in the final minute or at the reserve.

Run these commands from the root of the [source tree](https://github.com/RuochongZhu/pissed.skill/archive/refs/heads/main.zip). The simulation uses synthetic data, opens no chats, makes no network calls and consumes no account quota.

```sh
python3 -B pissed/scripts/demo.py
python3 -B -m unittest discover -s tests
```

</details>

## Workflow

![Set the scope and deadline, check each window, then review stop conditions, blockers and quality before adjusting concurrency. Reconcile results at handoff.](assets/workflow-en.svg)

[Full-size diagram](assets/workflow-en.svg) · [Skill instructions](pissed/SKILL.md) · [Preflight](pissed/references/preflight.md) · [Dispatch](pissed/references/dispatch.md) · [Usage and resets](pissed/references/control.md)

## When to stop

| Mode | What Codex does |
| --- | --- |
| Scheduled refresh | Finish by the official refresh or an earlier deadline you choose. Skip redemption. |
| Custom deadline | Use your date, time and time zone. Skip redemption. |
| Free reset | Work first. Check eligibility 10 minutes before expiry by default. Attempt once at most with separate permission, confirmed eligibility and the official tool. Verify the outcome. |

An authorized reset check can stay scheduled if work finishes early. Cancelling the whole run also cancels any future redemption. If prerequisites are missing, Codex alerts you. If the result is uncertain, it checks the history. No automatic retries or purchases.

## Before you step away

- **Check what Codex can run.** Parallel chats, scheduled reviews, usage readings and redemption each require the corresponding Codex tools. Local scripts only calculate targets and track work. Shared usage and delayed readings can affect the final balance.
- **You choose the inputs.** The skill ships without personal data or preset tasks. Other conversations are out of scope by default. Keep run records in your local workspace and leave private inputs, credentials and databases out of version control.

## Long-running parallel work

Suppose a careers site asks you to sign in again overnight. In the morning, you want the openings from other employers and a note telling you which page still needs your attention. Here’s how `$pissed` handles that and other common interruptions.

| What can go wrong | How `$pissed` handles it | What you can do |
| --- | --- | --- |
| **A chat lacks a tool or source** | Each worker runs its own read-only preflight to check tools, inputs and access. A successful check in one chat covers only that chat. | Specify the folders, sites and sources this run can use. |
| **The screen locks during a desktop task** | On Mac, each worker checks the session lock, screen saver, password delay and display timer, then tests access to the target window. Current access and unattended risks are reported separately. | Sign in where needed before stepping away. The skill never unlocks your device or fakes activity to keep it awake. |
| **The computer sleeps, the network drops or Codex quits** | Even background tasks check Mac power, lid state, sleep timers and temporary sleep prevention. After wake, workers recheck access, checkpoints and pending actions. | Keep the computer awake, Codex running and required connections available. Scheduled checks can be delayed while offline. |
| **Lots of chats, nobody following up** | One chat supervises each run. With monitoring enabled, it checks progress, usage and blockers every five minutes and at key events, then assigns independent work to available chats. | Specify which chats it may reuse, how many it may open and the concurrency cap. |
| **One chat needs permission** | It records the step awaiting approval and pauses work that depends on it. Other chats can still check public listings while a careers site waits for sign-in. | Review pending decisions when you return. The skill cannot approve on your behalf or treat silence as consent. |
| **A quiet chat might still be working** | After ten minutes without progress, it checks for ongoing computation. If dispatch times out, it checks receipts and outputs before retrying. It avoids resubmitting actions with unknown outcomes. | Check the original service if an external action still has no verifiable outcome. |
| **One worker gets stuck** | Once the original worker has stopped and nothing is in flight, an authorized idle worker passes preflight and resumes the same task ID. If A checked four papers, B starts with paper five. Healthy work stays put. | Specify eligible chats and sources. External actions such as applications and payments never transfer. |
| **Chats duplicate work or overwrite each other** | Dispatch and execution each have a single-use check. Late receipts from a previous owner cannot overwrite new progress. Only one chat writes to a shared file. Other chats save separate results. | Choose an output folder and identify records to preserve. |
| **Too many chats drain quota or too few leave time unused** | It adjusts concurrency using time left, usage and review results. It slows near the reserve and stops new assignments at the reserve or deadline. | Set a deadline and reserve. In-flight work and reporting delays can affect the final balance. |
| **Results drift from the goal or lack evidence** | The supervisor checks outputs against the original request and prioritizes fixes after a failed review. The handoff separates verified results, open questions and unfinished work. | Define what counts as evidence, such as an employer’s original listing or a paper citation for each claim. |
