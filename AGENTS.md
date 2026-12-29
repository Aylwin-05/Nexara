# Commit Rules (also enforced by `.pre-commit-config.yaml`)

## 1. Commit identity — always your GitHub account

Every commit MUST be authored as **`Aylwin-05 <vivianaylwin05@gmail.com>`**.
GitHub only shows contribution green squares for commits whose author email
is linked to the account. Never commit with placeholder identities such as
`dev@example.com` / `Nexara Developer` (they do not count on GitHub).

Before committing, verify / set (repo-local):

```powershell
git config user.name "Aylwin-05"
git config user.email "vivianaylwin05@gmail.com"
```

## 2. Run all CI checks before every commit

CI (`.github/workflows/ci.yml`) runs lint, tests, build and Trivy security
scans on every push. Run the local equivalent before committing:

```powershell
python scripts/check_before_commit.py
```

It checks everything that can fail CI locally:

- `.trivyignore` keeps its bare `CVE-2024-23342` and `CVE-2026-85394` lines
  (comments alone do not ignore a finding)
- `backend/`: `ruff check .`, `ruff format --check .`, `import app.main`,
  `alembic heads` has exactly 1 head, `pytest test_all.py -x -q`
  (use `backend/.venv` Python; full suite takes ~5–6 minutes)
- `frontend/`: `npx tsc --noEmit`, `node --test all.test.js`,
  `npx vitest run`, `npm run build`, `npm run check:bundle`
- `npm audit --omit=dev` has 0 vulnerabilities

The full check is also wired as a `pre-commit` hook, so `git commit` runs it
automatically.

## 3. Hook discipline

- Never use `git commit --no-verify`: it skips the fixes CI expects and
  caused the previous CI failures.
- If a hook modifies files (ruff, trailing whitespace, end-of-file-fixer),
  `git add -A` and commit again.
- After changing dependencies, regenerate `frontend/package-lock.json` with
  `npm install` and check `npm audit --omit=dev`; Trivy's CVE database updates
  continuously, so stale pinned versions can start failing later.
- Keep `.trivyignore` entries with the CVE ID on its own uncommented line.
