# Day Trader Skill — provenance

- Source: https://github.com/Jakeschincariol/day-trader-skill
- Commit: `3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd` (2026-10-20), MIT (see LICENSE)
- Installed unmodified into `.claude/skills/` (project scope). Verify: `sha256sum -c third_party/day-trader-skill/SHA256SUMS`

| Skill | Installed | Reason |
|---|---|---|
| trader-scanner, trader-news, trader-entry, trader-exit | yes | ad-hoc research; closed-bar logic is sound |
| trader-timemachine, trader-budget, trader-risk, trader-alerts | yes | sizing / limits / replay cross-checks |
| trader-broker | **no** | an order path through an MCP server whose paper/live choice is an environment variable; Falcon has its own paper-only gate |
| trader-analyst, trader-pelosi | **no** | irrelevant to scalping |

Do not update by copying from upstream without repeating the audit in `docs/ASSESSMENT.md`.
