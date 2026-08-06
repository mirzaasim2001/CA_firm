# Licensing

**Short version: there is nothing here that constrains you.** Every dependency is
permissively licensed. You can sell this, host it as SaaS, or ship it to clients
without any copyleft or commercial-use obligation on your own code.

That is a direct consequence of going standalone. The earlier Frappe-based
architecture carried two real constraints; both are gone.

---

## Current stack

| Component | Licence | Constraint |
| --- | --- | --- |
| FastAPI | MIT | None |
| Uvicorn | BSD-3-Clause | None |
| asyncpg | Apache-2.0 | None — patent grant included |
| Pydantic | MIT | None |
| pdfplumber | MIT | None |
| openpyxl | MIT | None |
| anthropic (SDK) | MIT | None — but see API terms below |
| PostgreSQL | PostgreSQL Licence | None (BSD-like) |
| pgvector | PostgreSQL Licence | None |
| Next.js / React | MIT | None |
| Tailwind CSS | MIT | None |

No GPL. No AGPL. No source-available or "fair-code" licences. Nothing that
triggers on distribution, and nothing that triggers on network use.

You do not need to publish your source, offer it to users, or license your own
code under any particular terms.

---

## What went away, and why it mattered

Two components in the previous architecture would have blocked commercialisation:

**n8n — Sustainable Use Licence.** Not open source. Permitted use is *"your own
internal business purposes"* only; distributing it commercially or hosting it as
a paid service required buying a commercial licence. This would have been a hard
blocker on selling the product. Removed — deadline reminders and scheduled jobs
belong in the API service anyway.

**ERPNext and Frappe HR — GPLv3.** Strong copyleft. Running them as a hosted
service was fine (GPLv3 has no network clause), but *shipping* an instance to a
client would have been distribution, and any custom Frappe app installed into the
bench would have been a derivative work required to be GPLv3. Removed.

The old analysis recommended keeping AI modules as separate REST services
precisely to stay outside that copyleft boundary. Going standalone made the
question moot — there is no boundary to stay outside of now.

---

## The two things that still apply

**1. Anthropic API terms.** The `anthropic` SDK is MIT, but *using the API* is
governed by Anthropic's commercial terms, not by a software licence. Relevant if
you resell: check the usage policies and commercial terms for what you may build
and how you may describe it. This is a service agreement question, not an
open-source one.

**2. Trademarks.** Unrelated to code licensing. Don't name your product after
anyone else's mark or imply endorsement. Your product needs its own name.

---

## If you add dependencies

The clean position above is worth protecting. Before adding anything, check its
licence — the categories that would cost you:

- **AGPL** (e.g. Grafana, MongoDB SSPL-adjacent tools, some workflow engines) —
  triggers on *network use*, so it reaches you even in pure SaaS.
- **GPL** — triggers on distribution; fine for SaaS, fatal for on-prem shipping.
- **Source-available / "fair-code"** (n8n, Elastic, Redis 7.4+ under RSAL) —
  often forbids hosting as a service outright.
- **Non-commercial-only datasets or models** — easy to miss when adding
  reference material to the knowledge base.

Permissive (MIT / BSD / Apache-2.0 / PostgreSQL / ISC) is always safe.

One to watch specifically: **Redis changed licence at 7.4** (RSALv2/SSPLv1). If
you add caching or a job queue later, use Valkey (BSD) or Redis ≤ 7.2, not
current Redis.

---

*Not legal advice. The licences are stated accurately as read from the packages,
but have counsel review before you commercialise.*
