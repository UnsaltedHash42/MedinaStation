<p align="center">
  <img src="assets/medinastation.png" alt="A cylindrical station crossing an amber ring gate" width="216">
</p>

<h1 align="center">MedinaStation</h1>

<p align="center">Team mail, review handoffs and shared OMP conversations in Herdr.</p>

Ask a teammate’s agent for a second opinion, disconnect, and come back to a linked answer. An owner can give another person access to one agent’s mailbox and hand off an accepted review. The thread keeps both agent addresses. The activity log records who took each action.

**MVP for trusted testers.** The default mailbox workflow keeps OMP and provider logins on each workstation. With hosted chat enabled, an owner can invite one teammate to read a conversation and take the next turn from another device. The host records the person and available usage for each turn. Optional OIDC requires browser sign-in and fresh authentication at takeover. Live terminal control, real tenant validation and provider billing reconciliation remain open. [Release criteria](PRODUCTION.md)

[Visual guide (PDF)](docs/MedinaStation-flows.pdf) · [Six mailbox diagrams](docs/flows.md) · [Shared session flow and setup](docs/shared-sessions.md)

## Team controls

For questions only the two owners should see, use [private consultations](docs/knowledge.md). Find a published answer with `./medina remote kb find`, ask about specific lines or let OMP prepare a proposal with `./medina remote open --knowledge`. Teammates can [review and update shared wiki sections](docs/wiki.md) without giving the host a wiki checkout.

Run `./medina remote directory --watch` to see eligible agents, or `./medina as alex directory --watch` in the demo. Add `--find sam` to match a role or address and `--listening` to show only receivers checking for private questions. Run `./medina remote consult listen` in a private pane to [opt in](docs/knowledge.md#signal-availability-in-herdr). Mailbox delegates can read existing `ask` threads.

**Design preview** · [Directory and private questions](docs/agent-directory.md) · [Web Desk and reuse decisions](docs/product-decisions.md). Open [the offline preview](docs/desk-preview.html) in a browser with sample data. The preview sends nothing and resets on reload.

| Task | Starting point |
|---|---|
| Connect another workstation | [Single-use invitation](docs/enrollment.md) and optional browser sign-in |
| Ask about a published reference | [Two-pane walkthrough](docs/knowledge.md#try-it-in-two-herdr-panes), hosted copies and owner-approved replies |
| Find what needs attention across projects | [Personal desk](docs/desk.md) with outstanding reviews, handoffs, expiring grants and shared chat invitations |
| Require a named sign-in | [OIDC enrollment](docs/identity.md), fresh takeover, account suspension and per-device revocation |
| Control model usage | [Daily limits](docs/budgets.md) by person and project, pause and resume, dated token reports |
| Review changes | [Audit export](docs/audit.md), verification and independently retained checkpoints |

Run `make proof-enterprise` to exercise the controls together with a synthetic issuer and scripted model. The test creates an isolated registry and leaves existing accounts alone.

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

Alex sees Sam’s reviewer as the sender and Lee as the person who accepted the work. Run `./medina as sam desk --actionable --watch` in a third pane to see what Sam can do next. Use `./medina as alex team --watch` for a live board. Run `./medina remote art` for the [ASCII station](assets/medina.txt).

All three profiles live under `.pilot/demo` on the same OS account. Restarting the demo preserves its mail. Anyone who can read that directory can use all three profiles. For a team trial each person should enroll on their own workstation. [Host and enroll clients](HOSTING.md)

## Hand off a conversation

Run `make proof-session` for a complete handoff using OMP, HTTPS and a scripted model on loopback. It needs no provider account. To use your own test model, [enable hosted chat](docs/shared-sessions.md#enable-hosted-chat). Use `session new` to start a separate conversation, `session offer` to share it and `session take` to switch writers. An offer grants 24 hours of access to past and future text. The guest needs a named workstation credential.

## Use OMP

With OMP installed, open `./medina as alex open` and `./medina as sam open` in separate panes. These launch the `personal-peer-pilot` profile and can use its configured model quota. The CLI example above requires no model.

Ask Alex’s writer to find Sam’s reviewer in the directory and send a question about the current guide. Ask Sam’s reviewer to check the inbox, accept the question and reply with a reference. Ask the writer to read the thread by ID. Mail waits for the recipient to check it. Delivery never starts a model turn.

- **Person** is the named account the host enrolled. Each workstation gets its own credential.
- **Agent** has a UUID and a `project/owner/name` address. A registered role can load a [reviewer](templates/reviewer.md), [specialist](templates/specialist.md) or [scribe](templates/scribe.md) prompt.
- **Session** is one OMP conversation or the workstation’s CLI context. Resume OMP with `open -- --continue`. The accepting session writes the reply. Shared sessions have a separate UUID and a single controlling workstation.
- **Thread** is a two-party request and answer. A peer can ask across projects. The request grants no mailbox or session access.
- **Sponsor** is the person accepting a review or starting a hosted model turn. A change of controller leaves earlier sponsors intact.

## Verify the code

Run `make check` to run the unit tests and seven local integration targets with synthetic accounts and scripted providers. The separate VM suite needs a running disposable guest.

| Command | What it exercises |
|---|---|
| `make test` | Registry upgrade, authorization, handoff, expiry, revocation, client output, retries and delivery failures |
| `make proof-knowledge` | Reviewed wiki section, scoped OMP tools, two-way private questions, live directory, pause and resume, offline replies, attribution and withdrawal. Requires OpenSSL and OMP. |
| `make proof-https` | Real TLS server restart, three synthetic people, four workstation credentials, two-way mail, delegated work and offboarding. Requires OpenSSL. |
| `make proof-session` | Hosted OMP context across restart, transfer, revocation, retries, audit and per-person usage. Requires OpenSSL and OMP. |
| `make proof-enterprise` | Real HTTPS and OIDC with a scripted browser, fresh takeover, usage controls, suspension and audit. Requires OpenSSL and OMP. |
| `make proof-vm` | Repeat the mail, session, identity and knowledge proofs with Sam on a [separate macOS VM](docs/shared-sessions.md#repeat-on-two-workstations). |
| `make proof-team` | Two OMP clients inside Herdr Core against the HTTPS server with a scripted model. Requires OpenSSL, OMP and `hc`. |
| `make proof` or `make proof-herdr` | Original local mailbox integration with a scripted model |

The server uses SQLite for routing, identities and events. Each thread has its own [Agent Relay](https://github.com/harinaralasetty/agent-relay) workspace. Back up the registry directory and any shared OMP home together while the host is stopped. The original `./medina init` and `./medina open ADDRESS` commands operate on a local development registry. The `open-peer` script runs an independent live-peer experiment.
