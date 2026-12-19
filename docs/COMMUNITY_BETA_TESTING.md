# Community beta testing guide

This guide is for invited testers helping improve Orinoco before a wider release. The aim is to find real-world usability, reliability, compatibility and safety problems while keeping customer accounts, credentials and production services protected.

## Before you start

- Test only against the beta instance and dedicated Discord test guild supplied by the project owner.
- Never connect a real customer Game Panel account, production server, production Discord guild or production bot.
- Use synthetic accounts and disposable game servers. Do not use valuable worlds, paid add-ons or data you cannot afford to lose.
- Do not paste passwords, API keys, bot tokens, recovery codes, private messages, customer information or raw logs into a report.
- Do not deliberately load-test, flood commands, probe other testers' accounts or attempt destructive actions unless the test owner has explicitly arranged a controlled test.
- Record the beta version/source commit shown by the test owner. Moving beta tags can change; do not assume every tester is running the same build.
- If you encounter a security or privacy issue, stop testing that area and report it privately to the project owner rather than posting exploit details publicly.

## What to test

### 1. Getting started and everyday use

- [ ] Container starts and the web interface becomes available.
- [ ] Sign-in, sign-out and session behaviour are understandable.
- [ ] Chat works across a new conversation and a returning conversation.
- [ ] Orinoco gives a clear response when it is busy, unavailable or taking longer than usual.
- [ ] Restarting the disposable instance does not unexpectedly lose persistent data.
- [ ] Error messages explain what the tester can do next without exposing internal secrets.

### 2. Welsh and English

- [ ] Start a conversation in Welsh and check that the response is naturally Welsh.
- [ ] Start a conversation in English and check that it stays in English.
- [ ] Switch language explicitly during a conversation.
- [ ] Try ordinary Welsh/English code-switching.
- [ ] Record awkward wording, mistranslations or cases where the language changes unexpectedly.

### 3. Discord

- [ ] Public commands appear in `/help` and their descriptions are understandable.
- [ ] The help response is delivered privately where configured and is easy to refer back to.
- [ ] Mention-only channels do not answer ordinary messages.
- [ ] Orinoco responds when mentioned in an allowed channel.
- [ ] Direct-message support behaves as documented.
- [ ] A slow request receives a useful acknowledgement and then one final response.
- [ ] A failed request does not produce duplicate or contradictory replies.
- [ ] A user cannot see another test user's private conversation or account information.

### 4. Game Panel and game-server support

- [ ] Account linking gives clear instructions and reports invalid credentials safely.
- [ ] Only servers belonging to the linked synthetic account are visible.
- [ ] A status answer is current, or clearly says when status could not be checked.
- [ ] Unknown or stale status is not presented as fact.
- [ ] Troubleshooting questions are not mistaken for simple status lookups.
- [ ] Unsupported actions are clearly refused and are not silently attempted.
- [ ] Try representative Minecraft and Rust questions; flag invented versions, unsupported claims or outdated information.

### 5. Knowledge and answer quality

- [ ] Ask common hosting questions and compare answers for consistency.
- [ ] Check whether Orinoco distinguishes verified information from a best-effort explanation.
- [ ] Flag outdated prices, game versions, installation steps or product information.
- [ ] Check that uncertain answers say what could not be verified rather than guessing.
- [ ] Where a knowledge-base answer is shown, check that its source and freshness make sense.

### 6. Performance and reliability

- [ ] Note unusually long response times, repeated retries or requests that never finish.
- [ ] Note whether the web interface or Discord becomes unresponsive during slow model inference.
- [ ] Report unexpected restarts, queue delays or resource warnings shown by the admin.
- [ ] Do not create artificial high-load conditions unless the owner has scheduled a controlled test.

## Reporting a problem

Use the private beta feedback channel or the reporting route supplied by the project owner. One report per distinct problem is best. Search existing reports first so duplicates can be linked rather than recreated.

Copy this template:

**Title:** Short description of what went wrong

**Beta build / source commit:** As supplied by the test owner

**Area:** Web chat / Discord / Game Panel / game support / Welsh / English / performance / other

**Severity:**  
- Blocker — beta cannot be used safely or a serious privacy/security boundary may be broken.
- High — a major feature is unusable or data appears incorrect in a way that could mislead users.
- Medium — a feature works inconsistently or has a significant usability problem.
- Low — cosmetic issue, typo or minor inconvenience.

**Steps to reproduce:**
1. 
2. 
3. 

**Expected result:**

**Actual result:**

**Time observed (include timezone):**

**Correlation ID / diagnostic reference:** Include it if Orinoco displayed one. Do not include credentials or message contents.

**Frequency:** Once / sometimes / every time

**Impact:** What could the tester not do, or what was confusing?

**Evidence:** Sanitised screenshot or short description only. Remove usernames, server addresses, customer data and secrets.

## What to do when something looks serious

Stop repeating the test if it appears to expose another user's data, perform an action without consent, reveal a credential, or affect a non-disposable service. Do not investigate further or share the details in a public channel. Contact the project owner privately with the time, beta build and correlation ID if available.

## How Orinoco diagnostics should help

A tester's report and the application logs are complementary evidence:

- The tester supplies the user-visible symptom, steps and expected behaviour.
- Orinoco diagnostics supply the matching timestamp, correlation ID, component, stage, severity and exception class where available.
- Admin performance data supplies bounded timing and resource measurements.
- Maintainers use these together to reproduce the issue, add a regression test, fix it and verify the fix on a new beta build.

Diagnostic exports must remain redacted. Do not collect or attach prompts, generated replies, private messages, uploaded documents, memories, session values, API keys, bot tokens or raw provider payloads. A correlation ID is a reference for an authorised maintainer to locate the relevant safe event metadata; it is not a substitute for a reproduction report.

## Feature-specific acceptance

Some capabilities may still be under review or behind default-off feature flags. Test them only when the project owner confirms that the exact beta build includes the feature and provides the corresponding staging instructions. In particular, staff grants, shared FAQ retrieval, Ask Orinoco support preflight and recurring Discord status posts must not be assumed available merely because they appear in the roadmap or documentation.

For those features, use the detailed acceptance checklists in [Discord staging runbook](DISCORD_STAGING.md). Keep all optional or privileged features disabled unless the owner has explicitly enabled them for that test session.

## Tester feedback loop

The project owner will triage reports, link duplicates, classify severity and decide whether a code change is needed. A fix is not considered verified just because the issue disappears on one tester's machine: it should have a regression test where practical and be checked against the exact new beta build. Please include whether the issue is still reproducible after an update.
