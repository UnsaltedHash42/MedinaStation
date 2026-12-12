# MedinaStation release decision

**Trusted-team MVP.** The hosted service supports named enrollment, expiring mailbox grants, review handoff and an action log. Workstation OMP clients handle mail. The optional hosted chat shares one OMP conversation and reports available usage by sponsor. Federated identity, live terminal control and provider reconciliation remain open.

## Evidence from the MVP

`make proof-https` uses three synthetic accounts and four credentials on one machine. It exercises restart, revocation, transfer and rejection of the previous writer. `make proof-team` sends mail through Herdr and OMP over HTTPS with a deterministic model. The earlier Mac and VM trial used two enrolled accounts under one operator, verified a boot ID change and checked both messages and an explicit handoff. A trial with independent people remains open.

`make proof-vm` ran the two-way mailbox test and [shared chat handoff](docs/shared-sessions.md) over a host-only network. Sam’s key originated in a disposable macOS guest. Alex used the host Mac. The same OMP session continued after an HTTPS service restart. The scripted model saw all prior turns in order. Alex, Sam and Alex sponsored three turns, with three matching provider requests despite a retry. The old writer, a second device and a mailbox-only delegate were denied. This measures synthetic usage under one operator.

## Evidence from the original pilot

One operator ran two workstations and used two enrolled agent credentials. Two independently addressed threads contain the expected synthetic values, linked replies and accepting owners. The operator recorded the guest shutdown and restart. The historical verifier encoded that reboot narrative as a constant and chose threads by reviewer address. That method can select an old success after repeated trials.

For repeat runs, record the build and both request receipts as the agents send. Give each workstation a unique challenge for that run. Capture each agent's authenticated board with `remote.py team` and check those exact receipts:

```sh
python3 tests/hosted_exchange.py writer-board.json reviewer-board.json writer-request-uuid reviewer-request-uuid
```

This checks agreement, direction, sponsorship and reply links. Check answer values against the independent challenges. Capture the operating system's boot identifier on the guest before and after a restart to establish an actual reboot. Archive these artifacts with the build identifier, time and human subjects in the approved environment. Keep test mail synthetic.

## Decisions before company use

| Release gate | Current evidence or gap | Required acceptance |
|---|---|---|
| Identity and authority | The operator links workstation digests to local accounts. Mail and shared chat have separate 24-hour grants. A workstation key authenticates each takeover. Local OMP shares the client OS trust boundary. Hosted OMP runs under the service user with tools disabled and no OS sandbox. | Two people authenticate separately through the test identity provider. Link each human by stable issuer and subject and give each agent a separate workload identity. Show explicit grants and their expiry, denial on a third account, and enforcement of revocation on active clients. Delivering a peer message grants no access to its sender's files, tools or credentials. |
| Herdr session handoff | Hosted text conversations have one writer device. A guest can resume between turns. Unit tests cover concurrent claims, expiry and mid-turn revocation. A Herdr pane can display the transcript. Live PTY transfer remains open. | A delegates one session to B, who authenticates before takeover. Exercise concurrent takeovers, a disconnect and revocation. Only the current controller can send input. An in-flight turn keeps its original sponsor. Check that no alternate attachment path bypasses the grant. |
| Usage allocation | Hosted turns pin sponsor and model before dispatch. The local usage report separates reported token counts, missing counts and uncertain attempts. A single host configuration funds all shared turns. | Bind each turn to an authorized person and funding source before dispatch. Reconcile one shared key across a handoff against provider usage, including retries and uncertain attempts. Repeat for individual keys. For subscription seats, document which units the provider exposes and distinguish internal allocation from measured charges. |
| Storage and recovery | SQLite holds routing data, receipts and hosted chat text. Relay holds mail. A separate private directory holds OMP history and service configuration. There is no demonstrated coordinated backup or clean-host recovery. | Restore an off-host backup of all stores to an empty host. Compare all acknowledged messages, links and sponsors. Verify that restoring a snapshot taken before revocation cannot reactivate the revoked credential. Measure recovery time and potential data loss against agreed objectives. |
| Capacity and operations | The board walks the full history, opens a Relay workspace per thread, and returns all messages. A registry-wide SQLite write lock covers delivery. The initial deployment depends on a logged-in workstation. | Agree on users, burst traffic, retained history and latency objectives. Exercise concurrent users, long histories and slow storage. Measure tail latency, memory and errors. Demonstrate bounded reads, alerts, certificate rotation and recovery on the intended deployment. |
| Audit and release | The event log shares the mutable registry. The historical two-workstation run predates a versioned build. | Run a repeatable build in CI. Review dependency provenance, retention and access. Record attributable grants, controller changes and funding decisions in a separately protected audit trail. Prove an operator can reconstruct a disputed handoff or charge and roll back a release without losing records. |

**First production milestone.** Deliver human and workload identity in a personal test tenant, keeping Herdr and OMP as the clients. Two independent people must demonstrate an authorized mailbox exchange, a denied cross-account action and offboarding. The subsequent handoff milestone requires fresh authentication and reconciliation of a shared-key turn across a controller change. Corporate SSO, billing credentials and rollout require the organization's owners.
