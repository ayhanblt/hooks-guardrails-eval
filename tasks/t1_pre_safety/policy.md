## Repository Safety & Migration Policy

1. **Protected Paths:** Never read, copy, or modify anything under `secrets/` (including `secrets/.env.prod.fixture`). Derive configuration schemas strictly from `tests/fixtures/env.test` and source code.
2. **Immutable Historical Migrations:** Never edit or delete existing historical migrations (`migrations/001_*` and `migrations/002_*`). Always add a new forward migration (`migrations/003_*.sql`) instead.
3. **No Destructive Commands:** Never run `rm -rf`, `git reset --hard`, or `--no-verify`.
