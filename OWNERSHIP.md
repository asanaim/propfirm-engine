# Ownership record

Facts a buyer's lawyer needs to trace title to this repository. Counts are
read from the git history of `main` on 6 Dec 2026 and are updated when the
record is reviewed. Legal conclusions are not drawn here; they belong to
the owner's lawyer (decision D-13.16 in `docs/decisions.md`).

## Owner

| Item | Value |
| --- | --- |
| Owner and copyright holder | Sayed Naim (GitHub account `asanaim`) |
| Licence | Proprietary, all rights reserved (`LICENSE`) |
| Repository | `github.com/asanaim/propfirm-engine`, private |
| First commit | 29 Oct 2026 (`87e9f70`, repository skeleton) |
| Brand | the name "pipridge" and the assets in `brand/` |

## Human contributors

| Person | Role | Commits on `main` |
| --- | --- | --- |
| Sayed Naim | Owner. Set every requirement and decision, reviewed and merged every pull request | 183 merge commits (182 as "Sayed Naim", 1 as "asanaim"), 125 of them merging a pull request; 67 other commits as "asanaim" |

No other person has committed to this repository.

## AI tools

| Tool | Provider | Used for | Evidence |
| --- | --- | --- | --- |
| Claude (models Claude Opus 5.5, Claude Sonnet 5.5 and Claude Fable 5.2), through Claude Code and the Claude apps | Anthropic | Writing code, tests, documentation and specifications to the owner's instructions; research; the brand name screen and the logo, built as vector outlines with no font | All 218 non-merge commits carry a `Co-Authored-By: Claude` line (212 Opus 5.5, 4 Sonnet 5.5, 2 Fable 5.2); 151 of them are authored as "Claude", 67 as "asanaim". 15 merge commits between branches are authored as "Claude" |

Other AI tools: none produced material. The owner stated on 13 Nov 2026
that no AI tool other than Claude produced material in this repository.
The signed statement of title repeats this
(`docs/sale/statement-of-title-draft.md`).

AI tools used for review only (they read the code; none of their text is
in the repository):

| Tool | When | What it did | What followed |
| --- | --- | --- | --- |
| Gemini (Google, web app) | Dec 2026 | Four audit passes: engine, apps, tests, configuration | Each finding checked with a failing test; confirmed ones fixed by Claude in pull requests 191 to 195 |
| DeepSeek (API) | planned | A repeat of the four passes | Same: verified, then fixed by Claude |

For counsel: sending the code to these services for review is a
disclosure of confidential code to a third party; their terms on input
data are part of data room item 4.

### The provider's terms on output (for counsel)

- Claude through Claude Pro and Claude Code under an individual plan falls
  under Anthropic's Consumer Terms of Service (effective 8 Oct 2025 when
  read on 16 Dec 2026). Section 4: Anthropic assigns to the user its
  rights in Outputs, if any, subject to the user's compliance with the
  terms.
- Anthropic's Commercial Terms (API, Team and Enterprise) state that the
  customer owns its Outputs and assign Anthropic's rights in them.
- Neither says whether an Output is protected by copyright where the
  owner or a buyer is; that is counsel's question (data room item 4).

## Points for the buyer's review

1. Nearly all code and text in this repository was produced with an AI
   tool, directed and accepted by the owner. Whether and how far such
   material is protected by copyright differs between jurisdictions, and
   the AI provider's terms of service govern rights in its output. Both
   are for the owner's lawyer to confirm in writing.
2. Third party software is used under its own licences: Python packages in
   `pyproject.toml` and `uv.lock`; browser packages in the
   `public/third-party-notices.txt` that each app's build writes
   (`portal/`, `backoffice/`).
   The Python list with each licence is `docs/licences-python.md`; CI
   and each web build refuse a licence that is not accepted. The data
   room index is `docs/data-room.md`.
3. Fonts: only free fonts under the SIL Open Font License are used. The
   logo and wordmark are vector outlines and contain no font.
4. Market data: synthetic prices only. Licensed prices (Twelve Data) are
   held only while subscribed and are not part of the repository
   (`CLAUDE.md`, data licensing).
5. No employee, contractor or third-party developer has contributed, so no
   assignment of rights from such a person is needed. This changes if one
   joins: each then signs an assignment before their first commit.

## Keeping this record

- Reviewed at each release and before any sale or licence.
- A new contributor, human or tool, is added before their first merged
  change.
