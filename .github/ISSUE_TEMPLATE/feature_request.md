name: Feature or contract proposal

description: Propose a new capability or a change to a shared contract
labels: [enhancement]
body:
  - type: markdown
    attributes:
      value: |
        New features stay inside the proposing owner's area. **Shared
        contracts** (`backend/contracts/`, event envelopes, API surfaces)
        require a documented proposal and recorded approval from Codex and
        all affected producer/consumer owners *before* implementation —
        see `AGENTS.md` and `backend/contracts/v1/README.md`.
  - type: textarea
    id: proposal
    attributes:
      label: Proposal
      description: What, why, and which owner area it belongs to.
    validations:
      required: true
  - type: dropdown
    id: contract-impact
    attributes:
      label: Contract impact
      options:
        - none — owner-internal change
        - additive, backward-compatible within v1
        - breaking — requires versioned proposal and approvals
        - new contract surface
    validations:
      required: true
  - type: textarea
    id: alternatives
    attributes:
      label: Alternatives considered
    validations:
      required: false
