# Main branch protection

This document describes the required GitHub configuration for Orinoco's default `main` branch. It is an operator checklist, not an enforcement mechanism; GitHub repository administrators must apply and verify the settings.

## Required rules

Create a branch protection rule or repository ruleset targeting the exact branch `main` with:

- Require a pull request before merging.
- Require at least one approving review from someone other than the author.
- Dismiss stale approvals when new commits are pushed.
- Require approval of the most recent reviewable push where supported.
- Require branches to be up to date before merging, or use a merge queue.
- Require the successful Python test suite, dependency/security audit, CodeQL analysis and container build/configuration/service smoke checks. Use the exact check names shown by the repository's current Actions runs.
- Require conversation resolution.
- Block force pushes and branch deletion.
- Do not allow routine administrator bypasses. If an emergency bypass is necessary, record the reason in the pull request or incident record.

If GitHub offers ruleset status checks by workflow, configure the required checks against the current workflow names and verify a deliberately failing test cannot merge.

## Dependency-lock automation

The dependency-lock workflow must not commit directly to `main`. It should compile and audit the three hash-locked dependency files, then open or update a bot-owned pull request. That PR receives the same review and required CI gates as other changes.

The automation branch is `automation/dependency-locks`. It may be updated by the workflow using a force-with-lease only because it is a dedicated bot-owned proposal branch; it must never target `main` directly.

## Verification checklist

After configuring the rule:

1. Confirm the `main` branch is shown as protected.
2. Confirm the repository ruleset or branch protection rule is active and targets only `main`.
3. Open a harmless test pull request and verify merging is blocked until review and all required checks complete.
4. Push a new commit to the test PR and verify stale approval is dismissed.
5. Confirm a failing required check blocks merging.
6. Run the dependency-lock workflow manually and verify it creates or updates a PR instead of pushing to `main`.
7. Remove any temporary test PR and document the final settings.

## Current audit status

The 18 December 2026 audit found `main` unprotected and no repository rulesets configured. The GitHub integration used for this development session cannot administer branch protection, so this configuration remains an administrator action. Do not treat the documentation change or green CI as evidence that the rule has been enabled.
