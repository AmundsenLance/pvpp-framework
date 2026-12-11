# Security policy

**Supported version:** 0.9.0b2 (the Governor 1.0 Beta) only. There is no support for any other version or for any fork.

## Reporting a vulnerability

Please report a suspected vulnerability **privately**. **Do not open a public issue** and do not post details publicly before there has been time to fix them.

Contact: **[owner to supply]**   (this line must name a private channel before this repository is published; the release check refuses to publish while it is a placeholder)

Include: the version (`pip show pvpp-governor`), your platform, what you did, what you expected, what happened, and the smallest input that shows it. Do not send real
credentials or real personal data.

## What to expect

This is a single-maintainer project and the maintainer's reply is on a best-effort basis. This policy does not guarantee a response time, a fix or a release date. A
confirmed vulnerability will be fixed in a new Beta release where that is possible, and described in the release notes of that release, with credit if you wish.

## What this Beta is, and is not

The Beta runs in **advisory mode only**: it never blocks a call and it is **not a safety system**. A report that "the Governor did not stop an action" describes the
documented behaviour, not a vulnerability. The known limits are listed in `release/docs/BETA_LIMITS.md`; a report is in scope when it shows one of the following that
the limits do not already list: a call that is changed, delayed or dropped by the connector in advisory mode; a way to make the Gate release or settle an effect
for a request that was not authorised; one unit's data shown to another unit's caller; a way to read or change the Gate's stores or keys without the operating system
permission that should be needed; a flaw in how the pinned dependencies are installed or described.

## Review status

The code and the tests were written and run by the same author (an AI model, Claude, under the owner's direction): **author-run, non-independent.** No independent
security review has been done. Do not treat the absence of a report as evidence of absence of flaws.
