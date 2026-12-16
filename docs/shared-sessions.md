# Hand an OMP conversation to another person

[All guides](README.md) · [Enable chat](#enable-hosted-chat) · [Take turns](#work-from-herdr-panes) · [Recover a failed turn](#what-happens-if-a-turn-fails)

Use a shared session when the next person needs the conversation so far. Use a [review handoff](HOSTING.md#4-exchange-work-and-transfer-a-review) when they only need to finish a request. A shared session starts fresh on the host. The selected agent supplies its owner and project. Its local OMP history, specialist prompt, shell, working tree and personal provider login stay on the workstation.

## What crosses the network

```mermaid
sequenceDiagram
    participant A as Alex · owner
    participant H as MedinaStation
    participant D as SQLite
    participant O as Hosted OMP
    participant S as Sam · guest
    A->>H: Create a session and send a prompt
    H->>D: Reserve turn 1 for Alex and store retry key
    H->>O: Start a text conversation
    O-->>H: Answer, OMP ID and available usage
    H->>D: Save receipt and history checksum
    A->>H: Offer this session to Sam
    S->>H: Read transcript with Sam's workstation key
    S->>H: Take control at current revision
    H->>D: Check offer and idle state, replace writer
    A->>H: Send from previous device
    H-->>A: Denied
    S->>H: Send a follow-up
    H->>D: Reserve turn 2 for Sam
    H->>O: Resume the same checked history
    O-->>H: Answer and available usage
    H->>D: Complete Sam's receipt
    A->>H: Revoke Sam and reclaim control
    S->>H: Read transcript
    H-->>S: Denied
```

The host authenticates each API call with an enrolled workstation credential. It never asks Sam for Alex’s key. Taking control requires an explicit command. When the host requires [browser sign-in](identity.md), each takeover also needs a fresh check for the exact conversation and revision.

## Try the handoff without a provider account

Run `make -C app proof-session` from the checkout with uv, OpenSSL and OMP on the host. It creates a temporary registry, uses real HTTPS and OMP, and serves scripted model replies on loopback. It checks the full sequence of user and assistant messages sent to the model after restart, compares the audit trail and verifies both sponsors’ usage. The example model reports 35 input and 3 output tokens per turn. Alex has two turns and Sam has one.

## Enable hosted chat

The default host keeps model calls off. Use a trusted Unix host with a dedicated service user. The integration has been exercised with OMP 18.3.3. Create a private service directory outside the checkout. Give it its own `models.yml` for a single trusted provider. Use a local model endpoint or a test service account with a spending limit. Every enrolled owner can start conversations using that account. The host allows two active turns across the registry. Operators can configure [daily turn caps and token thresholds](budgets.md) for each person and project. There is no dollar cap.

```sh
umask 077
chat="$HOME/.medina-host/shared-omp"
mkdir -p "$chat"
chmod 700 "$chat"
```

The following example assumes a running OpenAI-compatible server on the host. Replace `example-model` with the exact ID it serves. Save the example as `$chat/models.yml`. Use a dedicated file and keep credentials out of the repository.

```yaml
providers:
  local:
    api: openai-completions
    apiKey: local-only
    baseUrl: http://127.0.0.1:8080/v1
    models:
      - id: example-model
        name: Local test
        contextWindow: 8192
        maxTokens: 1024
```

```sh
chmod 600 "$chat/models.yml"
./medina demo --omp-home "$chat" --omp-model local/example-model
```

For separate workstations, follow [host setup](HOSTING.md) and append the same two flags to the `serve` command. On each workstation replace `./medina as NAME` with `./medina remote` or use `python3 remote.py` with the [standalone client](enrollment.md#standalone-client). Each user keeps their own credential. The demo profiles share one OS account.

## Work from Herdr panes

In Alex’s pane, run the first command and copy its session UUID into `sid`. If Alex owns several agents, select one with `--as docs/alex/writer` before `session new`.

```sh
./medina as alex session new "Release notes"
sid=PASTE_SESSION_UUID
./medina as alex session send "$sid" "The release name is Tycho. Draft a heading."
./medina as alex session offer "$sid" sam
./medina as alex session show "$sid" --watch
```

**An offer immediately shares the entire transcript**, including future turns, for 24 hours. One guest can have access at a time. Revoke the first guest before inviting another. Mailbox grants, agent keys and OMP mail tokens give no access to shared chat.

On an OIDC host, the guest must have an active identity link for a new or renewed offer. The owner can still revoke an existing grant after the guest is suspended. If the previous grant expires before renewal, the guest must take control again.

In Sam’s pane, find the ID in the list and take the next turn.

```sh
./medina as sam session list
sid=PASTE_SESSION_UUID
./medina as sam session take "$sid"
./medina as sam session send "$sid" "What release name did Alex choose?"
./medina as sam session detach "$sid"
```

The owner can always reclaim an idle session. A guest who detaches may take it again while their offer remains valid. Taking control cancels a pending offer and keeps the guest’s read access until expiry or revocation. Closing a pane ends the local client. It leaves the server-side turn and writer claim intact. In Alex’s pane press Ctrl-C to end the watch, then run the following.

```sh
./medina as alex session revoke "$sid" sam
./medina as alex session take "$sid"
./medina host --state .pilot/demo/registry usage
```

Use `session send "$sid" -` to read up to 4,000 characters from stdin and keep the prompt out of the process arguments and shell history. A session uses a generic text assistant. OMP runs in a temporary working directory with tools and extensions disabled. This is process configuration, with no OS sandbox. The configured model sees the conversation, and the host operator can read the stored transcript.

## What happens if a turn fails

- Every control change and new turn checks a revision. Exactly one enrolled device can submit a new turn. A second device for the same person needs its own takeover.
- An accepted prompt pins the sponsor, model and retry key before the host calls OMP. Revoking a guest stops subsequent access immediately. It cannot recall a prompt already submitted. A running turn keeps its original sponsor and blocks takeover until it ends.
- After a timeout, inspect `session show`. If you retry, use the identical prompt and the original `--key`. The server returns an existing receipt for the same sponsor and prompt. A new key requests a new turn.
- An interrupted or unverifiable turn becomes **uncertain**. The host leaves the conversation readable, blocks further model calls and never resends that turn. Check the provider record before starting a new conversation.
- The host pins the model and the exact bytes of `models.yml` to the conversation. A key rotation or even a whitespace edit changes that fingerprint. Restart after a configuration change and start a new conversation. Existing history stays readable.

## Usage and recovery

`./medina host --state "$state" usage` emits one JSON line per person and model. The counts combine hosted chat and [knowledge turns](budgets.md#review-attribution). Each line includes complete, running and uncertain turns. For completed turns, `usage` gives available token subtotals and `reported` counts how many turns supplied each field. A null subtotal means no measurement. `missing_usage` counts completed turns missing any field. OMP can synthesize all-zero counts when a provider omits usage, so the adapter treats an all-zero report as unknown. Provider invoices, subscription seats and personal-key costs require separate reconciliation.

Stop the single host before backing up the registry, Relay workspaces and private OMP directory together. The registry stores visible text, sponsorship and checksums. The OMP directory contains provider configuration and full session files, which can contain additional model metadata. Protect both copies. The host compares the file with both stored checksums before resuming. Checksums detect inconsistent backups but cannot detect a rollback of every store together. Reconcile revoked credentials before bringing a restored host online.

## Repeat on two workstations

Use a disposable macOS Tart guest with the guest agent and Python 3.9+ installed. Start it with `--net-host`. Set `MEDINA_TEST_VM` to the running guest name and `MEDINA_TEST_HOST` to the Mac’s IPv4 address on that private bridge. From the checkout run `make -C app proof-vm`. The test binds the HTTPS services to that address on ephemeral ports. It copies the client, scripted browser helper, public certificates and endpoint into a new temporary guest directory. The guest creates Sam’s key and returns its digest. The test removes the guest files on exit.

This runs the two-way mailbox exchange, [live mail notifications](mail.md#listen-for-mail), hosted conversation handoff, [OIDC and usage trial](identity.md) and three [knowledge checks](knowledge.md). The synthetic browser receives a loopback callback on each workstation. Sam's client and a temporary Markdown page live in the guest. The notification test copies the locked Python WebSocket client into a temporary ZIP there. The guest needs no package install. Alex's OMP client, the host and the scripted providers stay on the Mac.

The trials cover restart, stale writers, revocation, attribution, private answers in both directions, listening and disconnect, paused delivery and withdrawal. One operator controls both profiles. A trial with two independent people remains a [release gate](PRODUCTION.md).
