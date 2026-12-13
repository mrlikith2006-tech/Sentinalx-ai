"""Secret scanning and secure repository configuration checks.

Local defensive scanning complementing the CI gitleaks job in
``.github/workflows/security-scan.yml`` (which scans full git history on
schedule/main and the PR range on pull_request).

Coverage:
- HEAD tree scan via Yelp ``detect-secrets`` (all maintained plugins).
- High-signal pattern scan across ALL git revisions via ``git grep``.
- Eight secure-configuration checks (env templates, gitignore, fixtures,
  Docker/compose, GitHub Actions, research artifacts, frontend config,
  tracked sensitive files).

All reported values are masked or hashed — raw secret material is never
written to reports or committed artifacts.
"""
