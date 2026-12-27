# pissed.skill · 尿急

**Take a break. Codex can take it from here.**

> *Humans have to piss. Well, GPT never gets pissed.*

**You have 60% of your weekly quota left, two hours until it refreshes, six documents to review and a meeting starting now.**

Go straight to `$pissed`. Tell it what to finish, how much quota to keep and how to check the work. It schedules parallel Codex chats around your account’s next refresh.

- **How many chats should run?** It adjusts the count within your cap as time, usage and review results change.
- **What if one file needs approval?** It notes the missing permission so the other chats can keep reviewing the remaining five.
- **What’s waiting after the meeting?** One checklist with links to the reports, evidence for each finding and decisions that still need you.

[Download the skill](https://github.com/RuochongZhu/pissed.skill/releases/latest/download/pissed.zip) · [Quick start](#quick-start) · [Pacing demo](#pacing-demo) · [Workflow](#workflow) · [中文](README.md)

![A cartoon Jensen Huang takes a bathroom break while a computer in sneakers types at full sprint on a treadmill.](assets/pissed.png)

*AI-generated parody. No endorsement by the person depicted or his company is implied.*

## Which skill do I need?

| Your situation | What to use |
| --- | --- |
| Your own quota refresh is coming up, or you have a delivery deadline. | **Use `$pissed` on its own.** Pick the quota window or set a deadline. It schedules and checks the work. |
| Following announcements about extra resets takes time, and it’s easy to forget one. | **Use `$pedal` (Pedal Shoes Off) on its own.** It tracks Tibo’s public posts and reminds you in local time. With cross-chat reminders enabled, you can also see a notice when you next message another local chat. |
| You hear about an extra reset and want to line up work before bed. | **Start with `$pedal`, then use `$pissed`.** The alert starts no work. Ask for a plan and decide whether to run it. A reset can arrive early, so put the most important tasks first. |

This repository’s download contains only `$pissed`. It works independently. The optional companion skill `$pedal` is installed separately.

## Quick start

1. [Download pissed.zip](https://github.com/RuochongZhu/pissed.skill/releases/latest/download/pissed.zip). Unzip it and place the `pissed/` folder in `~/.codex/skills/`. Check any existing version before replacing it.
2. Make sure Python 3.9 or later is available. The scripts use only the standard library.
3. Open a new Codex chat and paste this prompt.

```text
$pissed I'm stepping away. Ask me in one round about tasks, allowed inputs,
acceptance criteria, where to save results, deadline, quota reserve and
how many chats you may open. Wait for my confirmation before starting.
```

**Already have a plan?** Give it all in one message. Here’s a documentation review you can adapt to your own tasks and materials.

```text
$pissed Review the Markdown files in docs/ before the next scheduled refresh.
Reserve 10% of my quota. Use only this repository. Open two chats, up to six.
Check broken relative links first, then duplicate sections.
Save a separate report per file in review/. Leave the originals untouched.
For each issue include the file, line number, original text and a suggested fix.
If you can't read a file, note why and move on. Finish with an index of
verified issues, open questions and unfinished work.
```

## What you come back to

Suppose one file requires extra permission. Codex can finish reviewing the others and leave a handoff like this illustrative example.

| Status | Finding | Evidence or next step |
| --- | --- | --- |
| Verified | Broken link in the setup guide | `docs/setup.md:18` points to a missing `start.md`. Suggested fix in `review/setup.md`. |
| Needs a decision | Two pages repeat the same setup steps | Compare `docs/faq.md:42` and `docs/setup.md:6`. Should both pages keep the instructions? |
| Blocked | No access to the release guide | Resume with `docs/release.md` once you approve access. |

Each chat checks its own tools, permissions and inputs before starting. Tasks get unique IDs, and only one chat writes to a given file. If the outcome of an action is unclear, Codex checks for evidence before doing anything that might duplicate it.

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
- **A locked desktop can block clicks.** Local computation and authorized APIs may continue while your computer is awake. Sleep, lost connectivity or quitting Codex can interrupt supervision. The skill never unlocks your device, approves prompts or changes settings on its own.
- **You choose the inputs.** The skill ships without personal data or preset tasks. Other conversations are out of scope by default. Keep run records in your local workspace and leave private inputs, credentials and databases out of version control.
