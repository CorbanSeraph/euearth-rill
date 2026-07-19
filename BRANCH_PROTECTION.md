# Branch protection for euearth-rill (apply on repo creation)

- `main`: protected. No direct pushes.
- Require a pull request before merging.
- Require review from CODEOWNERS (Corban) — merge blocked without it.
- Require the Throne's review approval (added as a reviewer per PR).
- Require status checks (self-checks) to pass before merge.
- No force-push, no branch deletion on `main`.
- Only Corban holds merge rights.
