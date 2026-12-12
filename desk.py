"""A named workstation's work list. Only the registry is read, never Relay or OMP files."""

import re

import knowledge
from access import MAILBOX_ACCESS
from shared_sessions import SESSION_ACCESS
from station import Station

# Show a thread once when the person can see both mailboxes. Prefer the inbox,
# where they can act on it. Filter the local mailbox before choosing a side.
WORK = f"""
    WITH boxes AS (
        SELECT a.id,a.owner,a.address,d.expires_at
        {MAILBOX_ACCESS} AND (:project IS NULL OR a.project=:project)
    ), active AS (
        {knowledge._ACTIVE}
    ), owned AS (
        SELECT id,address FROM boxes WHERE owner=:person AND owner IN active
    ), publications AS NOT MATERIALIZED (
        SELECT p.id,p.agent,p.head {knowledge._VISIBLE}
    ), chats AS (
        SELECT c.id,c.created_at,a.address,a.owner,guest.handle AS guest,
               CASE WHEN guest.handle IS NOT NULL THEN c.expires_at END AS expires_at,
               k.person AS controller,
               coalesce((SELECT status FROM shared_turns t
                         WHERE t.session_id=c.id AND t.status!='complete'),
               CASE
                 WHEN k.device=:device THEN 'in control'
                 WHEN c.offered AND guest.handle=:person THEN 'invited'
                 WHEN c.offered AND guest.handle IS NOT NULL THEN 'offered'
                 WHEN k.device IS NULL THEN 'detached'
                 ELSE 'view only'
               END) AS state
        {SESSION_ACCESS} AND (:project IS NULL OR a.project=:project)
    ), work AS (
        SELECT r.id,r.created_at,b.address,b.expires_at,r.state,
               CASE WHEN b.owner=:person THEN 'owner' ELSE 'delegate' END AS access,
               CASE WHEN b.id=r.recipient THEN 'inbox' ELSE 'sent' END AS kind,
               peer.address AS peer,coalesce(r.accepted_by,r.assigned_to) AS holder,
               CASE
                 WHEN b.id=r.recipient AND r.state='requested'
                      AND (r.assigned_to IS NULL OR r.assigned_to=:person) THEN 'accept'
                 WHEN b.id=r.recipient AND r.state='accepted' AND r.accepted_by=:person
                      AND r.reviewer_session=b.id||'/'||:device||'/human-cli' THEN 'reply'
               END AS action,NULL AS revision
        FROM boxes b
        -- Keep the small authorized set outermost so SQLite can use both mail indexes.
        CROSS JOIN requests r ON (b.id=r.recipient OR b.id=r.sender)
        JOIN agents peer ON peer.id=CASE WHEN b.id=r.recipient THEN r.sender ELSE r.recipient END
        WHERE b.id=r.recipient OR r.recipient NOT IN (SELECT id FROM boxes)
        UNION ALL
        SELECT id,created_at,address,expires_at,state,
               CASE WHEN owner=:person THEN 'owner' ELSE 'guest' END,
               'chat',CASE WHEN owner=:person THEN guest ELSE owner END,controller,
               CASE WHEN state='invited' THEN 'take' END,NULL
        FROM chats
        UNION ALL
        SELECT r.id,r.created_at,b.address,NULL,r.state,'owner','kb',
               nullif(r.author,:person),NULL,'review',r.revision
        FROM owned b
        CROSS JOIN knowledge_packages p ON p.agent=b.id
        CROSS JOIN knowledge_revisions r ON r.id=p.id AND r.base=p.head
        WHERE r.state='draft' AND r.author IN active
          AND (r.author=:person OR r.restored_from IS NOT NULL
               OR EXISTS (SELECT 1 FROM publications x WHERE x.id=p.id))
        UNION ALL
        SELECT c.id,CASE WHEN c.requester=b.id THEN c.created_at ELSE c.sent_at END,
               b.address,CASE WHEN c.closed_at IS NULL THEN c.expires_at END,c.state,'owner',
               CASE WHEN c.requester=b.id THEN 'qa_out' ELSE 'qa_in' END,
               peer.owner,NULL,
               CASE WHEN c.state='proposed' THEN
                        CASE WHEN peer.owner=:person THEN 'review' ELSE 'send' END
                    WHEN c.state='queued' AND c.recipient=b.id THEN 'reply' END,
               c.revision
        FROM owned b
        CROSS JOIN consultations c ON c.requester=b.id OR c.recipient=b.id
        JOIN agents peer ON peer.id=CASE WHEN c.requester=b.id THEN c.recipient ELSE c.requester END
        WHERE peer.owner IN active
          AND EXISTS (SELECT 1 FROM publications x
                      WHERE x.id=c.package AND x.head=c.revision AND x.agent=c.recipient)
          AND (c.requester=b.id OR (c.sent_at IS NOT NULL AND c.state NOT IN ('proposed','personal')))
          AND (c.state!='personal' OR EXISTS (
                 SELECT 1 FROM knowledge_copies k WHERE k.package=c.package AND k.revision=c.revision))
          AND c.state NOT IN ('withdrawn','expired')
          AND ((c.closed_at IS NULL AND c.expires_at>CURRENT_TIMESTAMP)
               OR c.closed_at>datetime('now','-7 days'))
    )
    SELECT * FROM work WHERE :actionable=0 OR action IS NOT NULL
    ORDER BY action IS NULL,state='answered',expires_at IS NULL,expires_at,created_at DESC,kind,id,revision
    LIMIT :limit OFFSET :offset
"""


def overview(s: Station, person: str, device: str, args: dict) -> dict:
    if set(args) - {"project", "actionable", "limit", "offset"}:
        raise ValueError("Unexpected desk filter")
    project = args.get("project")
    if project is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", project):
        raise ValueError("Expected a project name")
    if args.get("actionable", "0") not in ("0", "1"):
        raise ValueError("Expected actionable 0 or 1")
    if not re.fullmatch(r"[1-9][0-9]?|100", args.get("limit", "20")):
        raise ValueError("Limit must be between 1 and 100")
    if not re.fullmatch(r"[0-9]{1,10}", args.get("offset", "0")):
        raise ValueError("Expected a non-negative offset of at most 10 digits")
    if not s.db.execute(
        """SELECT 1 FROM person_keys k JOIN people p ON p.handle=k.person AND p.disabled=0
           WHERE k.person=? AND k.device=?""",
        (person, device),
    ).fetchone():
        raise PermissionError("A named workstation is required")
    limit = int(args.get("limit", "20"))
    offset = int(args.get("offset", "0"))
    actionable = int(args.get("actionable", "0"))
    rows = s.db.execute(
        WORK,
        {
            "person": person,
            "device": device,
            "project": project,
            "actionable": actionable,
            "offset": offset,
            "limit": limit + 1,
        },
    ).fetchall()
    items = [dict(row) for row in rows[:limit]]
    for item in items:
        if item["revision"] is None:
            del item["revision"]
    return {
        "person": person,
        "project": project,
        "actionable": bool(actionable),
        "offset": offset,
        "next_offset": offset + limit if len(rows) > limit else None,
        "items": items,
    }
