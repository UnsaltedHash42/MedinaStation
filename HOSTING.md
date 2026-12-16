# Run a team trial

[Guide index](docs/README.md) · [I received an invitation](docs/enrollment.md#recipient) · [Upgrade an existing host](#backup-and-upgrade)

Alex and Sam exchange a review from separate workstations. Lee can join for a handoff. Use synthetic work on a private network. No model account required. For an acceptance test, follow the [team trial](docs/pilot.md).

| Where | What you need |
|---|---|
| Host | A trusted Unix account, this checkout, Python 3.12+, uv and a private IPv4 address reachable from both workstations on TCP port 8476 |
| Each workstation | A private OS account and the same checkout with Python 3.12+ and uv, or the [standalone client](docs/enrollment.md#standalone-client) |

Only the operator needs shell access on the host. The operator can read stored mail. Protect each workstation key. By default, that key alone grants the owner’s access.

## 1. Register the agents

**Host** · Run these commands from the checkout in one shell. Choose a fresh private directory and replace `192.0.2.10` with the host’s private IPv4 address. Stop if any command fails.

```sh
umask 077
base="$HOME/.medina-host"
state="$base/registry"
lan_ip=192.0.2.10
endpoint="https://$lan_ip:8476"

./medina --state "$state" register docs/alex/writer Writer
./medina --state "$state" register schema/sam/reviewer Reviewer
./medina --state "$state" register release/lee/scribe Scribe
```

Each command returns a UUID and `project/owner/name` address. For `docs/alex/writer`, invite `alex`. Skip Lee for a two-person trial.

### Prepare HTTPS

For a short trial, use OpenSSL with `-addext` support to create a seven-day self-signed certificate. If you have a certificate already, skip this block. Keep `server.key` on the host.

```sh
mkdir "$base/tls" &&
  openssl req -x509 -newkey rsa:2048 -nodes -days 7 \
    -subj "/CN=$lan_ip" -addext "subjectAltName=IP:$lan_ip" \
    -keyout "$base/tls/server.key" -out "$base/tls/server.crt"
trust="$base/tls/server.crt"
```

With existing TLS files, set `trust` to one public PEM certificate for the CA or self-signed server and use your own paths in step 3. Match `endpoint` to the certificate’s IP or DNS name. Omit the trailing slash. Keep `lan_ip` for binding.

## 2. Enroll each workstation

**Host** · Issue at least one invitation **before the first start**. This prepares the registry for hosted access. The recipient connects after step 3.

```sh
person=alex
./medina host --state "$state" invite "$person" \
  --endpoint "$endpoint" --cert "$trust" --out "$base/$person.invite"
```

Check the printed person and expiry. Repeat the block with `person=sam` and optionally `person=lee`. Each file works once for **ten minutes**. Wait for startup before delivery. [Reissue with a new filename](docs/enrollment.md#host-operator) if one expires. If private transfer is unavailable, use [manual enrollment](#manual-enrollment).

**Optional browser sign-in** · For an OpenID Connect (OIDC) trial, [configure the test registry and link each account](docs/identity.md#configure-a-test-registry) after issuing invitations and before serving. Add `--require-oidc` to the next command. Otherwise the workstation key alone grants access.

## 3. Start the service

**Host** · Leave this process running. Ctrl-C stops it.

```sh
./medina host --state "$state" serve --bind "$lan_ip" --port 8476 \
  --cert "$base/tls/server.crt" --key "$base/tls/server.key"
```

Once the server starts, deliver each file privately to the intended person. **Anyone with a valid file can enroll as that person.** Keep it out of chat, agent prompts, wikis and source control.

**Each workstation** · Follow [Connect a workstation](docs/enrollment.md#recipient). Verify that `./medina remote mine` shows your own address with `owner`. Once both people enroll, run `./medina remote directory` and look for both addresses.

### Live notifications

Run one station process. Workstations connect **outbound** to the same host and port for `/v1/call` (HTTPS) and `/v1/notify` (WSS). No workstation needs an inbound mail port or a route to a teammate’s laptop. The host stores mail before it signals subscribed clients. The [client fetches the details](docs/flows.md#4-live-mail-notifications) over HTTPS.

The pilot allows 16 live subscriptions within the host’s 32-connection limit. Each OMP mail session, `listen` pane and `consult listen` pane uses one subscription. The host rechecks access before each signal and every four seconds while idle. If the live slots fill up or the network blocks WebSockets, [listeners fall back](docs/mail.md#listen-for-mail) to HTTPS checks every 20 seconds. Update the host first so these calls are available.

### Hosted models

**Optional model access** · Mail, manual private answers and approved excerpts work with the command above. To enable [hosted conversations](docs/shared-sessions.md#enable-hosted-chat), add `--omp-home` and `--omp-model`. Every enrolled owner can then use the service model. [Knowledge model turns](docs/knowledge.md#optional-model-turns) also require `--knowledge-funding`.

## 4. Exchange work and transfer a review

Follow the [mail and delegation walkthrough](docs/mail.md). Use `./medina remote` on each person's own workstation in place of `./medina as NAME`.

1. Alex sends a fresh question while Sam’s client is offline. Save the thread ID.
2. Sam opens the inbox, accepts and replies. Alex checks the answer under the same ID.
3. For a handoff, start a new review. Sam accepts, delegates to Lee and hands off that thread. Lee accepts under Sam's address and replies. Sam then revokes Lee's grant.

**Delegation opens the whole mailbox for 24 hours**, including older threads. Use a [private consultation](docs/knowledge.md) to keep a question about a published note out of delegates’ inboxes. A whole conversation requires a separate [session offer](docs/shared-sessions.md).

## 5. Operate and audit

**Host** · From a second shell in the checkout, check enrolled devices, events and usage.

```sh
state="$HOME/.medina-host/registry"
./medina host --state "$state" identity status
./medina host --state "$state" audit-verify
./medina host --state "$state" usage
```

- Match each device UUID to the recipient’s enrollment result. See [access changes](docs/identity.md#respond-to-access-changes) to remove a device or suspend an account. `revoke DIGEST` removes one credential. `disable PERSON` permanently blocks that account and removes its keys and grants in both directions.
- Keep [audit checkpoints](docs/audit.md) outside the host. The raw `audit` command includes session labels. Hosted mail omits `sender_session` and `reviewer_session`. Trace the thread ID, `requested_by`, `accepted_by` and `sponsor`.
- `usage` reports hosted turns by sponsor and model. An empty result is normal for mail alone. Local OMP activity stays outside this report. See [usage limits](docs/budgets.md) and [partial reports](docs/shared-sessions.md#usage-and-recovery).

### Backup and upgrade

**Before running a newer CLI or server**, stop the service. Back up the registry, its Relay workspaces and any private OMP directory together for rollback. Protect TLS files separately.

The server upgrades the registry in a transaction. Schema 6 adds [opt-in receivers](docs/knowledge.md#signal-availability-in-herdr). Existing agents start without a listening signal. On restore, reconcile keys and grants offline and [verify an independent checkpoint](docs/audit.md#check-a-restored-registry-before-serving) with `--audit-anchor` before reopening access. See the [release criteria](PRODUCTION.md) before expanding the trial.

### Manual enrollment

Skip the invitation for this device.

1. **Workstation** · Choose a fresh profile with `export MEDINA_CLIENT="$HOME/.medina-team"`. Run `./medina remote enroll` and give the operator only the printed SHA-256 digest through a trusted channel. Keep `client.key` private.
2. **Host** · Verify the sender and digest independently. For Alex, set `alex_digest` to that value and run `./medina host --state "$state" enroll alex "$alex_digest"`. Give Alex the exact HTTPS origin and public trust certificate through a trusted channel. Follow the OIDC and startup steps above.
3. **Workstation** · Save the origin alone in `$MEDINA_CLIENT/endpoint` and the public PEM certificate in `$MEDINA_CLIENT/server.crt`. Keep the same profile setting in each shell. Run `./medina remote login` if required, then `./medina remote mine`.

Older single-agent keys work only on key-only hosts and cannot delegate. Move to a named profile on the workstation, verify it, then remove the old digest.
