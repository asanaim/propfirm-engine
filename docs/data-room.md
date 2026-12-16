# Data room index

The 26 items a buyer's diligence asks for (strategic review v3, section
H1), each with its state on 6 Dec 2026, where the evidence is, what is
missing and who supplies it. The review counted 3 done, 7 partial and 16
open on 12 Nov 2026; this index counts **13 done, 8 partial, 5 open**
(D-15.31; items 3, 11 and 14 done on 14 Dec 2026, D-15.94, D-15.91, D-15.92; items 5 and 25 partial on 16 Dec 2026, D-15.109, D-15.112). Every path is in this repository unless marked otherwise.
Review the index at each release and before any sale or licence, with
`OWNERSHIP.md`. The working list of what remains, by who acts, is
`docs/owner-todo.md`.

States: **Done**, the evidence exists and a buyer can check it;
**Partial**, part of it exists, the gap is named; **Open**, nothing yet.
Supplier: who must act next (owner, counsel, a third party, or the code).

## 1. Ownership

| # | Item | State | Evidence | Missing, and who |
| --- | --- | --- | --- | --- |
| 1 | Written chain of title for code, designs and brand | Partial | `OWNERSHIP.md`: one human contributor (the owner), every commit counted and attributed, AI tools named; no other contributor, so no assignment is due. The statement for signature, `docs/sale/statement-of-title-draft.md` (D-15.108) | Counsel sets the form; the owner signs it (owner, counsel) |
| 2 | Licence file or proprietary notice | Done | `LICENSE` (proprietary, all rights reserved) | |
| 3 | Third party licence inventory with a scan | Done | Python: `docs/licences-python.md`, `scripts/licences.py`, CI fails on a licence not accepted, no copyleft (D-15.20, D-15.21). Browser apps: `portal/scripts/third-party-notices.mjs` and `backoffice/scripts/third-party-notices.mjs` fail the build on a licence not permissive and write `public/third-party-notices.txt`. Container images: `docs/licences-images.md` lists every pinned image with its program's licence, base system and who distributes it (a test fails on an image not listed); the weekly CI run lists every package inside each image with its licence (Syft, `scripts/image_licences.py`, artefact `image-licences`) (D-15.94) | Counsel confirms the reasons, and the source offer if the operator ever hands built images to others (counsel) |
| 4 | Record of AI tools and the ownership terms of their output | Partial | `OWNERSHIP.md`, "AI tools": Claude models named per commit; the owner's statement that no other AI tool produced material (13 Nov 2026); Anthropic's consumer and commercial terms on output summarised for counsel (D-15.108) | The owner confirms it in the signed statement (item 1); counsel's view on copyright in AI-assisted work where the buyer is (owner, counsel) |
| 5 | Trademark search and filing; domain on a transferable account | Partial | `brand/` holds the marks. `docs/sale/trademark-plan.md`: a knockout screen on 16 Dec 2026 found no "pipridge" mark; classes 9, 42 and 36; national filings (Bangladesh is not in the Madrid system); fees (D-15.109) | The official searches, the filings and the domain in the owner's registrar account (owner, trademark agent) |
| 6 | Secret scan over the full history | Done | `scripts/history_secrets.py`, weekly in CI; reviewed findings in `security/history-accepted.json` (D-15.20) | |

## 2. Code

| # | Item | State | Evidence | Missing, and who |
| --- | --- | --- | --- | --- |
| 7 | Build and deploy from an empty server by a third party | Partial | `deploy/install.sh` and runbook `deploy/README.md`; rehearsed from an empty Docker host in 148 s (D-15.30, section 10 of the runbook) | The same run by someone other than the developer, on a real server with public DNS (third party) |
| 8 | Test report and coverage | Done | CI on every pull request: 1,889 Python tests on 6 Dec 2026, plus the two apps' suites; line and branch coverage 91.02%, floor 91% in `pyproject.toml` (D-15.29) | |
| 9 | Independent code review and penetration test | Open | Before it, in CI on every pull request: an access sweep of every route (no token, a trader's token; D-15.104), static analysis and the scans in `README.md`, "Security scans" (dependencies, bandit, secrets, image). The scope to send for quotes: `docs/sale/pentest-scope.md` (D-15.110) | Both, by an independent firm, with no high finding left open (third party) |
| 10 | Load test after the indexing fix | Partial | In process: `scripts/load_probe.py`, 6 Dec 2026 (1,600 accounts on one symbol, p99 19.17 ms; 5,000 accounts on 30 symbols, p99 27.00 ms). End to end, acceptance test 6's tool: `python -m propfirm.service.loadtest` (stream to journal commit, a second engine on its own schema; `deploy/README.md`, section 11). Development sandbox, 14 Dec 2026, 5,000 accounts on 30 symbols: median 8.0 ms, p99 65.6 ms, slowest 117.8 ms, after the live publishing fix that the tool found (p99 was 645 ms; D-15.95) | The run on the production server; it passes at a 99th percentile of 100 ms or less (D-15.97) (owner) |

## 3. Documents

| # | Item | State | Evidence | Missing, and who |
| --- | --- | --- | --- | --- |
| 11 | Architecture document, data dictionary, API reference, decision records | Done | Architecture as built: `docs/architecture.md` (processes, data flow, stores, trust boundaries; 14 Dec 2026, D-15.91). Data dictionary: `docs/data-dictionary.md`, 147 tables, generated from the code and checked in CI. API reference: `docs/api-reference.md` and `docs/api/openapi.json`, 318 operations, each with its own description, generated and checked in CI. Decisions: `docs/decisions.md`. Design: `docs/functional-outline.md` (M01, module map) | Keep `docs/architecture.md` in step with the Compose files at each release (code) |
| 12 | Runbooks: deploy, backup and restore, incident, feed outage, purge, key rotation, leaver | Done | Deploy, update, backup, restore, rollback, first owners: `deploy/README.md`. `docs/runbooks.md` covers incident, price feed outage, keys and secrets. Purge of licensed prices: `README.md`, "Twelve Data". Leaver: `README.md`, "Staff directory" | Incident records in the Office (D-15.102); stored secrets can be sealed again under a new key (D-15.101); monitoring on the host and from outside it are in place (D-15.96, D-15.97) |
| 13 | Operator manual for the Office | Done | `docs/office-manual.md`: signing in, tiers, desks and every permission, each page and settings card with who sees it, daily work by desk. A test fails when a page, card or permission is added without it | Screenshots for the data room (owner) |
| 14 | Trader terms, privacy and risk disclosure templates, marked as drafts | Done | Drafts for counsel, written from what the software does and keeps (14 Dec 2026, D-15.92): `docs/legal/terms-draft.md`, `docs/legal/privacy-draft.md`, `docs/legal/risk-disclosure-draft.md`, each opening with a draft notice (checked by `tests/test_legal_drafts.py`); the operator's details in `{BRACES}` and the operator's decisions marked `[CHOICE]`. Funded trader agreement: `config/contracts/funded-agreement-v1.txt` to `v4.txt`, marked draft outside the sandbox. Policy pages are published and versioned from the Office (rule AC10) | Counsel settles each text for the operator's company, countries and law (counsel) |

## 4. Independence

| # | Item | State | Evidence | Missing, and who |
| --- | --- | --- | --- | --- |
| 15 | Repository, domain, hosting, email, feed, KYC and processor accounts opened by or transferable to the buyer | Partial | `docs/sale/accounts.md`: each account, who should hold it and how it moves; confirmed by the owner (D-15.105, D-15.107) | Each account opened and its holder named; none is opened yet (owner) |
| 16 | Brand, countries, payment methods, products and legal text changeable without code | Done | From the Office, under the two person rule: brand tokens (D-15.18), country gating, payment and withdrawal methods (D-14.25), products and prices (`README.md`, "Change products, prices and switches"), policy pages (AC10), languages (D-15.23). Firm name and governing law are empty by design, for the buyer | |
| 17 | Sandbox mode and demo data for a buyer's own trial | Done | `README.md`, "Demo data"; `PROPFIRM_SANDBOX` | |

## 5. Evidence

| # | Item | State | Evidence | Missing, and who |
| --- | --- | --- | --- | --- |
| 18 | Feed trial report | Open | The connector and its trial counters and report exist (`README.md`, step 6a) | The 12 day trial on a paid key, step 6b (owner pays the key; code runs it) |
| 19 | Evidence run metrics: pass rates, detector results, latency, uptime | Open | The measuring is in place: price to decision time, price age, API answers and service availability in Prometheus, 30 days (D-15.96) | Stage 3 of the review, after the feed trial; uptime from the outside checks (UptimeRobot, D-15.97) once the operator has made them (owner) |
| 20 | Restore drill record | Done | `deploy/restore.sh` ends with `python -m propfirm.service.verify`: the hash chain and a full replay. Rehearsal, 6 Dec 2026: backup, volumes emptied, restore in 11 s, 3,641 journal records, chain intact, replay identical; install and checks after it in 79 s in all (D-15.31) | Repeat on the staging server for gate G1 (code) |
| 21 | Security scan history and decision register | Done | CI runs on GitHub (every pull request and weekly); `docs/decisions.md` | |

## 6. Commercial and legal

| # | Item | State | Evidence | Missing, and who |
| --- | --- | --- | --- | --- |
| 22 | Financial model the buyer can rerun | Done, not in this repository | `model_v3.py`, written for strategic review v3 | Place it in the data room; it is in neither this repository nor the project's documents (owner) |
| 23 | Price and terms sheet for sale and for licence; handover scope and length; warranty limits | Partial | `docs/sale/terms-sheet-draft.md`: licence and sale, prices before and after the evidence run, handover, acceptance, warranty limits; confirmed by the owner (D-15.105, D-15.107) | Counsel writes it into the sale and licence contracts (counsel) |
| 24 | Counsel's opinion on the seller's capacity to sell and on export of the software | Open | Facts, questions and the Bangladesh Bank rules on service export proceeds, for counsel: `docs/sale/counsel-brief.md`, section 2 (D-15.111) | Gate G0 (counsel) |
| 25 | Sale agreement: IP assignment, title warranty, handover milestones, payment against milestones | Partial | Heads of terms for a licence agreement and a sale agreement, from the confirmed terms sheet: `docs/sale/agreement-outlines-draft.md` (D-15.112) | The agreements written by counsel (counsel) |
| 26 | Tax treatment of the proceeds and receipt through a bank | Open | Questions and the current ICT tax exemption (to 30 June 2027) for the tax adviser: `docs/sale/counsel-brief.md`, section 3 (D-15.111) | (counsel, tax adviser) |

## 7. The data room's folders

What goes in each folder when the room is opened to a buyer. Everything
from the repository is taken at one tagged revision, named in the room.

| Folder | Contents | From |
| --- | --- | --- |
| 01 Ownership | `LICENSE`, `OWNERSHIP.md`, signed title statement, trademark and domain records | repository; owner |
| 02 Licences | `docs/licences-python.md`, both apps' `third-party-notices.txt` from a build | repository; build |
| 03 Code | Read access to the repository at the tag; CI history | GitHub |
| 04 Architecture | `docs/functional-outline.md`, `docs/data-dictionary.md`, `docs/api-reference.md`, `docs/api/openapi.json`, `docs/decisions.md`, `CLAUDE.md` | repository |
| 05 Operations | `deploy/README.md`, `docs/runbooks.md`, `README.md` | repository |
| 06 Security | CI scan results, the full history secret scan, penetration test and code review reports | GitHub; third party |
| 07 Evidence | Rehearsal and restore records (`deploy/README.md`, section 10), load probe results, feed trial report, evidence run report | repository; runs |
| 08 Product | `docs/backoffice-spec.md`, `docs/office-manual.md`, demo instructions, screenshots | repository; owner |
| 09 Legal templates | `config/contracts/`, policy page drafts | repository |
| 10 Commercial | Strategic review v3, `model_v3.py`, price and terms sheet | the project's documents; owner |
| 11 Legal | Counsel's opinion, draft sale agreement, tax note | counsel |

Licensed prices (Twelve Data) never enter the room (`CLAUDE.md`, data
licensing); a buyer's trial runs on synthetic prices in the sandbox.

## 8. What a buyer can check alone

```
uv run pytest --cov                              # tests and coverage (PostgreSQL and Valkey: README)
uv run python scripts/licences.py                # Python licences against the accepted list
uv run python scripts/history_secrets.py         # secrets in every committed version
uv run python scripts/api_reference.py           # the API reference matches the code
uv run python scripts/data_dictionary.py         # the data dictionary matches the code (DATABASE_URL)
uv run python scripts/load_probe.py --accounts 5000 --symbols 30
deploy/install.sh --rehearsal ...                # an install on their own empty server
```
