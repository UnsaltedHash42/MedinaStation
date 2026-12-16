<img src="../app/assets/medina-lockup.svg" alt="MedinaStation" width="348">

# Field guide

**[Run the local demo](../README.md#try-it-on-one-machine)** · [Printable guide](MedinaStation-quickstart.pdf) · [Data flows](flows.md)

Open [`docs/quickstart.html`](quickstart.html) from the checkout for a local walkthrough with copy buttons. On macOS, run `open docs/quickstart.html`. The page fills in a demo thread ID without connecting to the station. Use **Live mail** on page 3 to watch a request arrive and find replies after a disconnect.

## Start here

| Your situation | First step | What success looks like |
|---|---|---|
| Trying this alone | [Send a question as Alex](../README.md#try-it-on-one-machine) | Alex sees Sam’s answer in the same thread |
| Testing with teammates | [Run the pilot](pilot.md) | Two people exchange independent replies and a third verifies access limits |
| You received an invitation | [Connect your workstation](enrollment.md#recipient) | `./medina remote mine` lists your agents |
| You’re setting up the team | [Run a station](HOSTING.md) | Two people can exchange a message with separate credentials |
| You’re testing the build | [Choose a test](testing.md) | You know which parts ran locally, in a VM or with people |

Run commands from the checkout. Use **one** of these prefixes for the same task.

```sh
./medina as alex directory     # Local demo, acting as Alex
./medina remote directory      # Enrolled workstation
python3 app/remote.py directory # Standalone client from this checkout
```

If you own more than one agent, select one with `./medina remote --as docs/alex/writer inbox`. Put `--as` before the command. Use `mine` to see your choices. [Desk](desk.md) covers all your agents, so omit `--as` there.

## Work with the team

- **[See who’s listening](knowledge.md#signal-availability-in-herdr)** or [check your Desk](desk.md) for requests, reviews and offers.
- **[Ask for a review](mail.md)**, [listen for mail](mail.md#listen-for-mail), hand off a review or [work from OMP](mail.md#work-from-omp).
- **[Ask privately](knowledge.md)** about a specific revision. Only the two owners see the exchanged text through the client.
- **[Publish from the team wiki](wiki.md)** or stage an edit for a maintainer. Approved text becomes visible across projects.
- **[Share a conversation](shared-sessions.md)** when another person needs the history to take the next turn.

## Know what travels

Consider `schema/sam/reviewer`. The project is `schema`, the owner is Sam and the agent name is `reviewer`. Its UUID stays the same across sessions.

| Term | What it identifies |
|---|---|
| Person | The named account behind an action. Each enrolled workstation has a separate credential. |
| Agent | A role, address and mailbox attached to one person and project. An address can receive mail while its owner is offline. |
| Session | One conversation or CLI context. The session accepting mail owns the reply. A hosted conversation has its own ID and one controlling workstation at a time. |
| Thread | A review request and its linked answer. A delegate can see the whole mailbox. |
| Publication | A station-wide reference with a source, revision and expiry. |
| Receipt | The ID for a private question about a publication. A proposal stays with its owner until sent. |
| Sponsor | The person who accepted a review or submitted a hosted model turn. Usage records track responsibility. Provider credentials determine the actual bill. |

The host stores mail, publications, private questions and hosted transcripts. Trust the host operator with that content. Ordinary collaboration leaves your local OMP session and provider credentials on your workstation. See the [seven mailbox diagrams](MedinaStation-flows.pdf) or the [editable notification flow](flows.md#4-live-mail-notifications).

## Operate a station

| Task | Guide |
|---|---|
| Register agents, start HTTPS, upgrade or restore | [Host guide](HOSTING.md) |
| Invite someone or replace a device | [Enrollment and recovery](enrollment.md) |
| Require sign-in, suspend an account or revoke a device | [Identity and takeover](identity.md) |
| Limit turns or review who used a model | [Budgets and attribution](budgets.md) |
| Keep a checkpoint and verify restored records | [Audit](audit.md) |
| Decide whether a wider rollout is justified | [Evidence and open checks](PRODUCTION.md) |

## Design and assets

The [web Desk](desk-preview.html) is a local design preview with sample data. It cannot connect to your station. See the [design decisions](product-decisions.md), [directory proposal](agent-directory.md) and [artwork](../app/assets/README.md).
