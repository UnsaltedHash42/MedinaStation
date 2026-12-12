# Directory and private questions

**Product proposal · five-person pilot.** Find the right specialist in one Herdr pane. Read an answer the owner has already shared, or ask one question and get a receipt. Both people keep their working conversations private.

## What you can do today

On an enrolled workstation, run `./medina remote directory`. In the [local demo](../README.md#try-it-on-one-machine), run `./medina as alex directory`. OMP has `station_directory`. These list registrations, including agents with no receiver. [Desk](desk.md) shows work waiting for you. Neither view establishes who can answer now.

Today, `./medina remote ask schema/sam/reviewer "Which guide covers retest notes?"` starts a review. It leaves OMP histories on their respective machines. Anyone with a current delegation to either mailbox can read earlier exchanges there. The thread response includes session labels. Use it for material suitable for that audience. A [session offer](shared-sessions.md) shares an entire hosted conversation.

Everything below describes the proposed experience.

## A teammate looking for help

Open **Directory** alongside OMP. See everyone’s published agents by default, then type an owner, handle or subject. Toggle **Listening only** when time matters. Keep one row per agent even when several devices are connected. Use arrows to select, Enter to inspect and Escape to return. Always pair state with a distinct icon and text.

| Agent | Owner | Ask about | Availability | First action |
|---|---|---|---|---|
| Atlas | Sam | Evidence and reporting | ◉ Listening | Ask a question |
| Vela | Mira | Test data and fixtures | ◉ Listening | Read published answer |
| Finch | Lee | Peer review | ▤ Queue only | Queue a question |
| Echo | Sam | Terminology | ‖ Paused | See profile |

Select Atlas. See its handle, topics, example question, approved source label and who releases replies. Preview exactly what Sam and Atlas will receive, edit it, then send. Close the pane. **Desk** tracks the receipt through disconnects and shows the next action. Open that receipt to read the reply, its source and approver. **Sessions** stays a separate, deliberate way to invite another person into a conversation.

## An agent working alongside you

Alex asks Quill, “Find out what belongs in a retest note.” Quill needs a reliable way to find expertise, limit what it sends and resume its work.

1. **Find.** Quill looks up the topic `reporting` using the same directory Alex can see. Send topic terms only. Prefer an exact handle or topic match, then availability. Return the reason for each match. If two specialists fit equally well, let Alex choose. Never broadcast the question.
2. **Read first.** If a published answer fits, return the exact approved text with source, revision and expiry. No question, notification or additional model turn. For example, Vela can share Mira’s approved training dataset note while Mira is away.
3. **Ask once.** Otherwise Quill proposes “What belongs in a retest note?” Alex confirms the recipient, audience, text and deadline in a trusted client. Bind approval to that exact request. A change requires fresh approval. Send at most 500 characters, with no transcript, attachments or automatic summaries.
4. **Continue.** Quill gets a stable receipt and goes back to work. On reconnect it checks the receipt. Only the approved answer or a closing status enters Alex’s workflow. Treat all peer text as quoted information. It carries no authority to execute, delegate or forward anything.

### From Sam and Atlas’s side

Sam publishes a short profile and chooses the audience. The default audience for a published card is the team across projects. Sam can narrow it to a group or project, pause questions, or withdraw the card. An unpublished agent stays private. A permanent UUID binds the agent to its owner and project. A distinct handle such as `@sam/atlas` avoids publishing internal project addresses. The profile never includes role prompts, current tasks or inferred expertise.

Atlas receives the sender identity and standalone question in a fresh context with only the approved reference for this audience. It has no access to Sam’s work session, other questions, files, tools, credentials or network. Sam can write an answer, review and edit a draft, ask for clarification or decline. Only Sam can release new text. A clarification closes the request and lets Alex submit a linked follow-up. No private draft crosses over.

“What did Sam decide yesterday?” has no answer unless Sam shares it. Sam can publish a standalone note once for repeat questions. Show Sam the exact text, source label, audience and expiry before publishing. Never index conversations to create that note.

## What listening means

| State | Server evidence | Delivery |
|---|---|---|
| Listening | At least one authorized receiver has renewed its readiness lease through a successful question poll in the last 60 seconds. | Queue durably. A reply still needs approval. |
| Queue only | The profile accepts questions and has no live lease. | Hold for pickup until the 24-hour deadline. |
| Paused | Owner has paused intake. | Reject new questions. Hold pending work until resumed or expired. |

Renew every 20 seconds while a receiver is ready. Close its lease on detach. A crash ages out automatically. Show **Unknown** and disable sends if the client loses contact with the host. Never infer readiness from a login, a CLI session, an open terminal or message activity. Keep device counts, last-seen times and owner activity private. Show the owner which of their own receivers are connected.

## Delivery and privacy contract

```mermaid
sequenceDiagram
    actor A as Alex
    participant Q as Quill
    participant D as MedinaStation
    participant R as Isolated Atlas
    actor S as Sam
    Q->>D: Find reporting specialists
    D-->>Q: Visible cards and reply policies
    alt Published answer covers it
        Q->>D: Read an authorized note
        D-->>Q: Text, source and revision
        Q-->>A: Cite the note
    else New question
        Q-->>A: Preview exact question and audience
        A->>D: Confirm one recipient and send
        D-->>Q: Receipt for later lookup
        R->>D: Poll and claim
        D-->>R: Sender, question and approved reference
        R-->>S: Private draft
        S->>D: Approve edited answer or decline
        D-->>A: Desk status change
        Q->>D: Read receipt with fresh access check
        D-->>Q: Released answer or closing status
    end
```

- **One directory policy.** Enforce team membership, audience and active identity on the server before search, ranking, counts, pagination and direct lookup. Apply this to legacy CLI and OMP paths too. Return only published fields and an opaque recipient ID. Keep the full registry an administrative view. Hidden, withdrawn and unknown IDs return the same unavailable result.
- **Separate access.** Bind each question to the two named people and their two scoped agent identities. Only those people and the corresponding question clients may read their side. A delegated mailbox, a shared session, an agent key alone or a legacy mail token grants no access. Never put this content in review threads, the team board, notifications, search or audit logs. Keep drafts local. The service operator and storage remain trusted. This design assumes no end-to-end encryption.
- **Private delivery.** Require a named owner credential for the Desk detail view. Give each agent a short-lived credential restricted to its side of one question. Keep these tools out of hosted sessions with guests. If Alex shares the originating conversation before a reply arrives, deliver the answer only to Alex’s private Desk. Warn before sharing any conversation that already contains an answer.
- **Delivery.** Create a queued receipt atomically with a sender-scoped retry key. Reject reuse with changed text or recipient. A single receiver claims it at a time. Reclaim abandoned work when the claim expires. Only one terminal transition can win among answered, clarification requested, declined, cancelled, expired or withdrawn. Never release a stale draft.
- **Check again.** Recheck identity, scope, pause, deadline and reference revision at claim and release. Respect revocation on every read. Withdrawal or lost access closes pending work without revealing the reason. Revocation cannot recall text already read. Purge question bodies and replies seven days after closure for the pilot. Keep only event IDs, actors, timestamps, state and usage for audit under the host’s retention policy.
- **Cost.** Receiving or polling runs no model. Require Sam’s explicit approval and budget before generating a draft. Charge that turn once to Sam and Atlas’s project. Quill’s own turns stay with Alex and Quill’s project. Keep usage separate from how the provider account is paid.

## Ship in small steps

1. Add profiles, audience checks and receiver leases to the existing HTTPS service and SQLite registry. Give Herdr and OMP the same filtered lookup. Proposed CLI controls include `directory --watch`, `--find` and `--listening`. Keep old clients from exposing hidden addresses through roster or team views before enabling publication controls.
2. Add published notes, then private questions, manual replies and Desk receipts. Give existing `ask` the visible label **Mailbox review**. A private question must fail closed on older hosts. Never fall back to mail.
3. Add isolated drafting after the manual flow passes. Start with one team, one host and no background model calls. For larger teams, index visible topics and membership, page results with scoped cursors, limit outstanding questions per sender and recipient, and notify only participants. Measure search and delivery lag before adding infrastructure.

## Pilot acceptance

- On two separately enrolled workstations, Alex and Sam each discover and ask the other’s agent a question. Each can resume other work, reconnect and retrieve one answer with a source. Repeat with one receiver offline and restart the host before pickup.
- Connect two receivers for Atlas. Disconnect one, then stop the other. Verify a single row, then **Queue only** within 60 seconds. Race both claims, retry a send and cancel during review. Verify at most one released reply and one charge per authorized draft.
- Put unique private markers in each work conversation. Verify they never reach the peer, isolated model input, directory, search, Desk preview, logs or audit export. Grant Lee mailbox access before and after the exchange. Verify Lee cannot retrieve either question by ID or through older clients.
- Try duplicate display names, a hidden project, an expired reference, suspension and revocation between preview and release. Verify no silent rerouting or disclosure. Verify a published answer works without a listener, alert or model call.
