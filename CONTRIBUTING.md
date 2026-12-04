# Contributing to CpapDash for Home Assistant

This repository is the Home Assistant integration for [hms-cpap](https://github.com/hms-homelab/hms-cpap). What the server records and sends lives in hms-cpap; how Home Assistant shows it (entities, devices, the config flow, the takeover from MQTT) lives here.

## The rules

1. **Work in a fork.** Only maintainers can create branches in this repository. Fork it, work on a branch of your fork, and open the pull request against `main`.
2. **Sign your commits.** `main` accepts signed commits only (GPG, SSH or S/MIME). See GitHub's guide to [signing commits](https://docs.github.com/authentication/managing-commit-signature-verification/signing-commits).
3. **One approving review.** A maintainer reviews and merges. Force pushes and branch deletion on `main` are blocked.
4. **Every check green.** A pull request from a fork runs CI once a maintainer approves the run. Required:
   - `hassfest`: Home Assistant's own validation of the integration.
   - `hacs`: the Marketplace's validation.
   - `tests`: the test suite, with coverage of at least **80% of lines, over the whole integration**.
5. **No private data.** Never commit real sleep data, health information, serial numbers, names, IP addresses, passwords or tokens, in code, tests, fixtures, logs or screenshots. Tests use made-up machines and nights.

## Test on your machine

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest --cov=custom_components/cpapdash --cov-report=term --cov-fail-under=80
```

`requirements_test.txt` pins the Home Assistant release the tests run against. The tests use a fake hms-cpap server (`tests/conftest.py`), so no server, broker or Home Assistant is needed.

## Writing the change

- Follow the style of the code around it, and Home Assistant's [developer documentation](https://developers.home-assistant.io/).
- A bug fix comes with a test that fails without the fix.
- Text the user sees goes in `custom_components/cpapdash/translations/en.json`.
- Leave `version` in `manifest.json` alone; it moves with each release.

## Issues

- **Integration problems** (setup, discovery, entities, the move from MQTT): [open an issue here](https://github.com/hms-homelab/cpapdash-homeassistant/issues) with your Home Assistant and hms-cpap versions and the log lines around it.
- **Data problems** (a night, a figure, a machine): [open it in hms-cpap](https://github.com/hms-homelab/hms-cpap/issues).
- **Security problems:** open an issue that says only that you found one, with no details. A maintainer will contact you.

Remove anything private from logs first.

## License

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
