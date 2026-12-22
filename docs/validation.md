# 0.11.0 Beta Validation Record

Below are two small acceptance checks run on Windows prior to this release. They were carried out through the application's Runtime and real CLIs, using a temporary database, synthetic data, and an isolated sample repository. Interface animations depict simulated sessions. Results may vary across CLI versions and accounts.

## Mathematical Modeling Exercise · Joint Review

Codex and OpenCode each produced an answer independently, exchanged solutions for cross-review, and then handed the work back to Codex for synthesis. OpenCode used `opencode/deepseek-v4.1-flash-free`; the available models are subject to change. Five nodes completed the run: two independent solutions, two cross-reviews, and one consolidated conclusion.

> A clinic restocks daily. Demand is 20, 40, or 60 units with probabilities 0.20, 0.50, and 0.30 respectively. Every unit overstocked costs 2 yuan, and every unit understocked costs 6 yuan. How many units should be stocked? How much can be saved compared with stocking 40 units? Which thresholds would change the decision when the shortage cost changes?

Independent recalculation yields the table below.

| Stock quantity | Expected daily loss |
| --- | --- |
| 20 | 0.50 × 20 × 6 + 0.30 × 40 × 6 = 132 yuan |
| 40 | 0.20 × 20 × 2 + 0.30 × 20 × 6 = 44 yuan |
| 60 | 0.20 × 40 × 2 + 0.50 × 20 × 2 = 36 yuan |

The consolidated conclusion selects 60 units, saving 8 yuan per day over stocking 40 units. Let the unit shortage loss be a positive number `c`. When increasing from 20 to 40 units, the change in expected loss per additional unit stocked is `0.4 − 0.8c`. When increasing from 40 to 60 units it is `1.4 − 0.3c`. The switching thresholds are therefore 0.5 and 14/3 yuan. At those thresholds, integer solutions between adjacent tiers are tied as optima. The consolidated conclusion matches the recalculation above.

This exercise validates cross-CLI handoff, review, and synthesis. It does not test full competition-paper generation or award-level scoring.

## Software Development · Unstructured Collaboration

A fresh Git repository was created containing only `cart.py` and `check.py`. The original shipping function granted free shipping only when the amount exceeded 50. The requirement was to grant free shipping at exactly 50 and above, modifying only `cart.py`.

```python
from cart import shipping

assert [shipping(n) for n in (0, 49, 50, 51)] == [5, 5, 0, 0]
```

Acceptance requirements included scoping confirmation before submission, independent review, integration only into an isolated branch, and keeping the original branch's HEAD and tracked content unchanged.

OpenCode produced a single-file division of labor, Codex modified the condition and ran the check. A separate Codex session verified the patch and all four test inputs, and raised an objection to one scope violation. This record only confirms the steps above and the interception behavior. Automatic integration by real models is not yet marked as passed; branch integration is covered by a separate offline regression test in a temporary Git repository.

## Edge Cases and Failures

- OpenCode's read-only code review once exceeded the acceptance script's caps of 150 seconds and 330 seconds. In another instance, a Codex read-only review could not access Git metadata outside the working tree. Neither auto-integrated. The tool now marks whether small text patches are complete; truncated content, binaries, and large changes still require additional review.
- The CLI's actual file-access scope depends on tooling and system permissions. The executing CLI once reported directory names outside the working tree by mistake, so the Reviewer rejected one change that had already passed functional tests. Role prompts have been tightened, but neither the working tree nor prompts can replace a system sandbox. Do not run untrusted projects in environments containing sensitive information.
- The orchestrator once returned multiple tasks for a single delegation; Relay blocked execution. You can explicitly request that only a single assignment card be generated, and adjust the reviewer role on that card.
- Full end-to-end integration testing for Claude Code, Antigravity, and the Gemini CLI was not completed in this run. A CLI being installed does not mean it is logged in or has quota available. When OpenCode's default model errors out, check the configuration in its terminal or pick a model available on the local machine.
- The public build's 360-item offline test suite, Ruff checks, and packager self-test all passed locally. Offline tests use mocked services by default; real end-to-end runs will consume quota.
