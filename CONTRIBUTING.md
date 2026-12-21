# Contributing to FlareGuard

Thank you for considering a contribution. FlareGuard is a verification system, so changes to the classification engine, the security controls, and the protocol content need more care than other changes. This guide explains how to make a change that can be merged.

## Ground rules

- Open an issue before starting anything larger than a small fix, so the approach can be agreed first.
- Report security issues privately. Do not open a public issue for them. Contact the maintainer through the email address on the GitHub profile.
- Every change needs its test or documentation update in the same pull request.

## Local setup

Requirements: Python 3.12 and Git.

```bash
git clone https://github.com/pallantipranathi-max/flareguard.git
cd flareguard

python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # Windows: Copy-Item .env.example .env
alembic upgrade head
python -m data.seed
```

For local work, `ENVIRONMENT` stays `development`. You need only `OPERATOR_USERNAME` and `OPERATOR_PASSWORD_HASH` to sign in to the dashboard.

## Running the checks

Run these before every commit. CI runs the same checks, and a pull request cannot merge while any of them fails.

```bash
ruff check .
ruff format --check .
bandit -ll -r app mcp_server
pip-audit -r requirements.txt
pytest --cov=app --cov=mcp_server --cov-fail-under=90
```

To fix formatting and simple lint issues automatically:

```bash
ruff format .
ruff check --fix .
```

Do not disable a lint rule or a security finding to make a check pass. If a finding is a false positive, explain why in the pull request and add a narrow, commented exception.

## Branches

Create a branch for each change, named by its type and purpose:

- `feat/short-description`
- `fix/short-description`
- `docs/short-description`
- `chore/short-description`

Do not commit directly to `main`.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/):

| Type | Use for |
|---|---|
| `feat:` | A new capability |
| `fix:` | A bug fix or a security fix |
| `test:` | Tests only |
| `refactor:` | A change that does not alter behavior |
| `docs:` | Documentation only |
| `chore:` | Tooling, dependencies, or CI |

Rules:

- One logical change per commit, with its test or documentation update.
- The subject line is in the imperative mood and under 72 characters.
- The body explains the reason for the change, not only what changed.
- Do not commit empty commits or formatting-only commits.
- Do not describe a change as fixed unless the commit contains the fix and a test or runtime check that proves it.

## Changes to the classification engine

The rules and thresholds in `app/engine/classifier.py`, `app/engine/persistence.py`, `app/engine/spatial.py`, and `app/core/config.py` determine verdicts. A change to them must:

1. State the change and its reason in the pull request description.
2. Include tests for the boundary cases it affects, including the value on each side of the threshold.
3. List any existing verdicts that change, and explain why each change is correct.
4. Be reviewed by a second person before merge, where one is available.

## Changes to security code

Changes to authentication, authorization, CORS, rate limiting, secret handling, security headers, input limits, or container configuration require:

1. A test that proves the new behavior, and a test that proves the old unsafe behavior is refused.
2. A runtime check described in the pull request: the command, the environment, and the observed status codes.
3. No new secret, credential, or default password in the code, the tests' fixtures excepted. Test fixtures must be clearly marked and must not reach production settings.

## Data and protocol content

- Label synthetic data, fixtures, and approximate geometry as such, in the file and in `data/README.md`.
- Do not present approximate boundaries as official survey data.
- Protocol text must be traceable to its source. Cite the document and page for each statement, and say when a statement is a summary.
- Do not add content from an unverified source.

## Dashboard changes

- Keep every element ID and endpoint the inline script depends on. `tests/test_ui_dashboard.py` checks these.
- Never write server text into the page without escaping it with `esc()`.
- Do not add a credential or an automatic sign-in to the page.
- Do not add a new external host without updating the Content-Security-Policy and explaining why.

## Pull request process

1. Push your branch and open a pull request into `main`.
2. Complete the description using the template below.
3. Wait for the CI checks to pass.
4. Address review comments with new commits. Do not force-push over a review that is in progress.
5. Merge only when CI is green and at least one review has been completed, where a reviewer is available.

### Pull request template

```markdown
## Summary
One or two sentences on what changed and why.

## Type of change
- [ ] Feature
- [ ] Fix
- [ ] Security
- [ ] Engine or classification
- [ ] Documentation
- [ ] Tooling or CI

## How it was verified
- Commands run, and their results:
- Runtime checks, if any (command, environment, observed status codes):

## Verdicts affected
None, or a list of verdicts that change and why.

## Checklist
- [ ] Tests added or updated, and passing locally
- [ ] `ruff check .` and `ruff format --check .` pass
- [ ] `bandit` and `pip-audit` report nothing new
- [ ] Commit messages follow Conventional Commits
- [ ] Documentation updated where behavior changed
- [ ] No secrets, credentials, or real operator data in the diff
```

## Code style

- Follow the formatter and linter configuration in `pyproject.toml`. Line length is 100.
- Keep functions focused. Prefer explicit names over comments that explain unclear code.
- Use type hints on public functions.
- Return explicit, consistent error responses. Do not return stack traces to clients.
- Log identifiers and outcomes. Never log passwords, tokens, API keys, or full request bodies.

## License

By contributing, you agree that your contribution is licensed under the MIT License in `LICENSE`.