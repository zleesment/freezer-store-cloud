---
name: security-change-procedure
description: >-
  Mandatory procedure for any security work: changing or reviewing who may do what
  (passwords, tokens, signatures, passes, keys, permissions), cryptography, anti-misuse
  limits, or vulnerability research. Use for the maintenance/technician approval path
  and any similar authorization flow. Requires an end-to-end audit, fixing every
  weakness found, and tests for both unauthorized and genuine requests.
---

# Security change procedure

## Scope
Applies when work touches authentication, authorization, credentials, signing,
crypto, rate/abuse limits, or vulnerability research. Do not skip steps or split the
work to avoid them.

## Steps
1. **Map the whole path.** Trace the approval flow from entry to effect: every
   endpoint, background job, UI action, store/API call and DB write that can start,
   approve, or carry out the action (e.g. maintenance request -> technician approval
   -> pass/token issue -> execution). List each check and where it is enforced.
   Use `rg` for every route/handler/caller; do not audit only the named file.
2. **Audit each hop** against this checklist:
   - Authentication missing, optional, or skippable (alternate route, method, header).
   - Authorization: identity bound to the specific resource/freezer/site; no IDOR;
     role checked server-side, not trusted from client input.
   - Tokens/passes/signatures: verified fully (signature, expiry, audience, scope,
     single use/replay); constant-time compare; no default/hardcoded secrets.
   - State: approval cannot be forged, skipped, reordered, or reused; check-then-act races.
   - Input: validation, injection, mass assignment, client-supplied "approved" fields.
   - Limits: rate/attempt limits and lockouts exist and cannot be bypassed.
   - Errors/logs: no secret leakage; failures deny by default (fail closed).
3. **Record findings** (path, weakness, impact) in the Kata issue before fixing.
4. **Fix all weaknesses found**, not just the reported one. Prefer maintained
   libraries over custom crypto; never invent primitives. Deny by default. Do not
   weaken the fake store or edit protected files (`acceptance/`, `docs/features/`,
   `docs/store-api.md`) to pass tests.
5. **Test both sides**, in `tests/`, on the fake store with a controlled clock:
   - Unauthorized: no credential, malformed, wrong technician, wrong resource,
     expired, tampered, replayed, role-escalation, and each bypass found in the audit
     -> must be rejected with no side effects.
   - Genuine: a legitimate technician request succeeds end to end, including the
     normal pass lifecycle.
   Each fixed weakness gets a regression test that fails without the fix.
6. **Verify**: `make test`, `make lint`, `make acceptance` pass (apart from known failures in AGENTS.md).
7. **Report**: update README/architecture docs if behavior changed; comment on the
   issue with path map, findings, fixes, and test evidence. Never put secrets in comments.

## Invariants
- Every state-changing hop enforces authorization itself; no reliance on upstream hops.
- Unauthorized requests change nothing.
- Genuine technician flow still works.
- No residual known weakness left unreported.
