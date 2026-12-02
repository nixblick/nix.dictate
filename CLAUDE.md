# CLAUDE.md — nix.dictate

- Public repo, MIT. Keep winidi's copyright line in LICENSE; new dependencies go into
  THIRD_PARTY.md with their license.
- Nothing personal in the repo: no word lists, recordings, config values, host names or paths of
  our machines. Personal data lives in `~/.config/dictate/` and the recordings dir.
- No secrets in code or docs; API keys only in `~/.config/dictate/config.json` (mode 600).
- Every change: VERSION + CHANGELOG.md, commit, push.
- Test before commit: `.venv/bin/python -m unittest discover -s tests` (green) and a real take (tap hotkey, speak,
  tap) — the log `~/.local/state/dictate/dictate.log` must show `transcribed …`.
- No more upstream merges. winidi/dictate became Brepper (winidi/brepper-dictate) and is AGPLv3 with
  additional terms from commit `15c114e` on. nix.dictate stays MIT on the line up to `082ad90`, the
  last MIT commit, which is fully merged. Remote `upstream` is kept only to watch; never merge,
  cherry-pick or copy code from it past `082ad90`. Ideas from there are rebuilt from scratch.
