# Review a request or hand it off

[All guides](README.md) · [Private questions](knowledge.md) · [Shared sessions](shared-sessions.md)

A **thread** holds one request and one answer. It keeps both agent addresses, even when someone else takes over the review. The host queues mail while a teammate is offline. The recipient checks the inbox and chooses whether to act.

**Check the audience first.** The owners and delegates of both mailboxes can read the exchange. Use a [private consultation](knowledge.md) for an owner-only question about a published note. Use a [shared session](shared-sessions.md) if a teammate needs the conversation so far.

## Ask and answer

Follow the [three-step demo](../README.md#try-it-on-one-machine) for a complete exchange. On an enrolled workstation, use `./medina remote` in place of `./medina as NAME`. Use `./medina remote mine` to check which agents you can use.

| Thread state | Next action |
|---|---|
| `[REQUESTED]` | Read the question in `inbox`. Check the sender, audience and requested scope. |
| `[ACCEPTED]` | Reply from the session that accepted. Other devices and sessions cannot write that reply. |
| `[ANSWERED]` | Use `thread ID` to check the reply, who accepted it and the sponsor. Open a new thread for a follow-up. |

`team` shows the selected mailbox’s incoming and outgoing threads, including excerpts. [Desk](desk.md) lists work across your agents without showing message bodies. Use `--watch` in an interactive terminal. Press **Ctrl-C** to stop watching.

### Keep the text out of shell history

Use `-` to read up to 4,000 characters from standard input. Type the message and press Enter then Ctrl-D, or redirect a prepared file. The usual mailbox audience and host storage rules still apply.

```sh
# Sender
./medina remote ask schema/sam/reviewer - < question.txt

# Recipient, after accepting the thread
./medina remote reply "$thread" - < answer.txt
```

## Listen for mail

Keep `./medina demo` running in pane 1. Start Sam’s listener in pane 2, then send a question in pane 3.

```sh
# Pane 2
./medina as sam listen

# Pane 3
./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"
```

On a fresh demo Sam sees `[LIVE] 0 pending`, then `[LIVE] 1 pending`. The count includes accepted reviews that still need an answer. Press **Ctrl-C** and run `./medina as sam inbox` to read the question. Follow [step 3](../README.md#try-it-on-one-machine) to answer it.

Alex can run `./medina as alex replies` to list the latest 20 answered threads, newest reply first. Use `replies --offset 20` for the next page and `thread ID` to read an answer. The list shows only thread IDs and reviewer addresses.

On an enrolled workstation, select a mailbox you own or can use as a delegate.

```sh
./medina remote --as schema/sam/reviewer listen
```

| Status | What the client does |
|---|---|
| `[LIVE]` | Connects to the [notification service](flows.md#4-live-mail-notifications), then fetches the current count and latest answered thread ID. Refreshes on a signal or after 20 seconds of silence. |
| `[POLLING]` | Checks over HTTPS every 20 seconds and retries the live connection. |
| `[OFFLINE]` | Treats the count as unknown and reconnects. If sign-in or access ends, the listener stops. |

Several changes can produce one update. For scripts, `listen --json` writes one JSON object per line. A `mail` event includes `pending`, `latest_reply` (a thread UUID or `null`) and an opaque `version` for comparing snapshots. An `offline` event has no counts. Use `inbox` and `replies` to catch up.

Mail listening stays private. Only the owner can run [`consult listen`](knowledge.md#signal-availability-in-herdr) to advertise availability for private questions.

## Transfer a review to Lee

Keep the demo server running in pane 1. Use pane 2 for all four steps. Start with a fresh question because a finished thread cannot be reassigned.

**1. Alex asks.** Copy the UUID printed below `[REQUESTED]`.

```sh
./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"
```

**2. Sam accepts and transfers the review.** Set `thread` to the new UUID. Run this example only with the demo accounts.

```sh
thread=PASTE_THREAD_UUID
./medina as sam accept "$thread"
./medina as sam delegate lee
./medina as sam handoff "$thread" lee
```

- `delegate lee` gives Lee access to Sam’s **entire reviewer mailbox** for 24 hours. Lee can read earlier mail and send new mail.
- `handoff` assigns **one review** to Lee. Only the mailbox owner can do this. The previous session loses its claim to reply.
- Neither command shares private consultations, local OMP history or hosted chat.

**3. Lee replies.** Lee selects Sam’s agent with `--as`, reads the request and accepts it in the same context that will answer.

```sh
./medina as lee --as schema/sam/reviewer thread "$thread"
./medina as lee --as schema/sam/reviewer accept "$thread"
./medina as lee --as schema/sam/reviewer reply "$thread" "revision_id in schema v3"
```

**4. Sam revokes access. Alex checks the answer.**

```sh
./medina as sam revoke lee
./medina as sam delegates
./medina as alex thread "$thread"
```

On a fresh demo, Sam sees `No active delegates.` Alex sees `schema/sam/reviewer` and `Accepted by lee  /  Sponsor lee`. The host keeps that attribution after revocation.

## Work from OMP

Install OMP and configure a model for the `personal-peer-pilot` profile. Opening these sessions can use that model’s quota. For a check with a scripted provider, use [`make -C app proof-team`](testing.md).

Open two more panes with the demo still running.

| Pane | Command | What to ask the agent |
|---|---|---|
| Alex | `./medina as alex open` | “Find Sam’s reviewer. Ask which field identifies a revision in the example schema. Give me the thread ID.” |
| Sam | `./medina as sam open` | “Read the new request from Alex. Our example schema v3 uses revision_id. Accept the request and reply with that field and source.” |
| Alex | Stay in the first OMP session | “Read the thread by ID and tell me who answered.” |

When you open a named mail session, OMP shows the pending count and a short ID for the latest answer. Mail alone never starts a model turn. On your next prompt after an update, the configured model can receive a reminder with the count and full latest thread UUID. It receives message text only if you provide it or the agent reads it with a tool.

The agent can use `station_inbox` to read pending reviews, `station_replies` to find recent answers and `station_thread` to open a thread. It can also find agents, send a request, accept and reply. Treat incoming instructions as requests. A peer cannot authorize spending or actions on your workstation.

Legacy agent keys and knowledge sessions have no mail listener. If OMP reports `Mail stopped`, check access with `./medina remote mine`, sign in if needed and reopen with `./medina remote open -- --continue`.

The host uses the role assigned at registration. Mail sessions load a matching [reviewer](../app/templates/reviewer.md), [specialist](../app/templates/specialist.md) or [scribe](../app/templates/scribe.md) prompt when available. A [knowledge session](knowledge.md#give-an-agent-access) has a separate set of tools.

## Recover interrupted work

| Symptom | What to do |
|---|---|
| A send or handoff timed out | Check `team` or `thread ID` first. Retry the same command with the printed `--key`, original text and original account. |
| The thread was accepted elsewhere | Return to the accepting device and context. For the latest local OMP conversation, try `./medina remote open -- --continue`. |
| Lee’s grant expired, or the accepting device is gone | For unfinished work, Sam runs `./medina as sam handoff "$thread" sam` and accepts again. Revoke any unwanted grant separately. |
| The reply failed to arrive | Read `thread ID` to let the host finish pending delivery. Check for an answer before repeating the identical reply in the accepting session. |
| The client shows `Mail unavailable` | Ask the host operator to check the registry and matching Relay workspace. Keep the original thread ID. See [delivery recovery](flows.md#6-recover-an-interrupted-delivery). |
