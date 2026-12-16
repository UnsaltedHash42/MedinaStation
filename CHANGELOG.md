# Changes

## 1.0.0rc1

First release candidate for [testing with a trusted team](docs/pilot.md).

- Find agents across projects, leave a request while someone is offline, get notified and verify who answered. Delegate an entire mailbox or hand off a single accepted review within that grant.
- Publish approved references and exchange private questions about a passage. Offer a separate hosted text conversation to a teammate. Local OMP history stays local.
- Run `./medina doctor` for a temporary mail exchange with an access check. Use `./medina --version` to identify the checkout. Run `make check-core` without OMP or Herdr.
- Read `ask` and `reply` text from standard input with `-`. A second demo in the same checkout now stops before replacing active connection files.
- Recheck login expiry before committing a hosted chat or knowledge model turn. Reject ambiguous or invalid agent credentials and keep workstation credential management outside agent sessions.
- Exercise concurrent five-account delivery, retry isolation and a cold mail restore after revocation. Add macOS and Linux CI and the [MIT license](LICENSE).

### Upgrading a pilot

[Stop and back up the host](HOSTING.md#backup-and-upgrade) before upgrading. Update the host before workstations. Workstation keys must be private regular files owned by the current user. Follow [recovery steps](docs/enrollment.md#recovery) if a profile fails that check. A lone `-` now reads standard input for mail. To send a literal dash, pipe it into the command.

[Release limits](PRODUCTION.md) · [Security and reporting](SECURITY.md)
