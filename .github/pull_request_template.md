## What this changes

<!-- What and why, in a few sentences. Link the issue: "Fixes #123". -->

## How it was tested

<!-- The tests added or changed, and anything tried on a real Home Assistant (version, hms-cpap version). -->

## Checklist

- [ ] From a branch of my fork, with signed commits.
- [ ] A bug fix has a test that fails without the fix.
- [ ] `pytest --cov=custom_components/cpapdash --cov-fail-under=80` passes on my machine.
- [ ] Text the user sees is in `translations/en.json`.
- [ ] `version` in `manifest.json` is untouched.
- [ ] No private data anywhere: no real sleep data, health information, serial numbers, names, IP addresses, passwords or tokens.

See [CONTRIBUTING](../CONTRIBUTING.md) for the rules and the required checks.
