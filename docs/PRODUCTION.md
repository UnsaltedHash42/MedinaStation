# MedinaStation release decision

[All guides](README.md) · [Run the tests](testing.md) · [Try with two people](knowledge.md#verify-with-two-people) · [Rollout checks](#decisions-before-company-use)

**1.0.0rc1 is ready for a private trial with synthetic data.** The release scope is mail, questions about approved references and handoff of a hosted text conversation. Live terminal transfer is outside this release. Sponsors identify responsibility for a turn. The host’s provider configuration determines who pays.

| Decision | What to verify |
|---|---|
| Public source preview | Merge the reviewed candidate after the [core workflow](../.github/workflows/qa.yml) passes. Check a fresh clone, license and [reporting guidance](SECURITY.md). Keep the service private. |
| Stable 1.0 for trusted teams | Run the [pilot](pilot.md) on independent workstations. Require both directions to succeed without sharing profiles, all five receipts to match their sponsors, private questions to stay out of delegate views and revoked access to fail. Fix and repeat any failed step. |
| Company deployment | Hold until the [operational checks](#decisions-before-company-use) pass in the intended environment. |

## Release candidate checks

`make -C app proof-five` exercises five synthetic profiles against one host. All five reuse the same retry key. The test requires five distinct threads, one pending request per recipient, a linked answer for each sender and denial when reading another owner’s mailbox. This checks concurrency on one machine. It does not establish capacity for larger deployments.

`make -C app proof-https` also shuts down the host, restores the registry and Relay files to a new path and compares both owners’ receipts. A checkpoint taken after revocation rejects the older backup. The restored service denies the former delegate. This test excludes provider history and off-host recovery.

## Evidence from the MVP

`make -C app proof-notify` checks live mail and private question alerts, restart, catch-up and delegate revocation. A real OMP client stayed idle when mail arrived. Its next prompted turn sent the count or latest thread ID to a scripted provider without sending the message body. In `make -C app proof-vm`, a listener in a macOS guest saw a request from the host Mac before the first fallback poll. The guest accepted the request and replied. One person ran both sides.

The single host allows [16 live subscriptions](HOSTING.md#live-notifications). In a local check, 16 listeners for one mailbox received the signal and an extra client could still read the count over HTTPS. Measure connection limits and delivery times with your intended mix of users and sessions before expanding the trial.

`make -C app proof-knowledge` exercises a synthetic Markdown wiki, HTTPS and OMP on one machine. It checks the five tools offered to the model, a queued consultation across restart, approval before release, a mailbox delegate denial, separate sponsors, withdrawal and a fresh hosted model context.

`make -C app proof-vm` also passed these checks with Sam's workstation and wiki in a disposable macOS guest. The owners exchanged private questions in both directions. The guest observed Alex's receiver start and disconnect. The trial also checked pausing and resuming private delivery. One operator controlled both accounts. The [independent two-workstation knowledge trial](knowledge.md#verify-with-two-people) remains open.

Before using a real wiki, verify the whole station may read each publication and agree who withdraws outdated material. The bridge checks a local checkout on demand. Wiki permission changes do not propagate automatically.

`make -C app proof-https` uses three synthetic accounts and four credentials on one machine. It exercises restart, revocation, transfer and rejection of the previous writer. `make -C app proof-team` sends mail through Herdr and OMP over HTTPS with a deterministic model. The earlier Mac and VM trial used two enrolled accounts under one operator, verified a boot ID change and checked both messages and an explicit handoff. A trial with independent people remains open.

`make -C app proof-vm` ran the two-way mailbox test and [shared chat handoff](shared-sessions.md) over a host-only network. Sam’s key originated in a disposable macOS guest. Alex used the host Mac. The same OMP session continued after an HTTPS service restart. The scripted model saw all prior turns in order. Alex, Sam and Alex sponsored three turns, with three matching provider requests despite a retry. The old writer, a second device and a mailbox-only delegate were denied. This measures synthetic usage under one operator.

## Identity and usage trial

`make -C app proof-enterprise` uses a synthetic HTTPS issuer and scripted browser redirects. It verifies a wrong subject denial, successful logins for two accounts, a service restart, fresh takeover, limits at both user and project level, suspension, logout and verification against a saved checkpoint. The model receives two calls despite a retry and several denied attempts. `make -C app proof-vm` repeats this with Sam’s Python client, browser callback and login ticket in a separate macOS guest. Neither trial establishes actual MFA, independent human participation or paid provider charges.

Before company use, repeat this trial on separate workstations under two real test identities with a third uninvited identity. Check the issuer logs for fresh authentication and the required MFA policy at each takeover. Verify suspension during a running turn. Collect the model provider usage record, station report and an independent audit checkpoint for the same time range. Compare actual funding to the recorded sponsor for every turn and record every unknown or disputed entry. Run the restore test below with a checkpoint captured after revocation.

## Evidence from the original pilot

One operator ran two workstations and used two enrolled agent credentials. Two independently addressed threads contain the expected synthetic values, linked replies and accepting owners. The operator recorded the guest shutdown and restart. The historical verifier encoded that reboot narrative as a constant and chose threads by reviewer address. That method can select an old success after repeated trials.

For repeat runs, record the build and both request receipts as the agents send. Give each workstation a unique challenge for that run. Capture each agent’s authenticated board with `./medina remote --json team`. Save the two results privately as `writer-board.json` and `reviewer-board.json`. The files contain mail. Check only those exact receipts.

```sh
python3 app/tests/hosted_exchange.py writer-board.json reviewer-board.json writer-request-uuid reviewer-request-uuid
```

This checks agreement, direction, sponsorship and reply links. Check answer values against the independent challenges. Capture the operating system's boot identifier on the guest before and after a restart to establish an actual reboot. Archive these artifacts with the build identifier, time and human subjects in the approved environment. Keep test mail synthetic.

## Decisions before company use

| Release gate | Current evidence or gap | Required acceptance |
|---|---|---|
| Identity and authority | The operator links workstation digests to local accounts. Mail and shared chat have separate 24-hour grants. In OIDC mode the enrolled device needs an active login and a new, single-use check for each takeover. In key-only mode the workstation key suffices. Local OMP shares the client OS trust boundary. Hosted OMP runs under the service user with tools disabled and no OS sandbox. | Two people authenticate separately through the test identity provider. Link each human by stable issuer and subject and give each agent a separate workload identity. Show explicit grants and their expiry, denial on a third account, and enforcement of revocation on active clients. Delivering a peer message grants no access to its sender's files, tools or credentials. |
| Herdr session handoff | Hosted text conversations have one writer device. A guest can resume between turns. Unit tests cover concurrent claims, expiry and mid-turn revocation. A Herdr pane can display the transcript. Live PTY transfer remains open. | A delegates one session to B, who authenticates before takeover. Exercise concurrent takeovers, a disconnect and revocation. Only the current controller can send input. An in-flight turn keeps its original sponsor. Check that no alternate attachment path bypasses the grant. |
| Usage allocation | Hosted turns pin sponsor and model before dispatch. The local usage report separates reported token counts, missing counts and uncertain attempts. Operators can pause new turns, cap daily turns or set a measured token threshold by person and project. One host configuration funds all shared turns. | Bind each turn to an authorized person and funding source before dispatch. Reconcile one shared key across a handoff against provider usage, including retries and uncertain attempts. Repeat for individual keys. For subscription seats, document which units the provider exposes and distinguish internal allocation from measured charges. |
| Storage and recovery | SQLite holds routing data, receipts and hosted chat text. Relay holds mail. A separate private directory holds OMP history and service configuration. Startup can require an independent checkpoint. The test rejects event history rolled back before a known suspension. Coordinated backup and clean-host recovery remain open. | Restore an off-host backup of all stores to an empty host. Compare all acknowledged messages, links and sponsors. Verify that restoring a snapshot taken before revocation cannot reactivate the revoked credential. Measure recovery time and potential data loss against agreed objectives. |
| Capacity and operations | The personal desk returns up to 100 metadata rows at a time. The full board still walks history and opens each Relay workspace. A registry-wide SQLite write lock covers delivery. The initial deployment depends on a logged-in workstation. | Agree on users, burst traffic, retained history and latency objectives. Exercise concurrent users, long histories and slow storage. Measure tail latency, memory and errors. Demonstrate bounded reads, alerts, certificate rotation and recovery on the intended deployment. |
| Audit and release | The event chain shares the mutable registry. Verification detects changes through the latest independently held checkpoint. Host-only administrative actions lack individual operator attribution. | Run a repeatable build in CI. Review dependency provenance, retention and access. Record attributable grants, controller changes and funding decisions in a separately protected audit trail. Prove an operator can reconstruct a disputed handoff or charge and roll back a release without losing records. |

**First production milestone.** Deliver human and workload identity in a personal test tenant, keeping Herdr and OMP as the clients. Two independent people must demonstrate an authorized mailbox exchange, a denied cross-account action and offboarding. Then verify fresh takeover under that tenant and reconcile a shared-key turn across a controller change. Corporate SSO, billing credentials and rollout require the organization's owners.
