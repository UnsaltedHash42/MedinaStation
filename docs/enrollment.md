# Connect a workstation with one invitation

Each device gets a fresh key for a named owner. The host issues one invitation per device and the recipient runs one command. This enrolls the MedinaStation client used by the CLI and OMP. It leaves local model accounts and provider keys alone.

## Host operator

Register the person’s agent in the [team trial](../HOSTING.md#1-register-the-agents). Set `state` to that registry. Use the station's actual HTTPS origin and a single public PEM certificate for its CA or self-signed server. Keep the server's private key on the host.

```sh
./medina host --state "$state" invite alex \
  --endpoint https://station.example.test:8476 \
  --cert "$HOME/.medina-host/server.crt" \
  --out "$HOME/.medina-host/alex.invite"
```

The command creates a private file and prints only the owner and expiry in Unix seconds. It also creates the account if needed, so you can issue the first invitation before serving. If the registry requires [OIDC](identity.md), link the account to its identity before redemption. Start the [HTTPS service](../HOSTING.md#3-start-the-service).

Deliver the file directly to the intended person through a trusted, confidential channel. The file carries both the trust certificate and a one-use credential valid for ten minutes. Anyone holding it can enroll one workstation for that account. Keep it out of chat, source control, shared wikis and agent prompts. Never open an invitation from an unverified sender.

Only the newest pending invitation for each person works. To replace one, issue another with a new output filename. To cancel a pending invitation, run `./medina host --state "$state" invite alex --cancel`. Cancellation leaves existing devices alone.

## Recipient

Use a local, private shell outside OMP. Keep the invitation in a file readable only by you, with mode `600`. From the checkout on the new workstation, run

```sh
./medina remote connect "$HOME/alex.invite" --login
```

The default profile is `~/.medinastation`. To keep an existing profile, run `export MEDINA_CLIENT="$HOME/.medina-team"` first and use that setting for subsequent commands. The selected directory must be new. The client verifies HTTPS against the supplied certificate, creates a private local key, and sends only its digest for registration. The host binds the key to the person from the invitation and consumes the invitation in one transaction.

`--login` opens the browser only when OIDC is required. To sign in later, omit the flag and run `./medina remote login` separately. Check the resulting account with `./medina remote mine`. Launch the selected agent with `./medina remote --as docs/alex/writer open` if OMP is installed. Remove the spent invitation from both machines using your normal secret-handling process.

For a standalone Python client, include `enrollment.py` alongside `remote.py` and `signin.py` and use `python3 remote.py connect "$HOME/alex.invite" --login`.

## Recovery

- **Expired, cancelled or used** — confirm who received the file before requesting another. Account suspension cancels pending invitations.
- **Sign-in failed after enrollment** — keep the new profile and retry `./medina remote login`.
- **Profile write failed before sending** — the client removes the files it just created. Fix the storage problem and retry the same invitation while it remains valid.
- **Response lost or invalid** — keep the profile. Try `./medina remote mine`, signing in if required. The operator can inspect `./medina host --state "$state" identity status` and the enrollment event in the audit log. If needed, run `./medina remote enroll` in the same profile to recover its digest for [manual verification and enrollment](../HOSTING.md#2-enroll-each-workstation).
- **Wrong or lost device** — revoke the device UUID from the host with `./medina host --state "$state" identity revoke-device DEVICE_UUID`. Cancel any pending invitation for the person as well.
