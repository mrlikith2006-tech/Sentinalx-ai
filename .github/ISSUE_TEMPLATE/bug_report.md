name: Bug report

description: Report a defect in an owned service area
labels: [bug]
body:
  - type: markdown
    attributes:
      value: |
        File defects against the **owning agent's area** per `AGENTS.md`.
        Include a synthetic reproducer — never real credentials, prompts, or
        customer data. Cross-module defects go to the owner, not the
        integrator.
  - type: dropdown
    id: area
    attributes:
      label: Owning area
      options:
        - backend (Codex)
        - security / Zero Trust (Devin)
        - ml_engine (DeepSeek)
        - knowledge_security (Qwen)
        - digital_twin / infrastructure (Cline)
        - frontend (OpenCode)
        - integration (Claude Code)
        - tests / CI / workflows (GitHub Copilot)
        - shared contract / docs
    validations:
      required: true
  - type: textarea
    id: summary
    attributes:
      label: Summary
      description: One-paragraph description of the defect.
    validations:
      required: true
  - type: textarea
    id: reproduce
    attributes:
      label: Reproduction
      description: Minimal synthetic steps or test that demonstrates the defect.
      placeholder: |
        1. ...
        2. ...
        Expected: ...
        Actual: ...
    validations:
      required: true
  - type: textarea
    id: evidence
    attributes:
      label: Evidence
      description: Commands run, versions, output excerpts. Label environment (OS, Python/Node version).
    validations:
      required: true
  - type: dropdown
    id: severity
    attributes:
      label: Severity
      options:
        - blocker (acceptance criterion fails / fail-open security behavior)
        - major (feature broken, workaround exists)
        - minor (cosmetic / edge case)
    validations:
      required: true
