# Architecture diagrams

These Mermaid diagrams show the proposed target. Dashed boxes are separate ownership/deployment boundaries; dotted edges are asynchronous or non-production flows. The repository is scaffold-only at this baseline.

## Logical architecture and trust boundaries

```mermaid
flowchart LR
  C[API client / operator UI] -->|TLS REST / WebSocket| G
  subgraph TB1[Untrusted client boundary]
    C
  end
  subgraph TB2[Gateway trust boundary]
    G[FastAPI AI Security Gateway]
    O[Request orchestrator]
    P[Policy decision composer]
    V[Validation and privacy hooks]
    L[LLM provider port]
    G --> O --> V --> P
    P -->|allow only| L
  end
  subgraph TB3[Separate service identities / internal APIs]
    Z[Zero Trust service]
    M[ML risk service]
    R[RAG security service]
    D[Digital twin sandbox]
  end
  P -->|identity / policy| Z
  P -->|risk signal; advisory| M
  V -->|validated retrieval| R
  D -.->|sanitized or synthetic scenarios only| Z
  L -->|provider response| O
  subgraph TB4[Data and event boundary]
    DB[(PostgreSQL)]
    RC[(Redis TTL cache)]
    B[(Event broker / outbox relay)]
  end
  O --> DB
  O --> RC
  O --> B
  B -.-> Z
  B -.-> M
  B -.-> R
```

## Component and data ownership

```mermaid
flowchart TB
  subgraph Backend[Phase 1: backend-owned]
    API[REST / WebSocket transport]
    CORE[Application orchestration]
    PORTS[Typed service ports]
    API --> CORE --> PORTS
  end
  subgraph Security[Agent 2: Zero Trust]
    ID[Identity and session]
    POL[Policy and permissions]
    AUD[Audit and approvals]
  end
  subgraph ML[Agent 3: ML engine]
    RISK[Risk signals and explanations]
  end
  subgraph RAG[Agent 4: Knowledge security]
    RET[Retrieval validation and privacy]
    VEC[(Vector store, owner-selected)]
    RET --> VEC
  end
  subgraph Twin[Agent 5: Digital twin]
    SIM[Isolated simulation]
  end
  subgraph Infra[Backend data infrastructure]
    PG[(PostgreSQL: durable records)]
    REDIS[(Redis: ephemeral state)]
    OUTBOX[Transactional outbox]
    BUS[(Broker: delivery technology TBD)]
  end
  PORTS --> ID
  PORTS --> POL
  PORTS --> AUD
  PORTS --> RISK
  PORTS --> RET
  CORE -.-> SIM
  CORE --> PG
  CORE --> REDIS
  PG --> OUTBOX --> BUS
```
