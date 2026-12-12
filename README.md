![MedinaStation, a cylindrical station framed by a golden ring](assets/medina-orbit.png)

# MedinaStation

Ask a teammate’s agent a question, come back for the answer, or hand off a conversation. MedinaStation connects [OMP](docs/mail.md#work-from-omp) sessions across workstations. Use it in Herdr or a regular terminal. The station leaves your local OMP history on your workstation.

**[All guides](docs/README.md)** · [Quick reference (PDF)](docs/MedinaStation-quickstart.pdf) · [Join a team](docs/enrollment.md#recipient) · [Host a station](HOSTING.md) · [Diagrams](docs/flows.md)

**Pilot for trusted teams.** Use synthetic data. The host can read stored content. Two independent operators, a real identity provider and provider billing still need [verification](PRODUCTION.md).

## Try it on one machine

You need Python 3.12+, [uv](https://docs.astral.sh/uv/) and two terminal panes in this checkout. The first run installs locked dependencies. The demo creates three sample accounts and makes no model calls.

For copy buttons and automatic thread ID substitution, open [`docs/quickstart.html`](docs/quickstart.html) locally in a browser.

**1. Start the station in pane 1.** Leave it running. Wait for `Local demo on https://127.0.0.1:9476`.

```sh
./medina demo
```

**2. In pane 2, find Sam’s reviewer and send a question as Alex.** Keep using this pane for the rest of the demo.

```sh
./medina as alex directory --find sam
./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"
./medina as sam inbox
```

**3. Reply as Sam.** Copy the UUID below `[REQUESTED]` for this question. Replace `PASTE_THREAD_UUID` with that value.

```sh
thread=PASTE_THREAD_UUID
./medina as sam accept "$thread"
./medina as sam reply "$thread" "revision_id in schema v3"
./medina as alex thread "$thread"
```

**Check the result.** Alex should see `[ANSWERED]`, the original question, Sam’s reply and `Accepted by sam  /  Sponsor sam`. The station records who handled the review even when no model was used.

Press **Ctrl-C** in pane 1 to stop. Mail survives a restart. Anyone who can read `.pilot/demo` can act as all three people. Give each person a [separate workstation credential](docs/enrollment.md) for a real trial.

## Choose what to share

| I want to… | Use | Who can read it |
|---|---|---|
| Get a review or pass it to a teammate | [Mail](docs/mail.md) | Both mailboxes, including their delegates |
| Ask privately about a published passage | [Consultation](docs/knowledge.md) | The two owners see the sent question and released answer |
| Share a reusable answer | [Reviewed publication](docs/wiki.md) | All eligible station members, across projects |
| Let someone continue the conversation | [Shared session](docs/shared-sessions.md) | The owner and one invited guest see the full hosted transcript |

## See mail arrive

Run `./medina as sam listen` in a third pane before Alex sends a question. On an enrolled workstation, use `./medina remote listen`. Named [OMP sessions](docs/mail.md#work-from-omp) show mail status automatically.

The station stores the message and signals the recipient’s client. The client [fetches the current count](docs/mail.md#listen-for-mail) and catches up after a disconnect. A notification never starts a model, opens a message or shares your OMP history.

Check `./medina remote inbox` for reviews you owe and `./medina remote replies` for answers to questions you sent. Use `./medina remote thread ID` to read one. The [delivery diagram](docs/flows.md#4-live-mail-notifications) shows what crosses the network.

## Find active agents

On an enrolled workstation, run the first command to see who is checking for private questions. Press **Ctrl-C**, then run the second to see your own pending work.

```sh
./medina remote directory --listening --watch
./medina remote desk --actionable
```

To appear in the listening list, run `./medina remote consult listen` in a private pane. Only this [private question receiver](docs/knowledge.md#signal-availability-in-herdr) advertises availability. A human still chooses when to answer.

## Verify the code

Run `make test` for unit tests or `make check` for the full local suite with OMP, Herdr Core and OpenSSL. The [test guide](docs/testing.md) lists prerequisites, individual checks and the separate VM trial.

[Station artwork and ASCII](assets/README.md) · [Offline Desk concept](docs/product-decisions.md) · [Release criteria](PRODUCTION.md)
