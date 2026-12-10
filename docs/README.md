# UniGuide AI documentation

Everything the instructors need for Milestone 2 is in this folder. Start with the Final Security Report.
All data in these documents is synthetic.

## Milestone 2 deliverables

The deliverables the project handout (Section 5.3) asks for, in its order.

| Deliverable | File |
|---|---|
| Final Security Report | [PDF](UniGuide-AI-Final-Security-Report.pdf) · [Word](UniGuide-AI-Final-Security-Report.docx) |
| Completed threat-control traceability matrix (Appendix A) | [UniGuide_AI_Appendix_A_and_D_M2.xlsx](UniGuide_AI_Appendix_A_and_D_M2.xlsx), sheet Traceability Matrix |
| SBOM and AI-BOM | [sbom/](sbom/) |
| Supply-chain remediation log (Appendix D) | [remediation-log.md](remediation-log.md) and the Remediation Log sheet of the workbook |
| System card | [system_card.md](system_card.md) |
| Presentation slides | [UniGuide-AI-M2-Slides.pdf](UniGuide-AI-M2-Slides.pdf) |
| Demo videos (main workflow and five controls) | [demo/video/](demo/video/) |
| Control verification results | [evidence/verification/results.md](evidence/verification/results.md) |

The application, its README, the CI pipeline and the verification suite are in the repository root.

## Security records

| Document | What it holds |
|---|---|
| [deviations.md](deviations.md) | Every change from the Milestone 1 design (DV-01 to DV-22), why it was made and which threats it affected. |
| [decisions.md](decisions.md) | Team-level architecture decisions taken before and during the build. |
| [requirements-evidence.md](requirements-evidence.md) | Where each minimum requirement R1 to R11 is implemented and the test that shows it working. |
| [remediation-log.md](remediation-log.md) | Every supply-chain finding (SF-01 to SF-20) with its severity, decision, change and verification. |
| [admission-log.md](admission-log.md) | The three-point admission check applied to every new dependency, including those an AI assistant suggested. |
| [advisory-drill.md](advisory-drill.md) | The supply-chain advisory drill: exposure from the SBOMs, blast radius, remediation, verification and communication. |
| [ai-assisted-development.md](ai-assisted-development.md) | Which AI coding tools were used, what they could read, write and run, and the review gate for their changes. |
| [runbook.md](runbook.md) | The one-page incident runbook for detecting, containing and recovering from a misbehaving agent. |
| [disclosure.md](disclosure.md) | The responsible-disclosure statement: how to report a vulnerability and what we do with it. |
| [progress.md](progress.md) | The build log, one line per meaningful change with its owner and the controls and threats it touched. |

## Evidence

| Folder or file | What it holds |
|---|---|
| [evidence/verification/](evidence/verification/) | Control verification results (`results.md`) and the raw JSON of the deterministic and live suites. |
| [evidence/trivy/](evidence/trivy/) | Trivy image scans before and after the base-image remediation (182 fixable findings to 0). |
| [evidence/](evidence/) | pip-audit and npm audit scans before and after remediation, the ModelScan result, the parser accuracy evaluation, the embedder parity check and the record of the first live run that measured nothing. |
| [sbom/](sbom/) | CycloneDX SBOMs for the four images, the AI-BOM for models, datasets and services, and the recorded licence exceptions. |
| [demo/video/](demo/video/) | The six demo recordings, named by the slide they play on (`slide05_main-workflow.mp4` to `slide10_control-xss.mp4`): the main workflow and five controls (R8 isolation, human approval, identity, kill switch, stored XSS). |
| [demo/](demo/) | The harmless canary inputs used in the demos and tests: poisoned and clean syllabi, transfer-credit syllabi and a catalog change. |

## Sources

| Folder | What it holds |
|---|---|
| [sources/diagrams/](sources/diagrams/) | Source of the Level 1 architecture diagram (HTML and PNG) and the demo video stills used in the slides. |
| [sources/demo-planning/](sources/demo-planning/) | The scripts used to plan and record the demo videos. |
