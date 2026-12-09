# Start here

## How to use this book

Owning this project means you can do four things without notes:

1. Say what the system does and why it is built this way.
2. Trace any user action through the files, naming every check.
3. Open any file in your area and explain each function.
4. State what is weak, before an examiner finds it.

The book is in that order.

| Chapter | What it gives you | Who reads it closely |
| --- | --- | --- |
| The system as a whole | Mental model, architecture, vocabulary | Everyone |
| End-to-end workflows | Every journey, hop by hop | Everyone |
| The security architecture | Threats, controls, invariants | Everyone |
| Backend core | API, identity, contracts, audit | Mikhael, Mostafa |
| The agent | Loop, guard, dispatch, limits | Kirollos, Mostafa |
| Mail, catalog, advisor | MCP server and human decisions | Kirollos, Kareem, Mikhael |
| The database | Tables, rules, roles, row security | Kareem |
| Untrusted documents | Upload, quarantine, search | Kareem, Kirollos |
| The frontend | Browser, BFF, safe rendering | Salma, Kareem |
| Platform and supply chain | Containers, CI, scripts | Mostafa |
| The tests | What is proven, and what is not | Mikhael, everyone |
| Documents and evidence | Every deliverable and its claims | Salma, everyone |
| Owning it | Issues, drills, study plan | Everyone |

## Dates

Code and report are due Wednesday 9 December 2026. The demo is Thursday 10 December:
10 minutes plus 5 minutes of questions. Everyone presents.

## How far to trust this book

It was written by AI assistants reading the code, not running it. Line numbers refer to
commit `2302a0c`. Where a point was reasoned but not proven it is marked "(inferred)".
Test results and scan numbers are quoted from the repository's own evidence files.
If the book and the code disagree, the code is right: open the file and check.

## Reading the IDs

- **T-01 to T-28**: threats. **C-01 to C-16**: controls, the defences.
- **R1 to R11**: course requirements. **TB-1 to TB-8**: trust boundaries.
- **DV-xx**: a deliberate change from the Milestone 1 design.
- **SF-xx**: a supply-chain finding. **VT-xx**: a verification test.
- **D1 to D10**: data stores. **SC-xx**: a supply-chain component.
