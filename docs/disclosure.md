# Responsible-disclosure statement (Report §7)

Owner: Salma. UniGuide AI is a course project for the fictional Nile Valley Technical University. It runs locally on synthetic data.

## How to report

- Email **security@uniguide.nvtu.example** (fictional address for this project; in the course, report to any team member or the instructors), or open a **private** GitHub security advisory on this repository.
- Include:
  - what you found and which component it affects;
  - steps to reproduce, using harmless canary inputs (for example the marker string `CANARY-<id>`), never a payload that causes real harm;
  - what you think the impact is.
- Test only your own local copy. Don't probe other teams' deployments, course infrastructure or any third-party service.

## What we do

| Step | Target time |
|---|---|
| Acknowledge the report | 2 working days |
| Reproduce it and rate it with the Appendix C scales (likelihood × impact) | 5 working days |
| Contain it if it's Critical or High: kill switch on, revoke keys, roll back the component, as in `docs/runbook.md` | same day as confirmation |
| Fix it, add a verification test that reproduces the original report, and update the threat model and traceability matrix | Critical 7 days, High 14 days, Medium/Low next release |
| Tell the reporter what changed and credit them (if they want credit) | with the fix |

We record each confirmed issue as a new threat (T-xx) or a remediation-log entry (SF-xx), with the commit that fixed it. We won't take action against anyone who reports in good faith and follows these rules.

## Out of scope

- Findings that need real personal data, real credentials or real-world side effects.
- Denial-of-service or volume testing.
- Social engineering of team members.
- Vulnerabilities in third-party services. Report those to their own maintainers. If one affects us, tell us too, so we can check our SBOM and answer "are we affected?".
