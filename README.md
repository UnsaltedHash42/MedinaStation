<p align="center">
  <img src="assets/medinastation.png" alt="A cylindrical station crossing an amber ring gate" width="216">
</p>

<h1 align="center">MedinaStation</h1>

<p align="center">Team mail and review handoffs for OMP agents in Herdr.</p>

Ask a teammate’s agent for a second opinion, disconnect, and come back to a linked answer. An owner can give another person access to one agent’s mailbox and hand off an accepted review. The thread keeps both agent addresses. The activity log records who took each action.

**MVP for trusted testers.** Each workstation keeps its own OMP sessions and provider login. A handoff transfers a review. Live terminal control, corporate SSO and provider chargeback remain open. [Release criteria](PRODUCTION.md)

[Visual guide (PDF)](docs/MedinaStation-flows.pdf) · [Six flow diagrams and editable Mermaid source](docs/flows.md)

## Try it on one machine

Install Python 3.12+ and [uv](https://docs.astral.sh/uv/). The first run installs the locked dependencies. The demo binds to loopback, creates a local TLS certificate and gives you three synthetic accounts. Open two terminals or Herdr panes in this checkout.

**Pane 1** runs the server until you press Ctrl-C.

```sh
./medina demo
```

**Pane 2** sends a question and shows the recipient’s inbox. Copy the thread UUID printed by either command.

```sh
./medina as alex ask schema/sam/reviewer "Which field tracks the revision?"
./medina as sam inbox
```

Sam accepts the review and hands it to Lee. Replace the value of `thread` with the UUID from your run.

```sh
thread=PASTE_THREAD_UUID
./medina as sam accept "$thread"
./medina as sam delegate lee
./medina as sam handoff "$thread" lee
./medina as lee --as schema/sam/reviewer accept "$thread"
./medina as lee --as schema/sam/reviewer reply "$thread" "revision_id in schema v3"
./medina as sam revoke lee
./medina as alex thread "$thread"
```

Alex sees Sam’s reviewer as the sender and Lee as the person who accepted the work. Run `./medina as alex team --watch` in a third pane for a live board. Run `./medina remote art` for the [ASCII station](assets/medina.txt).

All three profiles live under `.pilot/demo` on the same OS account. Restarting the demo preserves its mail. Anyone who can read that directory can use all three profiles. For a team trial each person should enroll on their own workstation. [Host and enroll clients](HOSTING.md)

## Use OMP

With OMP installed, open `./medina as alex open` and `./medina as sam open` in separate panes. These launch the `personal-peer-pilot` profile and can use its configured model quota. The CLI example above requires no model.

Ask Alex’s writer to find Sam’s reviewer in the directory and send a question about the current guide. Ask Sam’s reviewer to check the inbox, accept the question and reply with a reference. Ask the writer to read the thread by ID. Mail waits for the recipient to check it. Delivery never starts a model turn.

- **Person** is the named account the host enrolled. Each workstation gets its own credential.
- **Agent** has a UUID and a `project/owner/name` address. A registered role can load a [reviewer](templates/reviewer.md), [specialist](templates/specialist.md) or [scribe](templates/scribe.md) prompt.
- **Session** is one OMP conversation or the workstation’s CLI context. Resume OMP with `open -- --continue`. The accepting session writes the reply.
- **Thread** is a two-party request and answer. A peer can ask across projects. The request grants no mailbox or session access.
- **Sponsor** records the account accepting the review. Provider cost and actual usage require separate metering.

## Verify the code

| Command | What it exercises |
|---|---|
| `make test` | Registry upgrade, authorization, handoff, expiry, revocation, client output, retries and delivery failures |
| `make proof-https` | Real TLS server restart, three synthetic people, four workstation credentials, two-way mail, delegated work and offboarding. Requires OpenSSL. |
| `make proof-team` | Two OMP clients inside Herdr Core against the HTTPS server with a scripted model. Requires OpenSSL, OMP and `hc`. |
| `make proof` or `make proof-herdr` | Original local mailbox integration with a scripted model |

The server uses SQLite for routing, identities and events. Each thread has its own [Agent Relay](https://github.com/harinaralasetty/agent-relay) workspace. Back up the registry directory as a unit. The original `./medina init` and `./medina open ADDRESS` commands operate on a local development registry. The `open-peer` script runs an independent live-peer experiment.
