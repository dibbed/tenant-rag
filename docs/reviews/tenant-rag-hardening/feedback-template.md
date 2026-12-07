# External Reviewer & Volunteer Developer Onboarding Feedback Template

**Instructions:** Please capture concrete observations while following [ONBOARDING.md](../../ONBOARDING.md) / [ONBOARDING.fa.md](../../ONBOARDING.fa.md) or auditing from [independent-review-packet.md](independent-review-packet.md). Do not include real API keys, passwords, or private hostnames.

---

## Reviewer / Tester Profile

- **Participant Alias / Handle:** `<anonymous_or_handle>`
- **OS & Python Version:** `<e.g., Ubuntu 24.04 / Python 3.12.7>`
- **Track Attempted:** `[ ] Fresh Onboarding Walkthrough` `[ ] Security / Architecture Code Review`
- **Install Method Tested:** `[ ] uv sync` `[ ] pip install -e .` `[ ] wheel / sdist` `[ ] Docker`

## Onboarding Timed Observations (If Applicable)

1. **Time to working `/health` (`200 OK`):** `<minutes>`
2. **Time to two-tenant demo (`examples/two_tenant_demo.py`):** `<minutes>`
3. **Setup blockers or unclear errors encountered:**
   - `<exact step, command run, and error output>`

## Evaluation Scores (`1 = poor/blocking`, `5 = clear/seamless`)

| Dimension | Score (1–5) | Notes |
|---|---|---|
| Documentation clarity (`ONBOARDING.md` / `API.md`) | | |
| PostgreSQL role & Alembic migration ergonomics | | |
| Error messages (`401` / `403` / `413` / `429` / `503`) | | |
| Multi-tenant isolation confidence | | |
| Perceived query/cache responsiveness | | |

## Findings / Bugs / Feature Gaps Discovered

- **Finding #1 (`Severity: High / Medium / Low`):**
  - Location / File:
  - Reproduction Steps:
  - Observed vs Expected Behavior:
  - Suggested Remediation:
