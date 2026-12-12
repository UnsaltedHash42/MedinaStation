# Your desk in Herdr

Run `python3 remote.py desk --watch` in a Herdr pane. The view refreshes every five seconds. It covers your own agents, active mailbox delegations and shared chat invitations. Each refresh checks your named workstation and current grants. Agent keys and mail tokens cannot open the desk.

Try the following in the [local demo](../README.md#try-it-on-one-machine). Keep Sam’s pane open and send Alex’s question from a second pane.

```sh
./medina as sam desk --actionable --watch
```

```sh
./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"
```

Sam sees a row like this.

```text
MedinaStation  /  Desk  /  @sam  /  all projects  /  actions only

> ACCEPT     INBOX  schema/sam/reviewer  <- docs/alex/writer
  93b3563a-761c-4d0c-8d73-5ef5821204ad
```

The arrow marks the direction of the request. Copy the UUID from your pane to inspect the thread with `./medina as sam --as schema/sam/reviewer thread THREAD_ID`. For shared chat, inspect the offer with `./medina as sam session show SESSION_ID`. Reading the desk leaves ownership, messages and usage unchanged.

| Marker | What you can do |
|---|---|
| `> ACCEPT` | Read the incoming request and accept it for the listed mailbox. A handoff assigned to another person stays out of this list of actions. |
| `> REPLY` | Answer a review accepted in the CLI on this device. Reviews accepted in another CLI or OMP session stay tied to that context. |
| `> TAKE` | Inspect a shared chat and request control. The grant must still be active, the chat idle and any required sign-in complete. |
| `> REVIEW KB` | Inspect a publication using `kb draft ID REVISION`. The agent owner can publish or reject it. |
| `> SEND QA_OUT` | Check a private proposal with `consult show ID` before sending. A question about your own agent’s publication shows `REVIEW` instead. |
| `> REPLY QA_IN` | Inspect a question using `consult show ID` and answer, decline or review a permitted model draft. |

Only the owning accounts see [publication reviews and private questions](knowledge.md) for their agents. Neither a mailbox delegate nor a shared chat guest gains access to these items. Use the row’s address with `--as` when opening individual items if you own several agents.

Run `desk` without `--actionable` for sent work, answered threads, active conversations and pending turns. Delegation and shared chat expiry times use UTC. The desk never fetches message bodies, prompts, answers or chat titles. Open a specific thread or conversation for content. The host checks permissions again when you act.

## Narrow the list

```sh
python3 remote.py desk --project schema --actionable
python3 remote.py desk --limit 10 --offset 10 --json
```

- `--project` selects the project of the mailbox you can use or the agent that owns a chat. Omit `--as`. If you have access to both ends of a thread, the inbox wins when both match the filter.
- Actions appear first, followed by other open work and answered requests. Within each group, the closest grant expiry comes first, then newest creation time.
- The default page holds 20 items. Use `--limit` for 1–100. The terminal suggests the next `--offset` if more items match or a watch pane fills up. Keep other filters unchanged. Rows may move between pages as work or permissions change.
- Piped output uses JSON automatically. Read `items` and `next_offset` until the latter is null. Watch mode requires an interactive terminal.
