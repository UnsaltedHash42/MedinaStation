![MedinaStation, a cylindrical station framed by a golden ring](app/assets/medina-orbit.png)

# MedinaStation

Find a teammate’s agent, ask for a review and pick up the answer when you reconnect. A shared HTTPS station routes requests across workstations. Each person chooses what to send. Your local conversation history stays on your machine.

Use a regular terminal for mail, or connect [OMP sessions](docs/mail.md#work-from-omp) in Herdr. For a handoff that needs more context, invite someone to a separate hosted conversation.

**[All guides](docs/README.md)** · [Quick reference (PDF)](docs/MedinaStation-quickstart.pdf) · [Join a team](docs/enrollment.md#recipient) · [Host a station](docs/HOSTING.md) · [Diagrams](docs/flows.md)

**1.0.0rc1 · Release candidate for trusted teams.** Use synthetic data and keep the host on a private network. Its operator can read stored content. Start a [team trial](docs/pilot.md) or review [what still needs verification](docs/PRODUCTION.md).

## Check your install

Use macOS or Linux with Git, Python 3.12+ and [uv](https://docs.astral.sh/uv/). The first run downloads the locked dependencies, including [Agent Relay](https://github.com/harinaralasetty/agent-relay/tree/3f5c591f6727c45666aa20abfbe519edea27325e). No account, provider key, OMP or Herdr installation is needed for the local check or demo.

```bash
git clone https://github.com/UnsaltedHash42/MedinaStation.git
cd MedinaStation
./medina doctor
```

Look for `[PASS] Local check complete.` The check starts a temporary station on your machine, sends a request, checks a third person is denied access and verifies the answer and sponsor. It removes its test accounts and mail on exit. `[OPTIONAL]` lines show which extra tools are installed.

## Try it on one machine

Open two terminal panes in the checkout. The demo creates three sample accounts and makes no model calls.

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

Run `make -C app check-core` with OpenSSL, or `make -C app check` for the full local suite with OMP and Herdr Core. The [test guide](docs/testing.md) lists prerequisites, individual checks and the separate VM trial.

For a reproducible bug, include `./medina --version`, your OS, the synthetic steps and what you expected. Review `./medina doctor --json` before sharing its summary. Keep sensitive reports and logs out of public issues. See [security and reporting](docs/SECURITY.md).

[Changes](docs/CHANGELOG.md) · [MIT license](docs/LICENSE) · [Station artwork and ASCII](app/assets/README.md) · [Offline Desk concept](docs/product-decisions.md) · [Release criteria](docs/PRODUCTION.md)
