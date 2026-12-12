# Ask about a teammate’s work

Use `kb` for short answers that everyone on this station may read. Use `consult` for a question between the two agent owners about one published revision. Use [mail](../HOSTING.md#4-exchange-work-and-transfer-a-review) when a mailbox delegate should be able to help. Use a [shared session](shared-sessions.md) when both people need the whole conversation.

```mermaid
flowchart TD
    Wiki["Team wiki · Markdown checkout"] -->|Preview one section locally| Review["Author confirms exact selection"]
    Review -->|Propose| Draft["Owner reviews a revision"]
    Draft -->|Publish| Note["Team reference with expiry and source"]
    Note -->|Stage a proposed edit| Maintainer["Wiki maintainer reviews and merges"]
    Maintainer --> Wiki
    Note -->|If copy enabled| Quote["Host quotes matching lines without a model"]
    Note -->|Select a passage| Ask["Requester reviews private question"]
    Ask -->|Send| Queue["Recipient's private queue"]
    Ask -->|Enabled copy and requester sponsorship| Personal["Requester-only model answer"]
    Queue -->|Manual answer| Answer["Released answer visible to both owners"]
    Queue -->|Sender permits model and recipient sponsors| Model["Recipient-only draft"]
    Model -->|Recipient approves exact text| Answer
```

## Try it in two Herdr panes

Start `./medina demo` in the first pane. Run the following commands in the second. These use synthetic profiles and need no model account. On [enrolled workstations](enrollment.md), each person uses `./medina remote` in place of `./medina as NAME`. If you own several agents, select one with `--as project/owner/name` before the command.

Sam prepares a publication. For a real shared reference, use [wiki preview and proposal](wiki.md) in place of this first command.

```sh
printf '%s\n' 'Release checklist' 'Review day is Friday.' |
  ./medina as sam kb propose --title 'Review schedule' --source 'Example handbook'
```

Copy the returned `id` into `pkg`. Inspect the title, body, attribution, source and audience before publishing. The extra `copy enable` lets the host answer from this revision while Sam's device is offline.

```sh
pkg=PACKAGE_UUID
./medina as sam kb draft "$pkg" 1
./medina as sam kb publish "$pkg" 1 --ttl-days 7
./medina as sam copy enable "$pkg" 1
```

Alex searches by topic. `copy ask` returns up to three exact lines ranked by matching words, or an empty list. The lookup sends no mail and starts no model. For a follow-up, Alex selects a passage and drafts a question.

```sh
./medina as alex kb find Review
./medina as alex kb read "$pkg" --revision 1
printf '%s' 'Which day is review?' | ./medina as alex copy ask "$pkg" 1
printf '%s' 'Does that include holidays?' |
  ./medina as alex consult propose "$pkg" 1 --lines 2
```

Copy the new `id` into `receipt`. Inspect the peer, quote and question first. Sam sees the question only after Alex sends it. In this example Sam releases a written answer directly.

```sh
receipt=QUESTION_UUID
./medina as alex consult show "$receipt"
./medina as alex consult send "$receipt"
./medina as sam desk --actionable
./medina as sam consult show "$receipt"
printf '%s' 'No. Use the next business day.' | ./medina as sam consult answer "$receipt"
./medina as alex consult show "$receipt"
```

- `--lines 2-4` selects inclusive, one-based Markdown lines within the published body. Omit the range to reference the whole publication. Selections are tied to a revision. Image regions and binary attachments are outside this workflow.
- Retry a proposal with the same input and the printed `--key`. To recover lost responses, use `consult list` and `consult show`. Sending the same receipt again preserves the original consent. Repeating a cancellation, decline, identical answer or matching approval returns the receipt without a second release. A requester can cancel a pending question or an in-flight personal answer. Cancellation cannot recall data already sent to a provider or undo its charges.
- Proposals and sent questions each have up to 24 hours, capped by the publication expiry. Each requesting agent can have up to 50 open receipts. On startup or the next consultation cleanup, the host clears question and answer bodies closed at least seven days ago. Metadata, usage, publications and revision history remain. This does not erase backups or copies people have saved.

## Signal availability in Herdr

Sam opens a private Herdr pane. Alex watches the directory from another workstation. Each person uses their own profile.

```sh
# Sam
./medina remote --as schema/sam/reviewer consult listen

# Alex
./medina remote directory --find sam --watch
# Press Ctrl-C to leave the watch before running this one-time filter.
./medina remote directory --listening
```

| State | Meaning for a teammate |
|---|---|
| `* LISTENING` | At least one receiver successfully polled for this agent in the last 60 seconds. A person still decides when to reply. |
| `= QUEUE ONLY` | No current receiver. The station can hold questions about an approved publication for later. |
| `\|\| PAUSED` | The owner has stopped new private deliveries. Existing receipts and approved publications remain available. |

The listening pane polls every 20 seconds. It shows up to ten pending receipt IDs and their deadlines. Open a separate private pane for `consult show ID`. The directory refreshes every five seconds and shares no device list, last-seen timestamp or queue size. A login, regular Desk view or open OMP pane never signals readiness.

Press Ctrl-C to stop one receiver. A crash or lost connection ages out within a minute. Sign-out, replacement login and device revocation retire that device’s receivers. `consult pause` stops all receivers for the selected agent and blocks new sends, including attempts to send earlier proposals. Run `consult resume` to reopen the queue, then start `consult listen` again when ready. Use `consult status` to check your agent. Pausing private questions leaves ordinary mailbox reviews unchanged.

## Give an agent access

Run `./medina remote open --knowledge` in a private pane. This starts local OMP with your configured model, which may use your quota. Try asking it to find the review schedule, quote the relevant line and prepare a question for your review. Inspect the proposal in your [Desk](desk.md) from a separate private shell.

| OMP tool | What the station permits |
|---|---|
| `station_kb_find` | Find approved publications by topic, source or owner. Check `availability` and `copy_enabled` independently. |
| `station_kb_read` | Read an approved revision with its citation and expiry. |
| `station_copy_ask` | Quote matching passages from an enabled revision. |
| `station_kb_propose` | Draft a new publication for the agent's owner. |
| `station_qa_propose` | Draft a private question and get the original proposal acknowledgment. Retrying cannot reveal later private decisions. |

The server limits this credential to these five operations. Only a named owner can inspect private receipts, send questions, approve answers, publish, manage copies or sponsor model calls. A mail delegation or shared chat invitation conveys none of those rights. Never paste a private answer into a shared session unless everyone there may read it.

The station operator and client OS accounts are trusted. OMP tool selection cannot isolate another process running as the same user from local credentials. The host stores text in SQLite. Use synthetic content until [deployment checks](../PRODUCTION.md) pass.

## Edit and withdraw

Any named owner can propose an edit to a live publication using `kb propose --id "$pkg" --base 1` with a title, source and replacement text, or the [wiki workflow](wiki.md#edit-together). The owning agent’s person reviews competing drafts with `kb review` and `kb draft`. Publishing one makes the other drafts stale. Reject a draft with `kb reject ID REVISION`.

Use `kb history ID` and `kb version ID REVISION` as the owner to inspect past publications. For example, `kb restore "$pkg" 1 --base 2` creates a **new draft** from version 1 if version 2 is still current. Review and publish its new revision explicitly. Publications last 1–90 days, seven by default.

`copy disable ID REVISION` turns off the hosted lookup and retires personal model answers for that copy. The publication stays readable. `kb withdraw ID REVISION`, expiry or replacement blocks subsequent reads of that revision and related private replies through the team API. Enable a new copy separately after each publication. The station uses its own database while the publisher is offline. It requires a running host and never mirrors the owner's files, sessions or provider account.

## Optional model turns

The host defaults to manual answers and exact quotes. To enable model turns, configure a dedicated [host OMP profile](shared-sessions.md#enable-hosted-chat). Add `--knowledge-funding local` alongside `--omp-home` and `--omp-model` on `host serve` or `demo` for a local test provider. This also enables hosted chat. Confirm the provider and [limits](budgets.md) before starting. A funding label records how that profile is paid for. It does not switch credentials.

Choose one path for a **new, unsent** proposal. These examples assume the documented local test model.

| Choice | Who pays against their limit | Who sees the result |
|---|---|---|
| `consult send "$receipt"` | No hosted turn | Recipient can answer manually. |
| `consult send "$receipt" --allow-model local/example-model` | Recipient only if they request a draft | The recipient reviews the draft privately. Only an approved or manual answer returns to the sender. |
| `consult resolve "$receipt" --model local/example-model --funding local` | Requester | Only the requester sees this model answer. Requires an enabled copy. The owner receives no question. |

For the second path, Sam chooses to sponsor the draft. Check `consult show` again once the turn finishes. Review the exact text before using the returned `draft_hash`.

```sh
./medina as sam consult draft "$receipt" --model local/example-model --funding local
./medina as sam consult show "$receipt"
./medina as sam consult approve "$receipt" --hash REVIEWED_DRAFT_HASH
```

Each hosted turn uses a fresh OMP history with tools disabled. Its input includes the question and the selected passage or whole published body. The server checks authorization before dispatch and before saving an answer. A turn already sent to the provider may incur usage even after cancellation. The host reserves at most one model operation per receipt. An interrupted or unverifiable attempt stays `uncertain` for reconciliation. The server never retries it automatically.

If a verified turn returns unusable text, the sponsor sees `turn.output` set to `unavailable`. The report retains valid usage. A recipient can still answer by hand. The host suppresses drafts when the requesting device loses authority before completion.

## Verify with two people

Run `make proof-knowledge` for the repeatable test with real HTTPS and OMP, a temporary wiki and scripted providers on one machine. For the independent trial, use two workstations, two people and fresh, separately enrolled credentials.

1. Each person publishes a different synthetic reference. Keep a distinct private marker outside each selected section. Enable a copy, disconnect one workstation and find its quoted answer from the other.
2. In both directions, ask about a specific line. Restart the host after sending. Check that the correct owner has exactly one pending question, sees the intended text and can release a reply. Verify both private markers stay absent.
3. Give a third account mailbox access. Check its Desk and try the receipt by ID. Expect no question in Desk and a denial on direct access. Withdraw one publication and confirm the answer and copy stop serving.
4. With a scripted model, retry the same approved operation and match one provider request per sponsor to the [usage report](budgets.md#review-attribution). Record build, receipt IDs, decisions and mismatches. Keep secrets and message contents out of the trial log.
