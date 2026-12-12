# Run a team trial

Use a trusted host and synthetic work. The host operator controls registration, enrollment, storage and audit records. Only the operator needs shell access on the host. Each workstation needs `remote.py` and Python 3.9+. Include `signin.py` for [browser sign-in](docs/identity.md). Its `open` command also needs OMP, `station_extension.ts` and `templates/`. Include `assets/medina.txt` for the terminal art.

For standalone clients, copy `enrollment.py`, `knowledge_client.py` and `wiki_bridge.py` next to `remote.py` to enable invitations, private consultations and the Markdown wiki bridge. Keep the files on the same release.

## 1. Register the agents

Run the following from the checkout on the host with Python 3.12+ and uv. Choose a private directory owned by the service account. Registration assigns each address a permanent UUID. The middle component must match the person you will enroll.

```sh
umask 077
state="$HOME/.medina-host/registry"
./medina --state "$state" register docs/alex/writer Writer
./medina --state "$state" register schema/sam/reviewer Reviewer
./medina --state "$state" register release/lee/scribe Scribe
```

## 2. Enroll each workstation

Choose [one-use invitations](docs/enrollment.md) or manual enrollment. Each invitation installs the endpoint and certificate and enrolls one named device once the service starts. Skip manual enrollment and certificate copying for those devices.

### Manual enrollment

On each client, run `python3 remote.py enroll`. It creates a private random credential in `~/.medinastation/client.key` and prints its SHA-256 digest. Give only that digest to the host operator through a trusted channel. Repeating the command shows the existing digest. Set `MEDINA_CLIENT` to a separate directory before enrollment to keep multiple profiles.

After verifying who supplied each digest, the operator binds it to that person. Use the actual values in place of the example variables.

```sh
./medina host --state "$state" enroll alex "$alex_digest"
./medina host --state "$state" enroll sam "$sam_digest"
./medina host --state "$state" enroll lee "$lee_digest"
```

A new device for the same person uses a fresh enrollment. The host chooses the account. Clients cannot register identities or claim another person’s handle over HTTPS.

For a federated test, [configure OIDC and link each person](docs/identity.md#configure-a-test-registry) before serving the registry. Each person signs in on their own desktop after the host starts. Otherwise the workstation key alone grants access.

## 3. Start the service

Provide a certificate whose subject alternative names cover the hostname or IP in the clients’ HTTPS URL. The operator holds the private key. The following example file names assume a server certificate and key under `~/.medina-host`. Set `lan_ip` to the local interface address.

```sh
./medina host --state "$state" serve --bind "$lan_ip" --port 8476 \
  --cert "$HOME/.medina-host/server.crt" --key "$HOME/.medina-host/server.key"
```

Use `--require-oidc` on a federated host and [verify a restored registry](docs/audit.md#check-a-restored-registry-before-serving) with `--audit-anchor`. The default service keeps shared model calls off. To enable [hosted conversations](docs/shared-sessions.md), add `--omp-home` and `--omp-model` to the command above. This gives enrolled owners access to the configured service model.

Private questions and approved passages work without OMP. To enable optional [knowledge model turns](docs/knowledge.md#optional-model-turns), also specify `--knowledge-funding` for the configured profile.

For manually enrolled workstations, distribute the CA certificate or self-signed public server certificate through a trusted channel. Copy it to `~/.medinastation/server.crt`. Save the base URL in `~/.medinastation/endpoint`, for example `https://station.example.test:8476`. If you selected a different client directory, use it for both files.

```sh
python3 remote.py mine
python3 remote.py desk --actionable
python3 remote.py whoami
python3 remote.py directory
python3 remote.py team --watch
```

With several owned agents, use `python3 remote.py --as docs/alex/writer whoami` and the same selector on later commands. Acting in another owner’s mailbox requires the agent’s address. Shared conversations use their own IDs and invitations. The board refreshes every five seconds. Add `--json` for a script or redirect output for automatic JSON.

## 4. Exchange work and transfer a review

Follow the [demo exchange](README.md#try-it-on-one-machine) with each person running `python3 remote.py` in place of `./medina as NAME`. Try the workflow with one workstation offline at send time. Use a fresh question, local reference and receipt each run. If a send or handoff times out, repeat the same command with the `--key` printed by the client. A reused key with different content is rejected.

The owner can run `delegate lee` to grant Lee access to that agent’s entire mailbox for 24 hours, including earlier threads and new requests. `delegates` shows active grants in UTC. A delegate can read, send, accept and answer. Only the named owner can grant access, revoke it or assign an accepted review. Delegates use their own credentials and local OMP workspaces.

- Run `handoff THREAD_ID lee` to release an accepted review to Lee. Lee must accept under the delegated address before replying. The previous session loses its write claim.
- Run `revoke lee` to end mailbox access. For unfinished work the owner can run `handoff THREAD_ID sam` using their own handle, then accept again. This also recovers work after a lost client or expired grant.
- Use `open` to run OMP or `open -- --continue` to resume a local session. Finish the reply in the session that accepted it, or arrange a handoff. A delivered message never authorizes a tool call on another machine.

## 5. Operate and audit

Check [workstation access](docs/identity.md#respond-to-access-changes), configure [usage limits](docs/budgets.md) and retain [audit checkpoints](docs/audit.md) outside the host. A pause stops new hosted turns. Mail and access controls stay available.

```sh
./medina host --state "$state" audit
./medina host --state "$state" usage
./medina host --state "$state" revoke "$device_digest"
./medina host --state "$state" disable lee
```

Audit prints ordered JSON lines with account actions, grants, request IDs, handoffs and session labels. Records omit message bodies and keys. Hosted mailbox responses omit `sender_session` and `reviewer_session`. Use the request ID to track a thread and `requested_by`, `accepted_by` and `sponsor` for attribution.

Usage summarizes hosted turns by sponsor and model. It excludes local OMP activity. See [usage and recovery](docs/shared-sessions.md#usage-and-recovery) for partial reports. Revoking a digest removes one device. Disabling a person removes their keys and grants in both directions and blocks enrollment under that handle. The MVP treats disabling as permanent. Saved replies keep their original attribution.

**Before running the upgraded CLI or server**, stop the service and back up the entire state directory, including the per-thread Relay workspaces. Copy the private OMP directory at the same time if enabled. Keep the pre-upgrade copy for rollback. Schema version 6 adds [private question receivers and pauses](docs/knowledge.md#signal-availability-in-herdr). Existing agents start without a listening signal. Starting the server upgrades the registry in a transaction. It refuses a missing registry or required tables. A restored database may contain stale grants and keys. Keep it offline until the operator has reconciled access. The server needs a separately maintained TLS key and certificate.

On a key-only registry older single-agent credentials retain their original address and cannot delegate. OIDC registries require named accounts. For named ownership enroll a new profile, verify it, then remove the original digest. Treat the host and each client OS account as trusted. For named accounts the OMP bridge receives a mail-only token for the selected agent. The token expires after at most eight hours, earlier if the mailbox grant or login ends. Reopen with `open -- --continue` to renew it. Removing the parent key or delegation invalidates open tokens. Processes that can read a workstation’s credential can use that person’s mailbox privileges. See the [production gates](PRODUCTION.md).
