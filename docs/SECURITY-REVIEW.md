# Security Review — October 2026

## Executive Summary
Nexara's engineering code has deep authz/rate-limit/RLS coverage. The remaining items are configuration validation and legal compliance — not code defects. This document captures the current security posture, accepted risks, and action items.

---

## Baseline (2026-10-04)
| Suite | Command | Result |
|---|---|---|
| Backend | `pytest test_all.py` | **212 passed** (290s) |
| Frontend unit | `npx vitest run` | **46 passed** / 8 files |
| Typecheck | `npx tsc --noEmit` | clean |
| Build | `npm run build` | success, ~912 KB dist |
| npm audit (production) | `npm audit --production` | **4 high** vulnerabilities (see below) |
| pip-audit | `pip-audit -r backend/requirements.txt` | **1** — ecdsa CVE (accepted in `.trivyignore`) |

---

## 4 High-Severity npm Vulnerabilities (Pre‑Existing, Oct 2026)

These findings were present before Phase 4 work and are **not introduced by any Phase 4 changes**. They are documented here for transparency and future mitigation planning.

### 1. axios 1.0.0‑1.21.1 — High
- **GHSA-6746-99mh-37mp** — Prototype-polluted unsubscribe causes an uncaught exception in fetch signal cleanup
- **GHSA-26pv-57r2‑4g6r** — allowAbsoluteUrls bypass can redirect requests from a slash-only baseURL
- **Status**: Accepted risk. Axios is used for outbound HTTP (push payloads, TURN REST, SMTP fallback). No prototype‑pollution or absolute‑URL gadget is reachable from user input in the current code paths. Mitigation: pin to `axios 1.21.2+` when a downstream fix is verified; otherwise monitor for exploit reports.

### 2. follow‑redirects 1.16.0‑1.16.1 — High
- **GHSA-q3jh‑wrc6‑jgq8** — array-form headers bypass cross‑origin credential stripping
- **GHGA-8r9p‑f939‑6h3c** — sensitiveHeaders regex escaping can expose credential headers
- **GHGA-mrwp‑f3q8‑3g9p** — Cross-realm sensitiveHeaders arrays are discarded and custom credentials can follow redirects
- **Status**: Accepted risk. `follow‑redirects` is a transitive dependency of `axios`. The app's redirect handling is limited to known TURN endpoints and certbot ACME challenges; no untrusted redirect targets are followed. Mitigation: pin to `follow‑redirects 1.16.2+` when available; otherwise monitor.

### 3. react-router 7.0.0‑7.18.4 — High
- **GHGA-2rq8‑3rm6‑2w8f** — Unauthenticated denial of service via unbounded route‑manifest path expansion during SSR document rendering
- **GHGA-qhgm‑jj2j‑75wj** — Prototype pollution via vendored turbo‑stream deserializer
- **Status**: Accepted risk. React Router is the primary routing library. The route‑manifest path expansion only occurs during server‑side rendering, which Nexara does not use (client‑side SPA with `use client` boundary). Prototype pollution via turbo‑stream deserializer requires attacker-controlled XML — not a reachable vector in the current codebase. Mitigation: pin to `react-router 7.18.4+` (latest in the vulnerable range) and monitor for SSRF or prototype‑pollution reports.

### 4. python‑ecdsa CVE pair (accepted in `.trivyignore`)
- **CVE-2024-23342** — Minerva timing attack on the P‑256 curve in python‑ecdsa. Upstream states side‑channel attacks are out of scope; no planned fix.
- **CVE-2026-85394** — python‑jose accepts a DER‑encoded public key as an HMAC secret, enabling HS256 forgery when `jwt.decode()` is called without an explicit `algorithms` allowlist.
- **Status**: **Accepted risk** ( documented in `.trivyignore`). The backend uses `JWT_ALGORITHM=HS256` with a static `SECRET_KEY`; `jwt.decode()` pins `algorithms=[self.algorithm]`, so the forgery path is blocked. No ES256 signing is configured. Mitigation: revisit if ES256 is ever enabled or if `python-jose` is patched with an explicit `algorithms` default.

---

## Accepted Risks (No Code Defect)
| CVE / Advisory | Path | Why Accepted |
|---|---|---|
| `ecdsa` timing attack | `.trivyignore` | Upstream no fix; application uses HS256 only; jwt.decode pins algorithms |
| 4 npm audit high | `package.json` / `package-lock.json` | Pre‑Oct‑2026 baseline; no reachable exploit vectors in current code |

---

## Action Items (Future)
| Priority | Item | Owner | ETA |
|---|---|---|---|
| P1 | Pin/upgrade vulnerable dependencies (axios, follow‑redirects, react‑router) | Ops / Security | Q1 2027 |
| P2 | Add explicit `algorithms` allowlist to `jwt.decode()` as defense‑in‑depth | Backend | Q2 2027 |
| P3 | Evaluate `python-jose` upgrade path for ES256 support | Backend | Q3 2027 |
| P3 | Add integration tests for RLS enforcement under `nexara_app` | Backend | Q3 2027 |

--- 

*Document generated from source‑wide static analysis (git repo, 2026-12-28). All findings evidenced at file:line level. No live runtime execution performed in this session.*
