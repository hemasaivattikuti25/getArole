# 📚 getArole AI — Documentation Index

All architecture, reliability, audit, and diagram assets live inside `docs/`:

| Document / Folder | Purpose |
| :--- | :--- |
| [SYSTEM_DESIGN_DOCUMENT.md](./SYSTEM_DESIGN_DOCUMENT.md) | Canonical C4 + UML system design specification (modular backend, auth/JWT security, sequence flows, ERD, state machines, observability) |
| [FAILURE_AND_FALLBACK_ANALYSIS.md](./FAILURE_AND_FALLBACK_ANALYSIS.md) | SRE Failure Mode & Effects Analysis (FMEA) and multi-tier fallback architecture aligned with post-fix behavior |
| [PROJECT_AUDIT_2026-12-02.md](./PROJECT_AUDIT_2026-12-02.md) | Historical engineering audit record with **Remediation Status (Post-Fix Verification)** tracking code fixes vs. live external verification |
| [getArole_Complete_System_Architecture_and_UML.docx](./getArole_Complete_System_Architecture_and_UML.docx) | Executive architecture whitepaper compiled from `diagrams/` and current system specifications |
| [diagrams/](./diagrams) | Rendered high-resolution UML & C4 PNG diagrams (`diagram_1_*` through `diagram_10_*`) |
| [generators/](./generators) | Python generator ([`generate_executive_sdd_docx.py`](./generators/generate_executive_sdd_docx.py)) that compiles the `.docx` specification from local `diagrams/*.png` |
