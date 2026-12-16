"""Five synthetic workstations exchange concurrent mail against one local TLS host."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from https_proof import REVIEWER, SCRIBE, WRITER
from notify_proof import NotificationClient


class FiveProfiles(NotificationClient):
    def test_concurrent_ring(self) -> None:
        addresses = (WRITER, REVIEWER, SCRIBE, "infra/jo/planner", "docs/ren/editor")
        people = [address.split("/")[1] for address in addresses]
        for person, address in zip(people[3:], addresses[3:]):
            self.run_cli("../medina", "--state", str(self.state), "register", address, "Specialist")
            self.enroll(person, person)
        self.start_host()
        watchers = [self.watch(person, "listen", "--json") for person in people]
        for watcher in watchers:
            self.mail(watcher, 0)

        questions = [uuid4().hex for _ in people]

        def send(i: int) -> str:
            to = addresses[(i + 1) % len(people)]
            # Retry keys belong to a sender. All five use the same key.
            return self.client(people[i], "ask", to, questions[i], "--key", "review")["id"]

        def answer(i: int) -> None:
            person = people[i]
            (incoming,) = self.client(person, "inbox")
            self.assertEqual(incoming["id"], threads[i - 1])
            self.assertEqual(incoming["messages"][0]["text"], questions[i - 1])
            self.client(person, "accept", incoming["id"])
            self.client(person, "reply", incoming["id"], "Checked " + questions[i - 1])

        with ThreadPoolExecutor(max_workers=5) as pool:
            ids = range(len(people))
            threads = list(pool.map(send, ids))
            self.assertEqual(len(set(threads)), 5)
            self.assertEqual(list(pool.map(send, ids)), threads)
            for watcher in watchers:
                self.mail(watcher, 1)
            list(pool.map(answer, ids))

        for i, person in enumerate(people):
            self.mail(watchers[i], 0, threads[i])
            recipient = (i + 1) % len(people)
            self.assertEqual(
                self.client(person, "replies"),
                [{"id": threads[i], "reviewer": addresses[recipient]}],
            )
            receipt = self.client(person, "thread", threads[i])
            self.assertEqual(receipt["sponsor"], people[recipient])
            self.assertEqual(receipt["messages"][1]["text"], "Checked " + questions[i])
            self.assertEqual(self.client(person, "inbox"), [])
            self.client(person, "--as", addresses[recipient], "inbox", denied=403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
