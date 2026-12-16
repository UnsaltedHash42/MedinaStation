# Workstation sign-in and session takeover

[All guides](README.md) · [Set up OIDC](#configure-a-test-registry) · [Revoke access](#respond-to-access-changes) · [Join a station](enrollment.md#recipient)

A new registry uses named workstation keys by default. An operator can require OpenID Connect (OIDC) for the entire registry. This keeps each person's login separate from the model provider account that pays for shared chat.

Run `make -C app proof-enterprise` for an isolated rehearsal. It uses real HTTPS, a local test issuer, a scripted browser and OMP with a scripted model. No company tenant, provider account or browser profile is needed.

## What the host checks

```mermaid
sequenceDiagram
    participant C as Workstation
    participant H as MedinaStation
    participant B as System browser
    participant I as OIDC issuer
    C->>H: Enrolled device requests sign-in
    H-->>C: One-time nonce and public client settings
    C->>B: Open authorization URL with state and PKCE challenge
    B->>I: Request fresh sign-in
    I-->>C: Browser redirects code and state to workstation loopback
    C->>H: Submit code, nonce and verifier over TLS
    H->>I: Exchange code and fetch signing keys
    I-->>H: Signed ID token and public keys
    H->>H: Check signature, issuer, subject, audience, time and nonce
    H-->>C: Short-lived device-bound login ticket
    C->>H: Take the offered session at this revision
    H->>H: Check invitation, consume fresh proof, switch writer atomically
    H-->>C: Updated conversation
```

The link is the exact issuer and `sub` pair. Display names and email addresses play no part. The station also requires the workstation key for each human request. A ticket lasts up to one hour, ending earlier if the ID token expires. The host keeps a digest of the ticket. It discards provider tokens after validation.

A successful login, including sign-in for takeover, replaces the ticket and invalidates OMP mail and knowledge tokens on that workstation. Reopen OMP with `open` or `open --knowledge` to obtain a fresh token. Failed sign-ins and sign-ins from another device leave existing tokens unchanged. Tokens expire by the earliest of eight hours, the parent login and any applicable mailbox grant.

A normal login allows an authorized person to read a shared transcript. Each `session take` launches a fresh browser sign-in. A successful check permits a single takeover of that session at that revision from that device within 90 seconds. A competing takeover or control change invalidates the request. An expired or refused request leaves the writer unchanged. A fresh sign-in request does not establish which factors were used. Require and test MFA in the identity provider's own app policy.

## Configure a test registry

1. Use a **separate test registry** with synthetic profiles. Follow [host enrollment](HOSTING.md#2-enroll-each-workstation). Stop any older server before upgrading. Back up the registry, Relay workspaces and any OMP home together. The configuration below takes effect on all enrolled workstations at once. Existing logins, pending sign-ins and OMP mail tokens become invalid. Legacy agent keys cannot use an OIDC registry.
2. Create a native public application in an approved test tenant with Authorization Code and S256 PKCE. Register an exact redirect such as `http://127.0.0.1:43177/callback`. Use a free port above 1023 on each workstation. A remote shell without a local browser cannot receive this callback.
3. Copy the exact issuer, authorization endpoint, token endpoint and JWKS URI from the provider's discovery metadata. Use a single HTTPS origin. This implementation accepts a public client with no client secret, a single audience, RS256 signing keys and an ID token that includes `auth_time`. Keep the app assignment limited to testers. The first configuration fixes the issuer and client ID for this registry. Use a new test registry to change either one.

The operator saves the following shape as `oidc.json`. These are example endpoints. Replace them with the tenant’s values.

```json
{
  "issuer": "https://issuer.example.test/oauth2/default",
  "client_id": "example-native-client",
  "authorization_endpoint": "https://issuer.example.test/oauth2/default/v1/authorize",
  "token_endpoint": "https://issuer.example.test/oauth2/default/v1/token",
  "jwks_uri": "https://issuer.example.test/oauth2/default/v1/keys",
  "redirect_uri": "http://127.0.0.1:43177/callback"
}
```

On the host, use the exact subjects independently confirmed for this client. Each subject and each local handle can be linked once. A mistake requires recovery of the preconfiguration snapshot or a fresh test registry. Review the mapping before linking.

```sh
./medina host --state "$state" identity status
./medina host --state "$state" identity configure oidc.json
./medina host --state "$state" identity link alex "$alex_subject"
./medina host --state "$state" identity link sam "$sam_subject"
./medina host --state "$state" identity status
```

Copy `app/remote.py` and `app/signin.py` together to each enrolled workstation. Keep the station certificate and credential directory private. Start the HTTPS server as described in [hosting](HOSTING.md#3-start-the-service). Append `--require-oidc` to refuse a registry that lacks browser sign-in. Use [a trusted checkpoint](audit.md#check-a-restored-registry-before-serving) when restoring a registry. On each workstation, run these commands in the directory containing `remote.py`.

```sh
python3 remote.py login
python3 remote.py whoami
python3 remote.py desk --actionable
```

To take a session, run `python3 remote.py session take SESSION_ID`. The station requests a fresh sign-in automatically. Use `python3 remote.py logout` to end that device's station login and agent tokens. This does not clear the browser's identity-provider cookies. If the station is offline, the client deletes its local ticket but cannot confirm server logout.

## Respond to access changes

Run these commands on the host. `identity status` shows device UUIDs, linked and suspended accounts, ticket expiry in UTC and the combined count of mail and knowledge tokens under `active_mail_tokens`. It omits the raw credentials and provider subject.

On an OIDC station, only active, linked accounts can receive new mailbox delegations, review handoffs and session offers. You can still revoke a grant while its recipient is suspended.

| Command after `./medina host --state "$state"` | Effect |
|---|---|
| `identity signout sam` | End station logins, pending sign-ins and OMP agent tokens across Sam's devices. Sam may sign in again. |
| `identity suspend sam` | End those logins, cancel pending workstation invitations and block new enrollment and sign-in. This preserves assignments and grants, including grants Sam gave others. |
| `identity resume sam` | Allow the same linked subject to sign in again. Prior tickets stay invalid. |
| `identity revoke-device DEVICE_UUID` | Remove one workstation and its tickets, agent tokens and writer claims. Other workstations stay enrolled. |
| `disable sam` | Permanently offboard the account, including keys and delegated access. Historical attribution remains. |

The station does not poll the provider for changes to app assignments. Use station suspension or offboarding when access must end before login expiry. A submitted model call can still finish under its original sponsor. Use [budget pause](budgets.md) to stop new requests during an incident.

## Validation references

The sign-in flow follows [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html#IDTokenValidation) and the [native app loopback redirect guidance](https://www.rfc-editor.org/rfc/rfc8252.html#section-7.3). For a personal Okta test tenant, compare the app configuration with [Okta's Authorization Code with PKCE guide](https://developer.okta.com/docs/guides/implement-grant-type/authcodepkce/main/). The automated proof exercises a local issuer. A real tenant and two independent human users remain release requirements.
