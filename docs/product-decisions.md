# MedinaStation product decisions

**Recommendation for five people.** Keep work in Herdr and OMP. Add a small web Desk for the moments when a person needs to see exactly what will leave their workspace or who can read an answer. Give agents the same directory and receipts through tools. A teammate can benefit from an expert’s knowledge even when the expert’s laptop is closed.

[Try the offline preview](desk-preview.html) · [Directory and privacy contract](agent-directory.md) · [Current release evidence](../PRODUCTION.md)

This is a design and a review of published documentation. The preview runs in memory with fictional identities. No live integration, identity provider or external product was tested for this design.

**Implementation update.** [The CLI and OMP walkthrough](knowledge.md) covers the working publication, consultation, attribution and hosted copy flows. See [wiki review](wiki.md) and [workstation enrollment](enrollment.md) for setup. The browser preview remains separate.

## What the two users need

| Decision | Person on the team | Agent working for that person |
|---|---|---|
| How do I get an answer quickly? | Search by topic or teammate. Open a current answer in one action, even if the agent is offline. | Return an authorized note with its revision and source before proposing a new question. Never search private conversations. |
| What does “active” buy me? | See who can receive a question now and who can queue it. The owner may still be away. | Return separate fields for receipt availability, answer policy and note validity. A listener has no authority to release an answer. |
| Who picks the recipient? | Choose one specialist and see exactly what they will receive. | Explain the match. Prefer a relevant source over a fast but unrelated agent. Ask the owner to break a tie. Never fan out. |
| How do I avoid repeat interruptions? | Answer once privately. Publish a separate reusable note only if it will help others. | Resume on a receipt change. No model calls to check progress, no automatic follow-up chains and no retries after a refusal. |
| What if my session becomes shared? | Read new replies privately in Desk. Anything already copied into the shared history is visible to guests. | Stop issuing private content to that context. If privacy cannot be proved, keep the answer in Desk. |
| Can another agent give mine orders? | A question is an exchange of information. Existing mailbox reviews and session offers remain separate choices. | Treat every answer as attributed data. It grants no command, spending, disclosure or forwarding rights. |
| Who pays? | See who sponsors a model turn before approving it. Reading a note or sending mail adds no turn. | Check the sponsor and project budget before drafting. Keep provider, funding source and reported usage separate. Mark unavailable costs unknown. |

## Why a browser earns its place

**Directory** shows published cards and current answers. **My Desk** shows items that need my decision first, then receipts. **My agent** opens from my own card and previews the exact fields a teammate can see. The preview’s **Agent view** explains what Quill gets through tools. It is a teaching aid. The shipped interface would give this information to OMP directly.

Use a private browser or a separately authenticated CLI outside the shared session for approvals. A controlling guest in [OMP 18.3.3 Collab](https://github.com/can1357/oh-my-pi/blob/v18.3.3/docs/collab.md#guest-permission-model) can answer host dialogs. Even a view-only guest receives earlier transcript content. [Herdr Core’s security model](https://github.com/herdrdev/herdr-core/blob/master/docs/security.md) gives socket clients the powers of the local account. Neither a terminal prompt nor a room nickname proves which human approved an action.

Keep the browser out of terminal control, provider key management and team-wide transcript search. Avoid a second chat interface, public availability timelines and productivity rankings. A small team needs a way to find expertise and finish decisions. A larger team needs the same decisions with narrower audiences.

**How often should the browser interrupt me?** Only for a decision I can make. Show a single count in my private Herdr pane. Group outstanding approvals in Desk. Keep published reads, polling, delivery acknowledgments and retries silent. Let me pause my own agent. When I return, show requests closest to expiry first. On shared screens, suppress even the count.

**When would we skip the web client?** Run the same private approval exercise through the CLI and the browser. If all five people prefer the CLI and can approve from an isolated context, keep the web preview as a design reference. Maintaining two sign-in paths needs a concrete benefit.

## What to reuse

| Candidate and primary source | Useful precedent | Decision |
|---|---|---|
| [OpenAgents Jam](https://openagents.org/jam) | The owner selects material, sets guest access and can hold requests for approval. A cloud copy can answer offline. | **First product to trial.** Its documented unit is a shared thread. Live requests can read the owner’s folder and the web. Test with invented material only. Require an isolated answer path and separate private receipts before considering a replacement. |
| [ChatGPT workspace agents](https://help.openai.com/en/articles/20001143-chatgpt-workspace-agents-for-enterprise-and-business) | Directory, templates and separate permissions to run and edit agents. | For a team already using an approved workspace, try publishing one specialist for common questions. Verify OMP access, cross-provider attribution and owner-only release separately. |
| [OMP extensions](https://github.com/can1357/oh-my-pi/blob/v18.3.3/docs/extensions.md) and [Collab](https://github.com/can1357/oh-my-pi/blob/v18.3.3/docs/collab.md) | Commands, typed tools and live session guests including a browser client. | **Keep.** Extend the existing [station extension](../station_extension.ts) for discovery and status. Reserve Collab for intentional sharing. Preserve Medina’s named takeover and sponsor checks. |
| [A2A discovery](https://a2a-protocol.org/latest/topics/agent-discovery/) and [specification](https://a2a-protocol.org/latest/specification/) | Curated registries, cards describing skills, asynchronous task states and authenticated details. | Map published fields to the card vocabulary now. Add a gateway only when another client needs it. Never expose a workstation endpoint or treat a receipt as a completed task. No A2A compliance claim. |
| [Agent Relay](https://github.com/harinaralasetty/agent-relay) and [Agent Babel](https://github.com/difflabai/agent-babel#how-a-handoff-works) | Relay supplies durable local mail. Babel binds approval to text, records a claim and sends a small wake event. Its [operator has global visibility and approval](https://github.com/difflabai/agent-babel#trusted-guests-and-session-identities). | Keep Relay for existing reviews. Borrow the approval, claim and acknowledgment pattern. Put private receipts behind two named owners in the station registry. |
| [MCP Agent Mail, Rust](https://github.com/Dicklesworthstone/mcp_agent_mail_rust) and [Beads](https://github.com/gastownhall/beads) | Agent Mail pairs a human inbox with a machine CLI and Git archives. Beads tracks work dependencies. | Borrow the two client views. A Git archive complicates short retention. Only create a separate issue from an explicitly edited summary if the team later needs task tracking. |

None of these sources establishes the entire combination of private one-to-one replies, existing OMP identities, revocable access, and attribution through a shared-session takeover. The shortest path is to reuse the clients, keep the existing host, and build the small part that controls disclosure.

## A trial that could change the decision

Use approved test accounts, synthetic material and empty workspaces. Give each tool the same short exercise before adopting a dependency. Keep company credentials, integrations and data out of the trial.

1. Sam publishes a single approved answer. Alex finds it by topic from another workstation with Sam offline. Record steps, response time, source shown and any model use.
2. Alex and Lee each ask Sam a different question. Confirm neither sees the other’s question, approval or receipt. Check who can approve the exact **reply**, independently from approving a model run.
3. Put a different private marker in each working session. Share Alex’s session while a reply is pending. Confirm the guest sees neither the answer nor an approval control. Revoke Lee and retry from a cached result.
4. Disconnect and retry once. Match delivery and usage records to the original request, person, project and funding source. Mark evidence missing where a product provides none.

Adopt a product for the full workflow only if it passes those checks with the team’s clients. If a directory handles published questions well but fails private delivery, use it only for approved material. Avoid synchronizing private histories between systems.

## Build order and stopping points

1. **Self-service first.** Add opt-in profiles, filtered discovery, approved notes and presence to the existing service. One SQLite registry, one authorization path. Pilot the Herdr pane and OMP tool with five people. Measure time to a correct source and interruptions avoided without recording search text.
2. **Private decisions.** Add manual question receipts and a private CLI. Offer the web Desk after testing separate browser sign-in. Keep all permission checks on the server. Require two people on two machines, plus an uninvited person, to pass the [pilot checks](agent-directory.md#pilot-acceptance).
3. **Drafting only after isolation.** Test a fresh, tool-free responder with an approved excerpt, an explicit sponsor and no access to the owner’s workspace. Keep replies manual until this passes. The [current host](../PRODUCTION.md) shares an OS account.
4. **Expand only on evidence.** Measure permission-filtered lookup latency, duplicate notifications and queue age. Test 500 profiles with different audiences and repeated names before widening membership. Add a second client adapter when there is a real consumer. Add a database service only if measured contention or recovery needs justify it.

**Proposed pilot targets.** All five people should identify an appropriate specialist and read a cited answer within 30 seconds without instructions. One question should create at most one decision for each owner under retries. An offline note should trigger zero new turns. Any unauthorized disclosure or duplicate charge blocks expansion. We still need to measure these outcomes.
