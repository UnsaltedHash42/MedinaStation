# Verify a MedinaStation build

[All guides](README.md) · [Release criteria](PRODUCTION.md) · [Visual walkthrough](quickstart.html)

Run commands from the checkout on a Unix workstation with Python 3.12+, [uv](https://docs.astral.sh/uv/) and Make. The first run installs the locked project dependencies. Use synthetic accounts and scripted providers for these tests.

## Pick a check

For a quick install check, run `./medina doctor`. It needs no profile or model. Use `./medina doctor --json` for a summary with the build, Python version, OS, optional tool availability and checks completed.

```sh
make -C app test
```

This covers registration, access, receipts, retries, expiry, migrations, usage, CLI output and the wiki bridge. Two tests need OMP and skip when it is absent.

With OpenSSL, run `make -C app check-core` for the unit tests plus HTTPS, five-account delivery and CLI notifications. The [QA workflow](../.github/workflows/qa.yml) runs this set and the install check on Ubuntu and macOS with Python 3.12 and 3.14.

For **all nine integration targets** plus the unit tests, install OpenSSL, OMP and Herdr Core (`hc`), then run the following.

```sh
make -C app check
```

A successful run exits with status 0. Each suite prints `OK` or a final `PASS` message. To isolate a failure, run just that target.

| Target | What to check | Extra tools |
|---|---|---|
| `make -C app proof-https` | Two-way mail over HTTPS, restart, handoff, offboarding and a cold restore after revocation | OpenSSL |
| `make -C app proof-five` | Five concurrent senders, retry isolation, live delivery, answers, sponsorship and denials | OpenSSL |
| `make -C app proof-notify` | Live requests, replies, private receipts, offline catch-up, revocation and an idle OMP session that waits for a prompt | OpenSSL, OMP |
| `make -C app proof-knowledge` | Wiki review, scoped OMP tools, receiver status, two-way private questions, approvals, sponsorship and withdrawal | OpenSSL, OMP |
| `make -C app proof-session` | Same hosted conversation after restart, one writer, retry, transfer, revocation and attribution | OpenSSL, OMP |
| `make -C app proof-enterprise` | Synthetic OIDC sign-in, fresh takeover, usage limits, suspension and checkpoint | OpenSSL, OMP |
| `make -C app proof` | Local mailbox exchange through two OMP processes | OMP |
| `make -C app proof-herdr` | Local exchange inside Herdr panes | OMP, `hc` |
| `make -C app proof-team` | Two Herdr and OMP clients using the HTTPS host | OpenSSL, OMP, `hc` |

## Move one client into a VM

`make -C app proof-vm` runs separately. Read the [guest setup](shared-sessions.md#repeat-on-two-workstations) first. Use a disposable Tart guest on a host-only network. The suite covers mail, live notifications, handoff, sign-in, knowledge review, two-way private questions and receiver disconnects.

One operator controls both test identities. Before a wider pilot, run the [team trial](pilot.md) with independent accounts and workstations. Check the [release criteria](PRODUCTION.md) for real sign-in and provider reconciliation.

## Other local tools

The original `./medina init` and `./medina open ADDRESS` commands use a development registry. `./app/open-peer` is a separate live-peer experiment. For the documented three-account demo, use [`./medina demo`](../README.md#try-it-on-one-machine).
