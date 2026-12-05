# Contributing

## Report a token

The most useful contribution is a test report for a token brand. See
"Reporting a token" in [docs/TOKENS.md](docs/TOKENS.md).

## Code changes

- Keep the app offline. No telemetry, no update checks, no remote resources.
- Vendor drivers are loaded only in `dscsigner/worker.py`.
- Never log, store or echo a PIN.
- Never retry a token login automatically.
- Interface text goes in as text (`textContent`), never as HTML.

## Run the tests

The tests use a software token (SoftHSM2), so no hardware is needed.

```
# Ubuntu/Debian: sudo apt-get install softhsm2 opensc
# macOS:         brew install softhsm opensc
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
bash tests/setup_test_token.sh
```

The setup script prints the command that runs the tests. Use the project's
Python (`./.venv/bin/python`) for it.

## Security issues

Do not open a public issue. See [SECURITY.md](SECURITY.md).
