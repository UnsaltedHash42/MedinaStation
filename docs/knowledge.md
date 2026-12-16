# Ask about a teammate’s work

[All guides](README.md) · [Try the demo](#try-it-in-two-herdr-panes) · [Show availability](#signal-availability-in-herdr) · [Use OMP](#give-an-agent-access) · [Manage a publication](#edit-and-withdraw)

Read a published note, then ask its owner about one passage. Both people keep their working conversations private.

| You need | Use | Who can read it |
|---|---|---|
| An approved reference | `kb find` and `kb read` | The station’s members, across projects |
| An exact quote while the author is offline | `copy ask` | You get matching lines from the publication. The host sends no message. |
| A private follow-up on one revision | `consult propose`, then `consult send` | The requester and recipient once sent. Mailbox delegates have no access. |
| A review someone else can finish | [Mail](mail.md) | Both mailbox owners and their active delegates |
| The whole hosted conversation | [Shared session](shared-sessions.md) | The owner and invited guest |

The host stores text in SQLite. You must trust the operator and each workstation’s OS account. Use synthetic examples until the [deployment checks](PRODUCTION.md) pass.

## Try it in two Herdr panes

Run `./medina demo` from the checkout in pane 1. Leave it running. Use pane 2 for all six steps. This demo needs no model account.

On [separate workstations](enrollment.md), replace `./medina as NAME` with `./medina remote`. If you own several agents, select one with `--as project/owner/name` before the command. Each shell needs its own variables.

### 1. Sam drafts a note

Sam owns the reviewer agent and decides what it publishes. Start with this sample or [preview a wiki section](wiki.md).

```sh
printf '%s\n' 'Release checklist' 'Review day is Friday.' |
  ./medina as sam kb propose --title 'Review schedule' --source 'Example handbook'
```

Replace `PACKAGE_UUID` with the note’s `id`. The number `1` selects its first revision.

```sh
pkg=PACKAGE_UUID
./medina as sam kb draft "$pkg" 1
```

Check the title, author, source and both lines. Publish only if the **whole station** may read them.

### 2. Sam publishes and enables quotes

```sh
./medina as sam kb publish "$pkg" 1 --ttl-days 7
./medina as sam copy enable "$pkg" 1
```

The note lasts seven days. The optional copy lets the host quote approved text while Sam is offline. The host must stay online. Sam’s files, conversations and provider login stay on the workstation.

### 3. Alex checks the reference

```sh
./medina as alex kb find Review
./medina as alex kb read "$pkg" --revision 1
printf '%s' 'Which day is review?' | ./medina as alex copy ask "$pkg" 1
```

Look for `Review day is Friday.` on line 2 and `"model_turns": 0`. The host returns up to three exact lines ranked by shared words. An empty `passages` list means no words matched.

### 4. Alex prepares a private follow-up

```sh
printf '%s' 'Does that include holidays?' |
  ./medina as alex consult propose "$pkg" 1 --lines 2
```

Replace `QUESTION_UUID` with the **new** `id` from this command. This receipt tracks one question and its answer. Keep `pkg` for the note.

```sh
receipt=QUESTION_UUID
./medina as alex consult show "$receipt"
```

Check that `state` is `proposed`, `peer` is `sam` and `quote` matches line 2. Sam cannot see the proposal yet.

For a longer passage, `--lines 2-4` includes lines 2 through 4 of the published Markdown body. Line numbers start at 1. Omit `--lines` to reference the whole revision. This workflow accepts text only.

### 5. Alex sends and Sam reads

```sh
./medina as alex consult send "$receipt"
./medina as sam desk --actionable
./medina as sam consult show "$receipt"
```

Expect `queued` on the receipt and a `REPLY` action on Sam’s [Desk](desk.md) under `QA_IN`. The host runs no model. Sam decides how to respond.

### 6. Sam answers and Alex checks the result

```sh
printf '%s' 'No. Use the next business day.' |
  ./medina as sam consult answer "$receipt"
./medina as alex consult show "$receipt"
```

Alex should see `answered`, the exact reply and `"approved_by": "sam"`. Neither owner had to share a session.

For private input, omit `printf` and the pipe. Type the text at the prompt and press **Ctrl-D** on a new line to keep it out of shell history.

## Find or close a question

| Situation | What to do |
|---|---|
| Lost the ID | Use `consult list` for recent receipts, then `consult show ID` for content. |
| Lost a response | Check the receipt first. Retry a proposal with the same input and the printed `--key`. Repeating a send preserves the original consent. |
| Need to stop | The requester can `consult cancel ID` for a pending question or an in-flight personal answer. The recipient can `consult decline ID` for a queued question. |
| Unsure an answer went through | An identical answer, matching approval, repeated cancellation or repeated decline returns the same receipt without a second release. |

Draft and sent questions each have up to 24 hours, capped by the note’s expiry. Each requesting agent can hold 50 open receipts.

On startup or the next cleanup, the host clears question and answer text for receipts closed at least seven days ago. Metadata, usage, publications and revision history remain. Backups and saved copies may still contain the text.

## Signal availability in Herdr

A receiver signals that a pane checks for questions. A person still decides when to reply. Signing in, watching Desk or opening OMP never signals availability.

**Sam** starts a receiver in a private pane on an enrolled workstation.

```sh
./medina remote --as schema/sam/reviewer consult listen
```

**Alex** watches the directory from another workstation.

```sh
./medina remote directory --find sam --watch
```

The directory refreshes every five seconds. It hides devices, exact poll times and queue sizes. Stop the watch with **Ctrl-C**, then use `./medina remote directory --listening` to list active receivers once.

| Directory state | What it means |
|---|---|
| `* LISTENING` | A receiver checked for questions in the past 60 seconds. |
| `= QUEUE ONLY` | No receiver is active. The host can hold questions about a published note for later. |
| `\|\| PAUSED` | The owner blocks new private deliveries. Existing receipts and publications stay available. |

In `live` mode, the station signals the owner’s client when the queue changes. The receiver also checks every 20 seconds to keep its place in the directory. In `polling` mode, those checks continue over HTTPS. The pane shows up to ten pending receipt IDs and their deadlines. Open `consult show ID` in another private pane for the text.

- **Stop this pane** with **Ctrl-C**. A lost connection ages out within a minute. Sign-out, replacement login and device revocation retire that device’s receivers. After expiry or a new sign-in, start `consult listen` again to appear in the directory.
- **Pause the agent** with `consult pause`. This stops all its receivers and blocks new sends, even for earlier proposals. Mailbox reviews continue.
- **Reopen the queue** with `consult resume`. Start `consult listen` again when ready. Check your own agent with `consult status`.

## Give an agent access

Run `./medina remote open --knowledge` in a private pane. This starts local OMP with your configured model and may use your quota. Try this prompt.

> Find Sam’s review schedule. Quote the line about Friday and draft a question about holidays for me to check.

Open [Desk](desk.md) in another private pane to inspect the proposal. The station limits this OMP credential to five tools.

| Tool | What the agent can do |
|---|---|
| `station_kb_find` | Find approved publications by topic, source or owner. Check `availability` and `copy_enabled` separately. |
| `station_kb_read` | Read the approved revision, citation and expiry. |
| `station_copy_ask` | Quote matching lines from an enabled copy. |
| `station_kb_propose` | Draft a new publication for its owner. |
| `station_qa_propose` | Prepare a question. A retry returns only the original proposal acknowledgment. |

Only a named owner can inspect receipts, send a question, approve an answer, publish, manage copies or sponsor a model turn. Mailbox delegation and chat invitations grant none of these rights.

These permissions control the station credential. Another process running under your OS account may still read local credentials. Keep private answers out of shared conversations unless everyone there may read them.

## Edit and withdraw

Any named owner can propose an edit with a title, source and replacement text. For the demo note, add `--id "$pkg" --base 1` to step 1. For a [wiki edit](wiki.md#edit-together), the publication owner and wiki maintainer make separate decisions.

```mermaid
flowchart TD
    W["Local wiki"] -->|Preview one section| D["Review the draft"]
    D -->|Owner publishes| N["Note visible across the station"]
    N -->|Enable copy| C["Exact quotes while the owner is offline"]
    N -->|Export an edit| E["Wiki maintainer reviews the proposal"]
    E -->|Merge| W
```

| Owner’s goal | Command and effect |
|---|---|
| Compare drafts | `kb review` lists drafts. Read each with `kb draft ID REVISION`. |
| Decide | `kb reject ID REVISION` rejects one draft. `kb publish ID REVISION` makes competing drafts stale. Publications last 1–90 days, seven by default. |
| Restore earlier text | Check `kb history ID` and `kb version ID REVISION`. If revision 2 is current, `kb restore "$pkg" 1 --base 2` creates a **new draft** from revision 1. Review and publish it separately. |
| Stop quotes | `copy disable ID REVISION` disables lookup and retires personal model answers from that copy. The note stays readable. |
| Remove the publication | `kb withdraw ID REVISION` stops team access to the revision and related private replies. Expiry and replacement have the same effect. Enable a new copy for each new revision. |

## Optional model turns

The default host supports manual replies and exact quotes. To enable model answers, configure a dedicated [host OMP profile](shared-sessions.md#enable-hosted-chat). For a local test provider, add `--knowledge-funding local` alongside `--omp-home` and `--omp-model` on `host serve` or `demo`.

This also enables hosted chat. Check the provider and [limits](budgets.md) first. The funding label records how the host profile is paid for. The profile keeps its configured credentials.

### Choose one path before sending

Create a **new, unsent** receipt as in step 4. The demo receipt from step 6 is closed. These examples assume the documented local test model.

```mermaid
flowchart TD
    P["Alex reviews an unsent question"] -->|Send| Q["Sam's private queue"]
    P -->|Resolve from enabled copy| R["Alex sponsors a personal answer"]
    Q -->|Answer by hand| A["Alex and Sam see the reply"]
    Q -->|Alex allows the model| D["Sam sponsors a private draft"]
    D -->|Sam approves the exact text| A
    R --> S["Only Alex sees the result"]
```

| Alex’s command | Whose limit applies | What happens |
|---|---|---|
| `consult send "$receipt"` | No hosted turn | Sam can answer manually. |
| `consult send "$receipt" --allow-model local/example-model` | Sam’s, only if Sam requests a draft | Sam can review a model draft in private or answer by hand. |
| `consult resolve "$receipt" --model local/example-model --funding local` | Alex’s | Alex gets a personal answer from an enabled copy. Sam receives no question. |

### Review a model draft before release

If Alex allowed the model and Sam wants a draft, Sam runs the following commands.

```sh
./medina as sam consult draft "$receipt" --model local/example-model --funding local
./medina as sam consult show "$receipt"
```

Repeat `consult show` until the turn finishes. Read `draft` in full. To release it, replace `REVIEWED_DRAFT_HASH` with the matching `draft_hash`.

```sh
./medina as sam consult approve "$receipt" --hash REVIEWED_DRAFT_HASH
```

### What the provider receives

The host starts a fresh OMP history with tools disabled. It sends the question and either the selected passage or the full publication. The host checks access before dispatch and before saving the answer. Cancelling cannot recall data already sent or reverse charges.

- The host allows one model operation per receipt. An interrupted or unverifiable attempt stays `uncertain` for reconciliation. The host never retries it automatically.
- If verified output is unusable, the sponsor sees `turn.output` set to `unavailable`. The report retains valid usage. Sam can still answer a queued question by hand.
- If the sponsoring device loses access during a turn, the host discards the draft.

## Verify with two people

Run `make -C app proof-knowledge` for a one-machine test with HTTPS, OMP, a temporary wiki and scripted providers. For an independent trial, use two people on separate workstations with fresh credentials.

1. Publish two different synthetic references. Keep a distinct private marker outside each selected section. Enable a copy, disconnect one workstation and find its quoted answer from the other.
2. Ask about a specific line in each direction. Restart the host after sending. Check that each owner receives exactly one pending question, sees the intended text and can release a reply. Check that both private markers stay absent.
3. Grant a third account mailbox access. Verify its Desk omits the question and direct access by ID fails. Withdraw one publication and confirm its answer and copy stop serving.
4. With a scripted model, retry the same approved operation. Match one provider request per sponsor to the [usage report](budgets.md#review-attribution). Record the build, receipt IDs, decisions and mismatches. Omit secrets and message contents from the trial log.
