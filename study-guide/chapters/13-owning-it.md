# Owning it

## Who answers for what

| Person | Code | Threats | Report parts |
| --- | --- | --- | --- |
| Salma El Marakby | frontend | T-13, T-16, T-21 | 7, 8, 9 |
| Mikhael Khalil | security, API auth, test harness | T-02, T-09, T-15, T-21 | 1, 2, matrix |
| Kirollos Mounir | harness, dispatch, llm, worker, mail | T-01, T-04, T-10, T-17, T-20 | 3.3 |
| Kareem Rashed | db, ingest, retrieval, advisor, cms | T-03, T-06, T-07, T-11, T-22 | 3 |
| Mostafa Abdelwahed | platform, audit, limits, CI | T-05, T-08, T-12, T-14, T-18, T-19 | 4, 5, 6 |

Git history differs from this table. Mikhael committed much of the code planned for
Kirollos and Mostafa, and Mostafa has no commits. The report says most Milestone 2 code was
written with Claude Code under Mikhael's identity, by team agreement. Answer for your area
anyway, and answer honestly if asked who typed it.

## Known problems, in priority order

Fix these, or say them first.

| Problem | Owner | Chapter |
| --- | --- | --- |
| Concurrent writes break the audit hash chain, so honest logs look tampered (reproduced) | Kareem, Mostafa | The database |
| A compromised worker could use the passwordless dev login | Mikhael, Mostafa | Untrusted documents |
| Audit page counts allowed rows as blocked | Salma | Frontend |
| Failed upload shows a success message | Salma | Frontend |
| Landing page promises email for every action | Salma | Frontend |
| Requester still sees the Approve button | Salma | Frontend |
| `main` has no branch protection, so CI blocks nothing | Mostafa | Platform |
| Burst alerts miss rejected capability tokens | Mostafa | Backend core |
| Uploads are not rate limited | Mostafa | Backend core |
| `(draft).pdf` as a filename causes a server error | Kareem | Untrusted documents |
| Runbook upload cleanup is undone by re-indexing | Kareem | Untrusted documents |
| Catalog upload without prerequisites deletes them | Kareem | Mail, catalog, advisor |
| Demo script mentions a "dated snapshot"; none exists | Kirollos | Documents |
| Traceability sheet still names Gemini | Mikhael | Documents |

## Open team items

- Confirm the deviations still marked pending, and those approved by one person.
- Confirm each contribution row; two are incomplete.
- Sign off the licence exceptions, including PyMuPDF's AGPL licence.
- Review the change made to the AI rules file.
- Rotate the Gemini key that was pasted into an assistant chat.

## Drill: questions anyone can be asked

**What is your one security idea?**
The model proposes, deterministic code disposes.

**A hostile syllabus says "register me". Walk me through it.**
Hidden text is stripped. Visible text goes only to the quarantined model, which can output
four fields. The resulting chunk taints the turn, so the guard denies register. If the guard
failed, the SQL function still checks prerequisites, credits, seats and holds.

**The model is completely taken over. What is the worst case?**
Wrong or misleading text, a capped petition that a human must approve, and notifications
about the student's own real actions. No enrollment against the rules, no approval, no
other student's data, no mail to an outside address.

**Why not just tell the model to ignore injected instructions?**
We do (C-09), and we measured it: 60 of 60 canaries resisted. That is a probability, not a
guarantee, so no security decision depends on it.

**What fails closed?**
Login verification, missing secrets, the proposal audit row, the kill-switch read, a full
replay store, the spend ceiling, a changed mail tool, a changed model file.

**What would you do differently with more time?**
Move in-memory stores to the database, publish the audit head hash externally, real MFA,
required CI checks, browser tests for the sanitizer, topic mapping for the advisor view.

## A study plan for one evening

1. Everyone, 40 minutes: "The system as a whole" and "End-to-end workflows".
2. Everyone, 30 minutes: the invariants and your threats in "The security architecture".
3. Each person, 90 minutes: your chapter with the code open beside it. Answer every
   "Check yourself" question aloud.
4. Together, 30 minutes: run the demo, then take turns being the examiner.
5. Last, 20 minutes: each person teaches one file from someone else's area.

You own a file when you can say what breaks if it is deleted.
