# Your desk in Herdr

[All guides](README.md) · [Mail and delegation](mail.md) · [Private questions](knowledge.md) · [Shared sessions](shared-sessions.md)

Use **Desk** to see what needs your attention across projects. On an [enrolled workstation](enrollment.md), run this in a private terminal or Herdr pane.

```sh
./medina remote desk --actionable --watch
```

The view refreshes every five seconds. Press **Ctrl-C** to stop. Drop `--actionable` to include sent requests, answers, running turns and active conversations.

Desk shows IDs, people and deadlines. Open an item to read its content. Checking Desk never accepts a review, starts a model turn or [signals availability](knowledge.md#signal-availability-in-herdr).

## Read your first row

Keep the [demo server](../README.md#try-it-on-one-machine) running. In a second pane, watch Sam’s Desk.

```sh
./medina as sam desk --actionable --watch
```

In a third pane, send a review request from Alex.

```sh
./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"
```

Sam should see a new row on the next refresh. Your ID will differ.

```text
MedinaStation  /  Desk  /  @sam  /  all projects  /  actions only

> ACCEPT     INBOX  schema/sam/reviewer  <- docs/alex/writer
  93b3563a-761c-4d0c-8d73-5ef5821204ad
```

Sam **can accept** an incoming review for `schema/sam/reviewer`. The arrow points from Alex’s writer to Sam’s reviewer. The second line holds the thread ID.

Stop the watch with **Ctrl-C** or use the third pane. Replace `THREAD_ID` with the ID from Sam’s row.

```sh
./medina as sam --as schema/sam/reviewer thread THREAD_ID
```

Check the question, then [accept and reply](mail.md). If Sam accepts from this workstation’s CLI, the action changes to `> REPLY`.

## Choose the next action

Use the **kind** to tell a mailbox thread from a private question. Both can say `REPLY`.

| Kind | Action | Next step |
|---|---|---|
| `INBOX` | `ACCEPT` | Read the thread. After a handoff, only the assigned person can accept it. |
| `INBOX` | `REPLY` | Reply from the CLI on the device that accepted the review. For a review accepted in OMP, return to that session. |
| `KB` | `REVIEW` | Read `kb draft ID REVISION` before publishing or rejecting the draft. |
| `QA_OUT` | `SEND` | Check `consult show ID` before sending. A proposal about your own publication shows `REVIEW` and cannot be sent to yourself. |
| `QA_IN` | `REPLY` | Read `consult show ID` to answer, decline or inspect an approved model’s draft. |
| `CHAT` | `TAKE` | Read `session show ID`. Taking control requires a current offer, an idle chat and any required sign-in. |

Each refresh checks your named workstation and current permissions. A delegate can see the granted mailbox. Only owners see their agents’ publication reviews and private questions. Shared chat access covers that conversation alone. Agent keys and OMP tokens cannot open Desk.

## Narrow the list

Run `desk` without `--as`. To open a specific mailbox, publication or question, add `--as project/owner/name` **before** the item command if you own several agents or use a delegated mailbox.

```sh
./medina remote desk --project schema --actionable
./medina remote desk --limit 10 --offset 10 --json
```

- **Project.** The filter uses your side of a thread or the agent that owns a chat. If both ends match, Desk shows the inbox row once.
- **Order.** Actions come first, then other open work, then answered items. Within a group, Desk sorts by earliest expiry in UTC, then by newest creation time. Items without deadlines come last.
- **Pages.** The default is 20 items. Choose 1–100 with `--limit`. Follow the suggested `--offset` with the same filters if the pane or page fills up. Rows may move as work changes.
- **Scripts.** Piping selects JSON automatically. Read `items` and follow `next_offset` until it is `null`. Use `--watch` only in an interactive terminal.
