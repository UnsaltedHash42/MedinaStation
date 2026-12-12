# Control hosted chat and knowledge usage

[All guides](README.md) · [Host setup](../HOSTING.md) · [Pause and resume](#pause-and-resume) · [Review attribution](#review-attribution)

The host operator can pause new turns or set daily limits for a person, a project, or both. Start with named profiles and [hosted conversations](shared-sessions.md). Run the commands on the host and set `state` to the registry directory. No limits apply until you set them.

```sh
./medina host --state "$state" budget set --person alex --turns 40
./medina host --state "$state" budget set --project docs --turns 120 --tokens 200000
./medina host --state "$state" budget status
./medina host --state "$state" budget clear --person alex
```

- Each `set` replaces the entire limit for the chosen person or project. Set `--turns 0` to block new turns for one scope. Clearing a limit preserves the usage records.
- A sponsored turn counts once for the person who submitted it and once for the project owning the session. If Sam takes over Alex’s session on `docs/alex/writer`, Sam’s next turn counts against Sam and `docs`. Both limits must allow it.
- The host counts turns by the UTC date of acceptance, including running and uncertain turns. A retry with the same key, sponsor and prompt returns the recorded receipt. A refusal returns HTTP 429 before model dispatch. The host records limit changes in the audit trail.
- `--turns` caps accepted turns. **A token threshold can overshoot by one turn.** The host adds reported input, output, cache read and cache write tokens. While a turn is running, a token threshold blocks new turns in that scope. An uncertain turn or a missing counter blocks new turns in that scope for the rest of the UTC day while a token threshold applies. Check provider records before raising or removing a limit.

## Pause and resume

```sh
./medina host --state "$state" budget pause
./medina host --state "$state" budget resume
```

A pause survives restarts and leaves prior approvals in effect. Already accepted turns may still reach the provider. Mail, transcripts and revocation remain available. Resuming preserves the daily limits and usage.

## Review attribution

```sh
./medina host --state "$state" budget report --from 2026-12-01 --through 2026-12-31
./medina host --state "$state" budget report --knowledge --from 2026-12-01 --through 2026-12-31
./medina host --state "$state" usage
```

The date range includes both UTC dates. The report emits one JSON object per sponsor, project and model. The existing `usage` command groups all dates and projects by sponsor and model. In both reports, `reported` gives each counter’s coverage and `missing_usage` counts completed turns with gaps. A null subtotal means there was no measurement. Check `running` and `uncertain` before using these figures for internal allocation.

Hosted chat and [knowledge turns](knowledge.md#optional-model-turns) draw from the same limits and appear together in the default report. The `--knowledge` report is a subset. It groups by funding label and purpose as well. `draft` counts against the recipient and their agent’s project. `personal` counts against the requester and their agent’s project. Exact quotes, queues and manual answers start no host model turns.

The operator labels the single configured host profile as `local`, `shared-api`, `individual-api` or `subscription`. This is an attribution label. Verify the underlying account separately. Local OMP sessions, subscription seats and provider invoices need separate reconciliation. Set provider-side spending limits when using paid models.
