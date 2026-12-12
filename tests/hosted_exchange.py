"""Check receipts for a specified exchange using both participants' board snapshots."""


def check_exchange(first, second, first_request_id, second_request_id):
    actors = [board["actor"] for board in (first, second)]
    if any(actors[0][key] == actors[1][key] for key in ("address", "owner", "id")):
        raise ValueError("Expected two distinct agents and owners")
    if first_request_id == second_request_id:
        raise ValueError("Each direction requires its own request receipt")

    exchange = []
    for request_id, sender, recipient in [
        (first_request_id, *actors),
        (second_request_id, *reversed(actors)),
    ]:
        views = []
        for board in (first, second):
            matches = [row for row in board["requests"] if row["id"] == request_id]
            if len(matches) != 1:
                raise ValueError(f"Expected exactly one copy of receipt {request_id} on each board")
            views.append(matches[0])
        row, other = views
        if row != other or row["state"] != "answered" or row["mail_unavailable"]:
            raise ValueError(f"Participants do not share a complete answer for {request_id}")
        if (row["requester"], row["reviewer"], row["sponsor"]) != (
            sender["address"],
            recipient["address"],
            recipient["owner"],
        ):
            raise ValueError(f"Wrong participants or sponsor for {request_id}")
        question, reply = row["messages"]
        if (question["sender"], reply["sender"], reply["reply_to"]) != (
            sender["address"],
            recipient["address"],
            question["id"],
        ):
            raise ValueError(f"Invalid reply link for {request_id}")
        exchange.append(row)
    return tuple(exchange)


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first_board", type=Path)
    parser.add_argument("second_board", type=Path)
    parser.add_argument("first_request_id", help="Receipt recorded when the first agent sent")
    parser.add_argument("second_request_id", help="Receipt recorded when the second agent sent")
    args = parser.parse_args()
    try:
        exchange = check_exchange(
            json.loads(args.first_board.read_text()),
            json.loads(args.second_board.read_text()),
            args.first_request_id,
            args.second_request_id,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Receipt check failed: {error}\n")
    for thread in exchange:
        print(f"Verified {thread['id']}  {thread['requester']} -> {thread['reviewer']}")
