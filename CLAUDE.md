@AGENTS.md

# Claude Code entry point

The import loads the shared repository instructions. Keep engineering policy in
AGENTS.md; do not maintain a second contradictory copy here. Use CONTRIBUTING.md
for verification and STATUS.md for implementation claims.

- Omit the client's default commit trailer, PR footer and session link. The Git
  metadata rules in AGENTS.md take precedence and CI rejects the trailer.
- A cloud checkout can be shallow and can preset `GIT_AUTHOR_*` and
  `GIT_COMMITTER_*`. Correct both before the first commit.
- Do not add local credentials, MCP connections, hooks or permissive tool settings
  as setup shortcuts. The publication check refuses shared files under `.claude/`.
