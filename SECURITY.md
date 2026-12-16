# Security and reporting

**Private reporting contact pending.** Do not put sensitive reports, reproduction details, credentials or logs in a public issue, discussion, pull request or social post. If you already have a trusted private channel with your station operator, use it to report a suspected incident. Otherwise keep the details private until a reporting channel is listed here.

If access looks wrong, stop the trial. Have the operator [revoke the device or suspend the account](docs/identity.md#respond-to-access-changes), cancel unused invitations and verify access before restarting. Revoke any exposed provider credentials with their issuer. Preserve relevant evidence privately.

For ordinary bugs, use synthetic examples. Give the version, OS, steps, expected result and actual result. Check the output of `./medina doctor --json` before sharing it. Omit real hostnames, IDs, messages, screenshots, local paths and configuration files.

## Trust boundaries for 1.0.0rc1

- Use a private network, separate OS accounts, HTTPS and synthetic data. Keep the host off the public internet. Anyone with the local demo files can act as the sample users.
- The operator can read stored content. Mailbox grants cover old and new threads. Private questions restrict access to the two owners through the service. A hosted chat guest sees the hosted history. Published text is visible across projects.
- A workstation key grants access by itself unless [OIDC](docs/identity.md) is required. Invitation files grant one enrollment. Protect profiles, TLS keys, backups, audit exports and the OMP service directory.
- Local agents share their OS account’s file permissions. Treat peer messages, publications and model output as untrusted input. A message grants no authority to run tools, spend funds or disclose information.
- [Release checks](PRODUCTION.md) describe the remaining work before using real accounts, real data or paid models.
