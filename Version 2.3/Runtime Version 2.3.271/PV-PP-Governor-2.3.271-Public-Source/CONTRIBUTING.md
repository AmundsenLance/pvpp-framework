# Contributing

Thank you for looking. This is a single-maintainer project with a frozen core, so please read this before writing code.

## What can change

Most of this tree is **frozen by design**: the decision engine, the Gate, the service, the reference pack and issuer, and the connector are pinned by hash, and a
change to them goes through the maintainer's change control, not through an ordinary pull request. Open an issue first and say which behaviour you want changed and
why; expect "no" for the frozen parts. Documentation fixes, tests that expose a defect, and packaging fixes are the most useful contributions.

## Licence of contributions

By contributing you agree that your contribution is licensed under the Apache License 2.0 (`Apache-2.0`), the same as the project, and that you have the right to submit it.
There is no separate contributor agreement.

## Developer Certificate of Origin

Every commit must carry a `Signed-off-by: Your Name <you@example.org>` line (`git commit -s`), which states that you agree to the Developer Certificate of Origin 1.1
(https://developercertificate.org/). Pull requests with unsigned commits will not be reviewed.

## Using AI to write a contribution

If an AI tool wrote any part of a contribution, say so in the pull request. You remain responsible for it, for its licence status and for having run it.

## Tests

`pip install --require-hashes --only-binary=:all: -r release/requirements-beta.txt -r release/requirements-beta-test.txt -r release/requirements-beta-test-mcp.txt` and then `python -m pytest source/tests` from the directory that holds `README.md`. The expected result at this release is 1,363 passed, 11 skipped, 2 failed (two tests of the earlier `SECURITY.md` placeholder state) and no collection errors; see `release/docs/QUALIFICATION_STATUS.md`, section 7. A contribution
that changes behaviour needs a test that fails before the change and passes after it. Do not edit an existing test to make it pass.

## Security

Report vulnerabilities privately as `SECURITY.md` says; do not open a public issue for them.
