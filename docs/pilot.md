# Run a team trial

[Host setup](../HOSTING.md) · [Join a station](enrollment.md) · [Release criteria](../PRODUCTION.md)

Can two people who have never shared a terminal find each other’s agents, get an answer after a disconnect and tell who handled the work? Start with two people on separate workstations. Add a third to check privacy and two more to test concurrent delivery.

**Use a private network and made-up data.** Leave hosted models off. The operator can read stored content. Give each person their own account, invitation and device. Keep the three-account local demo separate.

## 1. Find each other

Have the operator [register and invite](../HOSTING.md#1-register-the-agents) Alex, Sam and Lee. For five people, also register `infra/jo/planner` and `docs/ren/editor` with the `Specialist` role. Issue one invitation at a time when each person is ready.

Everyone runs `./medina doctor`, [connects](enrollment.md#recipient) and checks their own machine.

```sh
./medina --version
./medina remote mine
./medina remote directory
```

Expect one owner address each. Verify that peers can see the address and role without seeing a transcript. Record the build and how long it took to find the right person.

## 2. Ask both ways

**Alex** waits until Sam closes all station clients. Leave the host running. Choose a new example number and send a question. Keep the thread UUID.

```sh
./medina remote ask schema/sam/reviewer "What is the field for sample 42?"
```

**Sam** reconnects. Check there is exactly one matching request, replace the placeholder with its UUID, and give the sample a fresh made-up answer. Accept and reply in the same terminal.

```sh
./medina remote inbox
thread=PASTE_THREAD_UUID
./medina remote accept "$thread"
./medina remote reply "$thread" "Sample 42 uses revision_id"
```

**Alex** looks for that exact UUID in `./medina remote replies` and opens it with `./medina remote thread UUID`. Confirm `[ANSWERED]`, the expected answer and `Accepted by sam  /  Sponsor sam`.

**Reverse roles.** Alex starts `./medina remote listen`. Sam sends a different question to `docs/alex/writer`. Alex observes the alert, presses Ctrl-C, accepts and answers. Sam checks the new UUID and sponsor. Record time to first answer and whether either person needed help. A human must still decide to reply.

## 3. Check who can read and reply

1. **Lee** runs `./medina remote --as schema/sam/reviewer inbox`. Expect a denial.
2. **Sam** starts a [fresh review handoff](mail.md#transfer-a-review-to-lee) with Alex and Lee. Replace each `./medina as NAME` with `./medina remote` on that person’s workstation. Pause before revocation. Lee now has access to Sam’s whole mailbox, including older threads.
3. **Alex and Sam** exchange a [private question about an example note](knowledge.md#try-it-in-two-herdr-panes). Lee checks `./medina remote desk` and tries `./medina remote --as schema/sam/reviewer consult show UUID` using the question ID. Expect no question on the Desk and no access by ID, even as Sam’s delegate.
4. **Sam** runs `./medina remote revoke lee`. Lee repeats the first command and must be denied again. Alex verifies Lee remains credited for the handoff.

## 4. Try five at once

All five send a fresh question at the same time. Alex asks Sam, Sam asks Lee, Lee asks Jo, Jo asks Ren and Ren asks Alex. Each recipient accepts and answers. Verify five distinct request IDs, five linked answers and five correct sponsors. Run `make proof-five` to repeat the pattern locally with automated retries.

## Optional OMP trial

With an approved test model, Alex and Sam each run `./medina remote open` on their own workstation. This uses local model access and can consume quota. Give Sam’s session a new sample field and a separate marker to keep private. Ask Alex’s agent to find Sam’s reviewer and request the field. Sam should see an alert with no automatic reply. Prompt Sam’s agent to read the request, accept it and send only the field. Have Alex’s agent check the exact thread, answer and sponsor. Verify the private marker stayed out of mail.

## Record a decision

Keep the build, private receipt IDs, elapsed times, prompts for help and pass or fail for each step in the trial log. Ask each person who they thought could read the message and who sponsored it. A wrong answer here is a product issue even if the software worked.

**Stop the trial** for unexpected access, a missing or duplicate message, a wrong sponsor or access that survives revocation. Keep sensitive details private and follow [reporting guidance](../SECURITY.md). For ordinary usability feedback, report just the step, expected behavior and what happened using a synthetic example.

Afterwards the operator checks [devices and audit history](../HOSTING.md#5-operate-and-audit), cancels unused invitations and stops the test service. Keep trial credentials separate from future deployments.
