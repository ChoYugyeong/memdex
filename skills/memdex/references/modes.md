# Mode protocols

Read only the mode selected for the task. Every pass ends after its listed steps. Continue another pass only when useful to the user's request, with an explicit remaining objective; never run a self-sustaining debate.

## supervisor — 감독·분담

The lead owns scope, integration and the final evidence check. Assign each worker a distinct deliverable, input context, acceptance criterion, allowed files and return route. Use child tasks for separately required outcomes. Workers claim their files, report concrete changes/tests/blockers, and avoid changing another worker's files. The lead checks the returned artifacts before marking completion. A failed worker remains an explicit unresolved dependency.

## roundtable — 동등 회의

Collect every initial opinion independently before sharing others' answers. Ask the same question and evaluation criteria. Then give each peer exactly one turn to review all initial opinions. The recorder writes a meeting record: options, supporting evidence, agreements, disagreements, unresolved questions and a proposed decision. The recorder has the same standing as peers. A majority is not evidence of correctness, and silence is not agreement. The user retains consequential decisions. Do not edit files merely because a meeting proposed an edit.

## review — 작성·검토

Choose one author and one or two reviewers. Freeze a concrete draft or diff and acceptance criteria before review. Reviewers evaluate independently, with precise evidence. The author revises once and lists what was accepted, rejected with reasons, and still unverified. Re-run only checks affected by the revision. Reviewers' identity, draft version and actual verification must be clear.

## direct — 일반 대화

Keep one owner, clear evidence and a useful handoff. Multiple independent model answers in Studio remain independent answers, without an implied meeting or consensus.

## Research basis

The bounded supervisor and draft-review recipes adapt the orchestrator-workers and evaluator-optimizer patterns in [Anthropic's Building effective agents](https://www.anthropic.com/research/building-effective-agents). Equal speaking opportunities, observable team state and termination are informed by [AutoGen's team documentation](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/teams.html). The independent first round and single review round are Memdex's cost and readability choices, not a claim of guaranteed model accuracy.
