# Blocked sites: keeping an AI that reads the web away from unsafe pages

Related: [Privacy for LLM systems](privacy-for-llm-systems.md) (the privacy boundary this builds on).

## What this is and why the project needs it

A model that can search the web or open a link reads text written by strangers, and it may act on that text. A page
can hide instructions in it (a **prompt injection**) that tell the model to send your data to an address the
attacker controls. Other pages are traps for the people behind the model: phishing pages, or data brokers that
collect personal details. Agent Stack's chat front end, Open WebUI, is its one web reader, so the project keeps
that reader away from known-bad sites. This file explains how site blocklists work, where they fall short, and what
the project does. It does not repeat the privacy boundary; see the file linked above.

## The ideas, built up from zero

**A blocklist is a visitor list at a building's front desk.** Picture an office with a guard. A **deny list** says
"these people may not come in; everyone else may." An **allow list** says "only these people may come in." The
two look alike but behave in opposite ways, and mixing them up is the most common mistake in this area.

**Hostnames and subdomains.** A web address names a server, its **hostname**, such as `x.webhook.site`. Hostnames
read right to left: `site` is the top, `webhook.site` is a registered name, and `x` is a **subdomain** that the
owner of `webhook.site` can create freely. Lists usually fold subdomains into their parent: one entry
`webhook.site` also blocks `x.webhook.site`. That keeps lists short, because an attacker can make a million
subdomains but only one parent name. The project's policy file says the same: a site covers its subdomains.

**Why these four kinds of site.** The project's policy file groups them:

- **Request catchers** log every request sent to them. A hidden instruction can tell a model to fetch an address
  like `https://<catcher>/?q=<your data>`. The fetch itself carries the data out. The data leaves even if the model
  never shows the page. This is a **data-exfiltration** path, and it is why the first list exists.
- **Tunnels** put a private machine on a public address. They serve the same purpose for an attacker.
- **Phishing sites** copy a real sign-in page to steal what you type.
- **Data brokers** (people-search sites) sell names, addresses and phone numbers. A model that searches freely may
  gather personal data about people, including the owner.

**Where the lists come from.** The project ships two hand-written lists (request catchers and tunnels: 40 sites;
people-search sites: 38). It downloads two public lists: **Phishing Army**, which merges several phishing feeds, and
**Hagezi's Threat Intelligence Feeds** (TIF, mini version), which covers malware, phishing, scams and
command-and-control servers. A third public list, URLhaus's hostfile, now answers 410 Gone ("this page was removed
for good"), so the project does not use it.

**False positives.** Public lists sometimes name a shared platform whole. Phishing Army listed `docs.google.com`;
blocking it would block every Google Doc, although only some documents are bad. The project keeps a **keep list**
of shared platforms (Google, GitHub Pages, Weebly and others). An entry that exactly matches one is dropped from a
downloaded list. The list's entries for their subdomains (for example `evil.weebly.com`) stay.

**The cost of matching.** Open WebUI checks each search result's hostname against each blocked entry, one after
the other. It parses every entry each time. Work grows in step with the list's length, so doubling the list roughly
doubles the delay. The building analogy stops working here: a guard with a printed list can scan it quickly, but
this matcher re-reads the whole list for each visitor.

**Worked example.** Measured with Open WebUI 0.12.3's own matcher on the reference machine, with 5 results per
search:

| Entries | Time per search |
|---|---|
| 25,000 | 0.83 s |
| 50,000 | 1.67 s |
| 124,279 | 4.09 s |

From 25,000 to 50,000 entries the time doubles (0.83 s to 1.67 s). At 124,279 it is about five times the 25,000
figure (0.83 s times 5 is 4.15 s; measured 4.09 s). So a phishing list of 124,201 sites would add about 4 s to every
search. That is why only the first 25,000 sites go into the search filter by default.

**The other filter has a size limit.** Page fetches use a second filter, set through an environment variable, a
named setting passed to a program when it starts. Windows allows at most 32,767 characters in one such variable.
The project budgets 24,000 characters for it, which held 1,219 sites on the reference machine. The variable is
read once, when Open WebUI starts, so changing it means a restart.

**Where enforcement can and cannot happen.** A blocklist only works where something checks it:

- **Open WebUI's two filters** (web search and page fetch) run inside the stack. They can refuse.
- **Claude's web search** in Claude Desktop, claude.ai and Claude Code's `WebSearch` runs on Anthropic's servers.
  The request to the site comes from there, so nothing on this PC can filter it.
- **Claude Code's `WebFetch`** runs on this PC and obeys deny rules in its settings. The rules are a setting the
  owner edits, and the same session can read and change that file. They stop `WebFetch` only, not `curl` in a shell.
- **Protective DNS** is a machine-wide layer. **DNS** (Domain Name System) turns a hostname into an address; a
  protective resolver refuses to answer for known-bad names, for every app on the PC.
- **Chrome's `URLBlocklist` policy** blocks listed sites in Chrome, including Claude in Chrome.

## Rules of thumb and typical numbers

| Point | Figure | Source |
|---|---|---|
| Request catchers and tunnels shipped | 40 sites | memory/state.md item 38 |
| People-search sites shipped | 38 sites | memory/state.md item 38 |
| Phishing Army size on 2026-11-08 | 144,330 listed; 124,201 after folding subdomains and applying `keep:` | memory/state.md item 38 |
| Hagezi TIF mini | about 190,000 sites; off by default | memory/state.md item 38; `policy/web-filter.yaml` |
| Search filter time | 0.83 s at 25,000, 1.67 s at 50,000, 4.09 s at 124,279 | memory/state.md item 38; memory/lessons.md, 2026-11-08 |
| Search filter default size | `web_filter.max_sites: 25000` | `machines/_defaults.yaml` |
| Page-fetch filter size | about 24,000 characters, 1,219 sites | memory/state.md item 38 |
| Windows limit for one environment variable | 32,767 characters | `scripts/stacklib/webfilter.py` comment |
| Chrome `URLBlocklist` entries exported | at most 1,000 | `scripts/stacklib/webfilter.py` |
| Search filter refresh by the tray | every 10 minutes, no restart | memory/state.md item 38 |
| Downloaded lists refresh | `web_filter.refresh_hours`, default 24 | `machines/_defaults.yaml` |
| Claude Code `*.` WebFetch rule | works from Claude Code 2.1.172 | `.claude/skills/claude-security-audit/scripts/audit.py` |

Rule of thumb: keep any list that a matcher scans one entry at a time under a few tens of thousands of entries, and
put the long lists where lookups are cheap (a DNS resolver).

## Common misconceptions and edge cases

- **"An entry without `!` is just another blocked site."** In Open WebUI 0.12 an entry without `!` reads as an
  allow-list entry, and then every other site is blocked. The project writes only `!site` entries.
- **"Blocking a host stops the model learning about it."** It does not. The filter drops results and refuses to
  open pages. A user can still paste the name, or a page the model did read can mention it. The model is not told
  "this name is bad."
- **"Blocking `docs.google.com` is the same as blocking a bad document."** It is not. Blocking works by host, so
  it blocks all documents. That is why the keep list exists.
- **"A subdomain exception works."** Open WebUI has no exceptions. A site whose parent domain is blocked stays
  blocked, even if the owner marks it "never block" (user guide, Blocked sites).
- **"DNS blocking and URL blocking are the same."** DNS blocking sees only hostnames and applies to every app
  on the PC. URL blocking, as in Chrome's policy, applies to one app and can match paths. A DNS block cannot tell
  one page on a host from another.
- **"A downloaded list is safe to take as is."** Check it for shared platforms first (see above).
- **"Claude Code's deny rules protect the stack."** They are advice on the client. They match the host `x` only;
  subdomains need a second rule, `WebFetch(domain:*.x)`.

## How the project uses it

- **Policy file:** `policy/web-filter.yaml` holds the `keep:` list and the four lists (`exfiltration`,
  `data_brokers`, `phishing`, `threats`). Shipped lists carry their sites; downloaded lists carry a URL and their
  licence terms.
- **Code:** `scripts/stacklib/webfilter.py` downloads, caches and merges the lists, fills Open WebUI's two filters,
  and exports rules.
- **Profile section:** `web_filter:` in `machines/<HOST>.yaml`, with defaults in `machines/_defaults.yaml`. Keys:
  `enabled`, `block`, `allow`, `exfiltration`, `data_brokers`, `phishing`, `threats`, `refresh_hours`, `max_sites`.
- **Tray:** Settings > Blocked sites. The installer has a feature, **Blocked sites (web filter)**, and a setup step
  `web_filter`.
- **Commands:** `stack.py web-filter check <site>`, `status`, `refresh` and `export`. `export` writes Claude Code's
  `WebFetch` deny rules and a Chrome `URLBlocklist` `.reg` file; the owner applies both.
- **Claude side, report only:** `/claude-security-audit` reports `WEB-BLOCKLIST-RULES` (WebFetch deny rules missing),
  `WEB-DNS` (no protective resolver found) and `WEB-SERVER-SIDE` (Claude's own web search cannot be filtered here). It
  changes nothing, in line with AGENTS.md rule 9: the stack does not build enforcement for clients outside its
  privacy boundary.
- **What is left out and why:** Hagezi TIF is off by default because its size makes every search slower; protective
  DNS covers it instead. URLhaus is left out because its hostfile is gone. Only part of the phishing list fits in
  the search filter, because of matching cost.

The decision and the options turned down are in [DECISIONS.md](../design/DECISIONS.md) (2026-11-08, PR #61). The
details are in `memory/state.md` item 38 and the owner's steps in the user guide, section "Blocked sites".

## What we found

- 2026-11-08: Open WebUI treats an entry without `!` as an allow-list, and compares each host with every entry in
  turn. Measured times are in the table above ([memory/state.md](../../memory/state.md), item 38).
- 2026-11-08: Phishing Army named `docs.google.com` whole, which led to the keep list.
- 2026-11-08: URLhaus's hostfile answered 410 Gone.
- 2026-11-08: the reference machine had no protective DNS on its adapters (read-only check that day).
- Not verified (state.md, item 38): the live tray and Open WebUI with the filter, a web search through Open WebUI
  (web search was still off), the Settings group's look, and the `.reg` import into Chrome.

## Open questions

- Would a faster matcher, for example one that looks hosts up in a set, let the whole phishing list fit? Open WebUI
  decides this, not the project.
- Should the owner set protective DNS on the reference machine? State.md says to "consider" it.
- How much do the lists stop in practice? No catch rate has been measured; source not recorded.
- Does the Chrome `.reg` import work as expected, and does the 1,000-entry cap leave out sites that matter?

## Sources and further reading

| Source | What it gives |
|---|---|
| `memory/state.md`, open item 38 | Measurements, list sizes, what was and was not verified |
| `memory/lessons.md`, bullets dated 2026-11-08 | Allow-list semantics, matching cost, platform false positives, URLhaus 410 |
| `policy/web-filter.yaml` | The lists, the `keep:` list, licence notes |
| `scripts/stacklib/webfilter.py` | Budgets, limits, export code |
| `docs/manuals/user-guide.md`, "Blocked sites" | Owner-facing steps |
| `.claude/skills/claude-security-audit` | The three Claude-side checks |
| [Privacy for LLM systems](privacy-for-llm-systems.md) | The privacy boundary |
| Phishing Army (https://phishing.army/) | Public phishing list |
| Hagezi dns-blocklists (https://github.com/hagezi/dns-blocklists) | Public threat lists |

## Changes

- 2026-12-05: first version.
