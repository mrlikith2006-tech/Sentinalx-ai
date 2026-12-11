# Phase 6 rendered screenshots

Captured on 11 December 2026 at 18:20 IST in Chrome 158.0.8127.109 using the local Next.js development server.
These captures show the public design system, the development login option, all 16 primary routes, a close view of the synthetic graph, and the dashboard at mobile width.
The protected pages display the development mock identity. Protected operational data was unavailable. Pages can display explicitly labeled synthetic fixtures or recorded local research evidence.
The captures show frontend rendering and disconnected or unavailable states. Authenticated service readiness is covered separately in the integration acceptance criteria.

The development server forwarded a React hydration-attribute warning during the initial capture. The public, login and dashboard views rendered, and a fresh loopback check of those pages did not reproduce the warning. Its cause remains unconfirmed.

| Route | Rendered view | Provenance |
| --- | --- | --- |
| `/` | [A clear signal in complex systems. · 1440×900](design-system.png) | Design examples and illustrative values |
| `/login` | [Sign in to your workspace · 1440×900](login-development-preview.png) | Development mock option, before sign-in |
| `/dashboard` | [Security dashboard · 1440×900](dashboard-development-mock.png) | Development mock identity, protected data unavailable |
| `/threat-monitoring` | [Threat monitoring · 1440×900](threat-monitoring-development-mock.png) | Development mock identity, protected data unavailable |
| `/agent-management` | [Agent management · 1440×900](agent-management-development-mock.png) | Development mock identity, protected data unavailable |
| `/behavioral-intelligence` | [Behavioral intelligence · 1440×900](behavioral-intelligence-development-mock.png) | Development mock identity, protected data unavailable |
| `/graph-intelligence` | [Graph intelligence · 1440×900](graph-intelligence-development-mock.png) | Development mock identity, committed synthetic graph |
| `/risk-analysis` | [Risk analysis · 1440×900](risk-analysis-development-mock.png) | Development mock identity, protected data unavailable |
| `/explainable-ai` | [Explainable AI · 1440×900](explainable-ai-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/zero-trust` | [Zero Trust management · 1440×900](zero-trust-development-mock.png) | Development mock identity, protected data unavailable |
| `/mcp-security` | [MCP Security · 1440×900](mcp-security-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/rag-security` | [RAG Security · 1440×900](rag-security-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/privacy-center` | [Privacy Center · 1440×900](privacy-center-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/audit-center` | [Audit Center · 1440×900](audit-center-development-mock.png) | Development mock identity, protected data unavailable |
| `/digital-twin` | [Digital Twin · 1440×900](digital-twin-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/research-lab` | [Research Laboratory · 1440×900](research-lab-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/reports` | [Reports and exports · 1440×900](reports-development-mock.png) | Development mock identity, local recorded or synthetic material where displayed |
| `/settings` | [Administration and settings · 1440×900](settings-development-mock.png) | Development mock identity, protected data unavailable |
| `/graph-intelligence` | [Graph intelligence · 1440×900](graph-canvas-synthetic-fixture.png) | Committed deterministic synthetic graph canvas |
| `/dashboard` | [Security dashboard · 390×844](dashboard-mobile-development-mock.png) | Development mock identity at mobile width |

See the [capture manifest](manifest.json) for timestamps and viewport dimensions and the [frontend guide](../../PHASE6_FRONTEND_GUIDE.md#development-and-production) for reproduction.
