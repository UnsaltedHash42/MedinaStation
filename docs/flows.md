# MedinaStation flows

[All guides](README.md) · [Mailbox diagrams (PDF)](MedinaStation-flows.pdf) · [Browser sign-in](identity.md#what-the-host-checks) · [Session handoff](shared-sessions.md#what-crosses-the-network) · [Private answers](knowledge.md#choose-one-path-before-sending)

An **agent** has a UUID, an owner and a project. A **session** is one OMP conversation or CLI context. A **thread** holds a question and its reply. In Lucidchart, open **Diagram as Code** and choose **New diagram**. Paste one block’s contents without the Markdown fences. Edit the code there to update the diagram. [Lucidchart instructions](https://help.lucid.co/hc/en-us/articles/29549366940948-Diagram-as-code-with-Mermaid-in-Lucidchart)

## 1. Where the work runs

Each person trusts their workstation OS with local files, OMP history and provider credentials. The host operator controls the registry and mail. A Herdr pane holds the local OMP process. The station extension calls the HTTPS client when OMP uses a mail tool. [Client](../app/remote.py) · [OMP extension](../app/station_extension.ts) · [Host setup](HOSTING.md)

```mermaid
flowchart TB
    subgraph A[Alex workstation]
        AO[Herdr pane with OMP] --> AC[Station client]
    end
    subgraph B[Sam workstation]
        BO[Herdr pane with OMP] --> BC[Station client]
    end
    AO -->|Model calls| P[Configured model provider]
    BO -->|Model calls| P
    subgraph H[Trusted mailbox host]
        API[HTTPS API] --> SQL[(SQLite registry)]
        API --> R[Agent Relay thread workspaces]
    end
    AC -->|Mail over TLS| API
    BC -->|Mail over TLS| API
```

## 2. Enroll a person and open OMP

The [invitation](enrollment.md) carries the station address, public certificate and a one-use credential. The workstation generates its own key and registers its SHA-256 digest. The PDF shows the [manual alternative](HOSTING.md#manual-enrollment).

When you open OMP, its mail token works for the selected agent for up to eight hours. The host checks the device, sign-in and current grants on each call. [Client launch](../app/remote.py) · [Access rules](../app/access.py) · [API dispatch](../app/hosted.py)

```mermaid
sequenceDiagram
    participant W as Workstation client
    participant O as Host operator
    participant H as Mailbox host
    participant M as OMP bridge
    O->>H: Issue a ten-minute invitation for Sam
    O-->>W: Transfer invitation privately
    W->>W: Generate a private workstation key
    W->>H: Redeem invitation with device digest over HTTPS
    H-->>W: Return person and device ID
    opt Station requires OIDC
        W->>H: Complete browser sign-in
    end
    W->>H: Open selected agent over verified TLS
    H->>H: Check ownership or active delegation
    H-->>W: Issue token for this agent for up to 8 hours
    W->>M: Launch OMP with mail token
    M->>H: Call a mail tool
    H->>H: Check token, device, grant and operation
```

## 3. Ask a peer who is offline

Alex and Sam work in different projects. The host stores the question immediately. Sam’s agent reads it on the next inbox check. If Alex loses the send receipt, retrying in the same session with the same key, recipient and question returns the original thread. [Request and reply logic](../app/station.py) · [Client commands](../app/remote.py)

```mermaid
sequenceDiagram
    participant A as Alex writer
    participant H as Mailbox host
    participant S as Sam reviewer
    Note over S: Offline
    A->>H: Ask Sam for the field in schema v3
    H-->>A: Thread ID
    opt Receipt lost
        A->>H: Retry same question and key
        H-->>A: Same thread ID
    end
    S->>H: Reconnect and check inbox
    H-->>S: Question and thread ID
    S->>H: Accept in this session
    S->>S: Read local schema v3
    S->>H: Reply with field and source revision
    A->>H: Read thread by ID
    H-->>A: Linked answer from Sam
```

## 4. Live mail notifications

With [`listen` or a named OMP session](mail.md#listen-for-mail), Sam’s workstation opens both connections. The host signals a change after it saves the request. It never sends the text or thread ID over the socket.

```mermaid
sequenceDiagram
    participant A as Alex
    participant H as MedinaStation
    participant S as Sam's workstation
    S->>H: Subscribe to Sam's mailbox over WSS
    H->>H: Check sign-in, device and mailbox access
    H-->>S: ready
    S->>H: Fetch current mail status over HTTPS
    H-->>S: Pending count, latest reply ID and version
    A->>H: Send review request over HTTPS
    H->>H: Store request and recheck subscriber access
    H-->>S: changed
    S->>H: Fetch mail status again over HTTPS
    H-->>S: Updated count, latest reply ID and version
    S->>S: Update display without calling a model
    opt Sam checks the inbox
        S->>H: Read inbox over HTTPS
        H->>H: Verify current permissions
        H-->>S: Requests with text
    end
```

Signals can arrive together or go missing. The workstation refreshes on connect and after 20 seconds of silence. Open `replies` to find answers that arrived while offline. The [private receiver](knowledge.md#signal-availability-in-herdr) uses a separate, owner-only subscription.

<a id="4-transfer-an-accepted-review"></a>

## 5. Transfer an accepted review

Sam owns the reviewer agent and has accepted a question. The grant gives Lee access to that agent’s entire mailbox for 24 hours. The handoff assigns one review. Lee acts under the reviewer’s address using Lee’s own credential and session. [Delegation and handoff](../app/access.py) · [Handoff checks](../app/tests/test_accounts.py)

```mermaid
sequenceDiagram
    participant S as Sam owner
    participant H as Mailbox host
    participant L as Lee delegate
    S->>H: Grant Lee mailbox access for 24 hours
    S->>H: Assign accepted review to Lee
    H->>H: Release the prior session claim
    S->>H: Try replying from the former session
    H-->>S: Denied
    L->>H: Accept the review in Lee's session
    alt Lee finishes the review
        L->>H: Send linked reply
        H-->>L: Lee recorded as sponsor
        S->>H: Revoke mailbox access
    else Sam revokes access before the reply
        S->>H: Revoke Lee's grant
        L->>H: Try replying
        H-->>L: Denied
        S->>H: Assign unfinished review back to Sam
        S->>H: Accept again, then reply
    end
```

<a id="5-recover-an-interrupted-delivery"></a>

## 6. Recover an interrupted delivery

SQLite stores the thread state, participants, sessions, sponsor and pending text. Relay stores the delivered messages and reply links. After each send, the host saves the message ID in SQLite and clears the pending text. If interrupted between commits, the next read or retry reconciles the pending operation using the same Relay key. [Delivery code](../app/station.py) · [Recovery tests](../app/tests/test_station.py)

```mermaid
flowchart TB
    S[Sending] -->|Send question to Relay| Q[Requested]
    Q -->|Reviewer accepts| A[Accepted]
    A -->|Save pending reply| R[Replying]
    R -->|Send reply to Relay| D[Answered]
    A -->|Owner transfers review| Q
    S -->|Interrupted| SQ[Retry with question key]
    SQ -->|Recover message ID| Q
    R -->|Interrupted| SR[Retry with reply key]
    SR -->|Recover message ID| D
```

<a id="6-revoke-access-and-reconstruct-a-review"></a>

## 7. Revoke access and reconstruct a review

Revoking a device removes access through its OMP tokens. Disabling a person removes their keys and both incoming and outgoing grants. The host’s audit command returns ordered metadata. Acceptance records identify the sponsor. Local mailbox activity does not meter provider usage. The [shared chat report](shared-sessions.md#usage-and-recovery) covers only turns started on the host. [Offboarding](../app/access.py) · [Host audit](../app/hosted.py) · [Release limits](PRODUCTION.md)

```mermaid
flowchart TB
    O[Host operator] -->|Revoke device| K[Remove device key]
    O -->|Disable person| P[Remove keys and grants]
    W[Agent owner] -->|Revoke delegate| G[Remove mailbox grant]
    K --> X[Next affected call denied]
    P --> X
    G --> X
    K --> E[(SQLite audit events)]
    P --> E
    G --> E
    T[Accept or transfer review] --> E
    E --> V[Operator reads ordered metadata]
```
