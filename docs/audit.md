# Verify the event log

[All guides](README.md) · [Host setup](../HOSTING.md) · [Restore checks](#check-a-restored-registry-before-serving) · [Export events](#export-a-page)

Run these commands on the host with `state` set to the registry directory. Each action and its event digest commit in the same SQLite transaction. The version 4 migration computes an initial chain from the existing events. Review that history before trusting your first checkpoint. The migration cannot establish what happened before the upgrade.

## Keep a checkpoint

```sh
umask 077
./medina host --state "$state" audit-verify
anchor=$(mktemp "$HOME/medina-checkpoint.XXXXXXXX")
./medina host --state "$state" audit-checkpoint > "$anchor" &&
  ./medina host --state "$state" audit-verify --against "$anchor"
```

A checkpoint contains a format version, the last event sequence and its SHA-256 digest. Save successful checkpoints in an independently protected location outside the host and its backups. Associate each checkpoint with its registry and capture time. Keep the prior checkpoint until you have compared the current history to it.

After a restore or before accepting a fresh checkpoint, set `anchor` to a trusted earlier file and run the following.

```sh
./medina host --state "$state" audit-verify --against "$anchor"
```

Verification scans the full event history in one read transaction. It allows new events after the saved sequence. A gap, changed digest, changed event, missing event or conflict with the checkpoint returns a nonzero exit status. On failure, preserve the registry and the trusted checkpoint, investigate the change and reconcile grants and revocations before serving the restored state. A long verification scan may delay writers.

## Check a restored registry before serving

Pass `--audit-anchor "$anchor"` to `host serve` to verify all recorded events against a checkpoint before starting HTTPS. Use an independently stored anchor captured **after** the last relevant revocation. A missing file, malformed checkpoint, broken chain or history older than the checkpoint blocks startup. This does not verify the live access tables against the events. Reconcile keys and grants separately. Add `--require-oidc` to refuse a key-only registry.

## Export a page

```sh
./medina host --state "$state" audit-export --after 0 --limit 100
```

The command prints up to 100 JSON lines by default. Limits range from 1 to 1,000. Supply the last successfully retained `seq` as the next exclusive cursor. An empty result means the cursor has caught up. Treat a nonzero exit as a failed page. Each page checks its events against the previous stored digest before printing anything. For continuity across pages, compare the next page’s first `previous` to your retained last `digest`. Run full verification against a trusted checkpoint to check earlier history.

The export includes UTC time, actor, device ID when recorded, action, address, subject, request ID, sequence, session hash and chain digests. It omits raw session labels, message and prompt bodies, provider keys and bearer credentials. The original `audit` command still prints raw metadata including session labels. Protect both forms. Actor and device IDs can identify people, and a short predictable label can be guessed from its hash.

Each row starts with the previous event digest. The first uses the SHA-256 hex digest of the ASCII string `MedinaStation/events/v1`. The session hash covers the exact UTF-8 label, or is null if there was no session. To reproduce the row digest, remove `digest`, keep `previous`, and compute `hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()` in Python.

## Limits

The host stores the hash chain in the same database as the events. A person with write access can replace both or restore an older copy. An independent checkpoint lets an operator detect a rewritten or shortened prefix through its saved sequence. Later changes remain unprotected until the next checkpoint. This mechanism checks recorded event metadata only. It cannot establish that all actions were logged, authenticate an operator, verify transcript contents or prove that the host itself is trustworthy.
