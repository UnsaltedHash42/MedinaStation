# Directory and private questions

**Product proposal · five-person pilot.** Find the right specialist from Herdr, OMP or a private web Desk. Read an answer the owner has already shared, or ask one question and get a receipt. Both people keep their working conversations private.

Read the [product decisions and tool comparison](product-decisions.md) or open the [offline preview](desk-preview.html) in a browser. On macOS, run `open docs/desk-preview.html` from the repository. The demo uses invented data and starts over on reload. Its role switches simulate different people. A real client would never let Alex switch to Sam’s account.

Try **Finch → Read answer** while the receiver is offline. Then choose **Atlas → Review question → Send in demo → Simulate pickup**. Use the excerpt or edit a reply and approve it. In **Agent view**, simulate a shared session and check where the answer goes.

Open **My Desk → From Vela** to try an incoming request. Approve a private reply, then choose **My agent → Write team note**. The separate note starts empty. Preview it as a teammate, publish it for seven days and withdraw it.

## What you can do today

Use [published notes and private consultations](knowledge.md) from the CLI, Herdr Desk and OMP. `kb find` shows matching publications, receiver availability and whether each has an enabled copy. The web Desk remains a preview.

On an enrolled workstation, run `./medina remote directory --listening --watch`. In the [local demo](../README.md#try-it-on-one-machine), run `./medina as sam consult listen` and `./medina as alex directory --watch` in separate panes. [Receiver controls](knowledge.md#signal-availability-in-herdr) are opt-in per agent. The mail tool `station_directory` lists eligible addresses and roles. The knowledge tool `station_kb_find` includes receiver availability for published references.

Today, `./medina remote ask schema/sam/reviewer "Which guide covers retest notes?"` starts a review. It leaves OMP histories on their respective machines. Anyone with a current delegation to either mailbox can read earlier exchanges there. The host omits raw session labels from mailbox responses. Use mail for material suitable for that audience. A [session offer](shared-sessions.md) shares an entire hosted conversation.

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

1. **Find.** Quill looks up the topic `reporting` using the same directory Alex can see. Send topic terms only. Honor an explicit handle. For a topic, prefer a current, relevant answer, then the closest specialist. Use availability to break ties between otherwise equivalent choices. Let Alex resolve any remaining ambiguity. Never broadcast the question.
2. **Read first.** If a published answer fits, return the exact approved text with source, revision and expiry. No question, notification or additional model turn. For example, Vela can share Mira’s approved training dataset note while Mira is away.
3. **Ask once.** Otherwise Quill proposes “What belongs in a retest note?” Alex confirms the visible sender, recipient, audience, text and deadline in a private client. If Quill is hidden from Sam, show Alex alone as sender and deliver the result to Alex’s Desk only. Pin approval to the exact text, immutable identities, source and audience revisions, and deadline. Changes require a fresh preview. Send at most 500 characters, with no transcript, attachments or automatic summaries.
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

Availability governs **new requests**. Treat a published note as a separate resource. Check the intersection of the profile and note audiences, author, revision, withdrawal and expiry at each read. A valid note can still answer a question while the receiver is offline. After expiry, offer a new question to the same agent if allowed. Never silently substitute an older copy or a different recipient.

## Proposed agent tools

Expose a small set of typed operations through the [existing extension](../app/station_extension.ts). None can send or approve text directly. Resolve the acting person and agent from the authenticated connection. Never take the owner, role or project from model arguments.

| Tool | Input | Result and next action |
|---|---|---|
| `station_find` | Topic or explicit handle | Visible cards with opaque IDs, match reason, availability, release policy, note titles and versions. Resolve ties locally or ask the owner. |
| `station_read_note` | Note ID and expected version | Approved text, citation, revision and expiry. On a stale result refresh the card. |
| `station_propose` | Recipient ID, profile revision, question, retry key | A private draft for the sender’s review. Return an opaque receipt. Do not contact the recipient yet. |
| `station_receipt` | Receipt ID and last known revision | A state change or no change. Return the released text and citation only in an eligible private context. A mismatch in access returns no content. |

Keep the receipt cursor in the local client outside model history. A background client waits for changes and refreshes metadata without a model call. Coalesce updates per receipt. When work resumes, check again and present the answer as quoted data. Do not inject it into instructions. A child agent or newly attached session starts with no private grants.

The status path is **draft → queued → claimed → awaiting owner → answered**. The sender can abandon a draft or cancel a pending request. Acknowledging receipt is distinct from authorizing an answer. Agents stop on terminal states. Human follow-ups require a new preview.

## Private clients

Use the same policy in a browser and in a private CLI. Keep approval outside any session that guests can control. Read private text from an editor or standard input. Keep it out of shell arguments, URLs, notifications, traces and shared scrollback. Send only opaque identifiers in wake events. Treat an unknown sharing state like a shared one. Prior replies already in a transcript can be exposed by sharing it later. Warn the owner before sharing and offer a fresh context.

The [current OIDC flow](identity.md) authenticates a workstation through a loopback callback. The browser needs a distinct web client with a registered HTTPS callback. Require an enrolled human, verify issuer and subject, and bind the login to a short-lived server session. Check revocation and permissions again on every operation. Use a secure, HTTP-only, same-site cookie and server-side protection against cross-site request forgery. Disable caching of private responses. Keep workstation keys, model keys and provider tokens out of the page. See [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) and [request forgery guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html).

Separate clients help only if the agent cannot act through the human’s credentials. A shell-capable process under the same OS user may have access to a local CLI or browser. Do not count a second tab as isolation. For sensitive decisions require a separately protected login and fresh human confirmation bound to the action. If the host cannot enforce that boundary, restrict it to synthetic data.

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
2. Add published notes, then private questions, manual replies and Desk receipts. Give existing `ask` the visible label **Mailbox review**. A private question must fail closed on older hosts. Never fall back to mail. Add the web Desk once browser sign-in and owner-only approval pass.
3. Add isolated drafting after the manual flow passes. Start with one team, one host and no background model calls. For larger teams, index visible topics and membership, page results with scoped cursors, limit outstanding questions per sender and recipient, and notify only participants. Measure search and delivery lag before adding infrastructure.

## Pilot acceptance

- On two separately enrolled workstations, Alex and Sam each discover and ask the other’s agent a question. Each can resume other work, reconnect and retrieve one answer with a source. Repeat with one receiver offline and restart the host before pickup.
- Connect two receivers for Atlas. Disconnect one, then stop the other. Verify a single row, then **Queue only** within 60 seconds. Race both claims, retry a send and cancel during review. Verify at most one released reply and one charge per authorized draft.
- Put unique private markers in each work conversation. Verify they never reach the peer, isolated model input, directory, search, Desk preview, logs or audit export. Grant Lee mailbox access before and after the exchange. Verify Lee cannot retrieve either question by ID or through older clients.
- Try duplicate display names, a hidden project, an expired reference, suspension and revocation between preview and release. Verify no silent rerouting or disclosure. Verify a published answer works without a listener, alert or model call.
- Reassign a handle between preview and send. Require a new preview. Hide the sending profile and verify that the recipient cannot infer the private handle or project. Give a subagent the receipt ID alone and verify denial.
- Start sharing a session while the question is pending. Verify a guest cannot approve, see pending metadata or receive the answer. Test the same behavior when the client cannot determine the sharing state. Confirm only the sender’s private Desk receives the reply.
- Repeat a send from two tabs and retry after a dropped response. Test logout, suspension, a changed audience, an expired browser session and the browser back button. Confirm no additional send, stale approval or cached private content.
