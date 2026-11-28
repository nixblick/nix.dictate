# CLAUDE.md — nix.dictate

- Public repo, MIT. Keep winidi's copyright line in LICENSE; new dependencies go into
  THIRD_PARTY.md with their license.
- Nothing personal in the repo: no word lists, recordings, config values, host names or paths of
  our machines. Personal data lives in `~/.config/dictate/` and the recordings dir.
- No secrets in code or docs; API keys only in `~/.config/dictate/config.json` (mode 600).
- Every change: VERSION + CHANGELOG.md, commit, push.
- Test before commit: `.venv/bin/python -m unittest discover -s tests` (green) and a real take (tap hotkey, speak,
  tap) — the log `~/.local/state/dictate/dictate.log` must show `transcribed …`.
- Upstream is remote `upstream` (winidi/dictate). Pull its changes by merge, keep its authorship.
