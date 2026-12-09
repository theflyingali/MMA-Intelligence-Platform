# Phase 2 news source review

Checked 9 December 2026 from the cloud session: each site's live robots.txt, its terms of use (where one exists), its feeds and a sample of its items. Quotes are short extracts. Decision summary: `docs/decisions.md`, 2026-12-09.

Rule applied, as for UFCStats (2026-10-28): reject a source if its terms forbid automated access, aggregation or AI use, or if access needs a bot challenge to be bypassed. Robots.txt rules that block AI agents count as an opt-out from AI use (text and data mining reservation under Article 4 of the EU DSM Directive, relevant because the project is run from the Netherlands).

## Summary

| # | Source | Robots.txt | Terms | Feed or API | Frequency | Language | Verdict |
|---|---|---|---|---|---|---|---|
| 1 | GDELT DOC 2.0 API | n/a (API) | Open data, any use, citation and link required | JSON API, title, URL, date, domain, language (no excerpt) | Continuous (15 min) | 100+ languages, filterable | **Accept** (UFC and PFL coverage, links only) |
| 2 | OKTAGON blog (oktagonmma.com) | `Allow: /` for all, AI agents explicitly allowed | No terms of use page found; "© All rights reserved" | No RSS; `sitemap-blog.xml` plus JSON-LD `BlogPosting` on each page | 1,633 posts, 335 in English; rate unconfirmed | EN, CS, DE, PL, SK (take EN) | **Accept** |
| 3 | RIZIN official news (jp.rizinff.com) | `Allow: /` for all | No terms page found; "All rights reserved" | RSS 2.0 (`/_rss/rss20.xml`, 20 items) | About 3 a week | Japanese | **Accept**, low priority |
| 4 | Cageside Press | Content allowed for `*`; ClaudeBot, anthropic-ai, GPTBot, CCBot and other AI agents blocked | No terms page; "© Copyright 2017-2026" | RSS (`/feed/`, 10 items, about 650-character excerpt, author, `updatePeriod` hourly) | About 2 to 3 a day | English | **Conditional**: title, link and short excerpt for display; never sent to an LLM |
| 5 | YouTube Data API v3 | n/a (API) | Allowed with conditions (see below) | Official API, needs a Google Cloud API key | Per channel | Mixed | **Conditional, second wave** (interviews) |
| 6 | MMA Fighting | Blocks `python-requests`, Scrapy, news-please, ClaudeBot and about 90 other agents | PMC terms forbid AI and crawler access, aggregation, and using content to "train or ground" AI | RSS (`/rss/index.xml`) | Not checked | English | **Reject** |
| 7 | MMA Mania | Same file as MMA Fighting | Same PMC terms | RSS (`/rss/index.xml`) | Not checked | English | **Reject** |
| 8 | MMA Junkie | `/feeds/` disallowed; about 280 agents blocked incl. news-please, anthropic-ai | Gannett terms forbid crawling or scraping and use for "grounding, retrieval augmented generation", and reserve text and data mining under DSM Article 4 | `/feeds/` disallowed | Not checked | English | **Reject** |
| 9 | ESPN MMA | AI agents blocked | Disney terms forbid robots or scripts used to build "any collection of data, data set or database" or AI tools | Not checked | Not checked | English | **Reject** |
| 10 | Sherdog | `Allow: /` | Terms: "agree not to aggregate or collate any of the content ... for use elsewhere" | None found | Not checked | English | **Reject** |
| 11 | PFL news (pflmma.com) | Mostly allowed | Terms forbid anything that "scrapes or aggregates Content", plus spidering and screen scraping | None found | Not checked | English | **Reject** |
| 12 | Bloody Elbow | AI agents blocked | Not readable | Not readable | n/a | English | **Reject**: every request gets a Cloudflare bot challenge (403); getting past it would mean bypassing access controls |

Not reviewed again: UFC.com (UFC terms already rejected on 2026-10-28). Not reviewed: Tapology, MMA Weekly, Fightful, MMA DNA (Dutch), Reddit API. Candidates for a later round if coverage is thin.

## Notes per accepted or conditional source

**GDELT.** "All datasets released by the GDELT Project are available for unlimited and unrestricted use for any academic, commercial, or governmental use of any kind without fee", with a citation and link to gdeltproject.org. We never touch the publishers' sites: GDELT already monitors them. Limit: one request every 5 seconds (enforced; the shared cloud egress was throttled on the second test call, so live field names are from GDELT's docs and a single empty reply, unconfirmed until the laptop run). Caveat: many GDELT hits are articles from publishers rejected above. Proposed rule for the design step: keep them as title plus link to the publisher, and mark them not for LLM use when the publisher opts out of AI (per-source `ai_use` flag, applied by domain).

**OKTAGON.** The friendliest policy found: robots.txt explicitly allows GPTBot, ClaudeBot, CCBot and others. No RSS, so the scraper reads `sitemap-blog.xml` and fetches each new English post once for its JSON-LD (`headline`, `datePublished`, `author`). Sitemap `lastmod` is rewritten for old posts (a 2023 post shows 9 December 2026), so new posts are found by URL, not by `lastmod`. Covers OKTAGON fighters, many of whom are in silver.

**RIZIN.** RSS titles and links are enough; item descriptions are mostly images. Content is largely tickets and promotions, with some post-fight interviews. Matching Japanese titles to silver's English names needs katakana aliases, so expect a low match rate at first.

**Cageside Press.** Covers UFC, PFL and OKTAGON with useful excerpts, and offers an RSS feed. Its robots.txt opts out of AI agents, so excerpts can be shown with a link but must not reach summaries or strengths and weaknesses.

**YouTube Data API.** Public video metadata is "Non-Authorized Data": it may be stored for at most 30 days, then refreshed or deleted. The policies also say "Do not aggregate API Data" except across channels of the same content owner, forbid scraping YouTube, and require the app to have a privacy policy. Transcripts of other people's videos are not available through the API. Workable only for official channels (UFC, PFL, OKTAGON, RIZIN), with a retention job, after the aggregation clause has been read closely. Needs a Google Cloud project and API key from the owner.

## Licensed sources (follow-up, same day)

The owner asked for a licensed source to fill the UFC gap.

| Option | What it gives | Licence for AI use | Cost | Verdict |
|---|---|---|---|---|
| **UFCalendar `/v1/articles`** (API we already license) | Its editorial archive: `title`, `description`, `author_name`, `tags`, `published_at`, `url` in the list; full `body_md` per article. UFC, PFL, OKTAGON, RIZIN, BKFC and ONE. About 5 to 10 bylined articles a day on the blog (28 on the first page, 7 to 9 December): fight analysis, previews, recaps, rankings stories | Fight API terms (last updated 2 December 2026) allow "using it as input to AI-assisted or automated systems that create original content, including hosted AI model APIs", storing it "with no limit on amount or time" and combining it with other sources. Only redistribution of the data itself is forbidden. The endpoint asks to "link back when quoting" | Requests: list pages of up to 50, plus one per article body. About 310 a month at 10 a day, on top of 500 to 700 for the incremental job: over the free 1,000, inside Hobby (30,000, from $19 a month) | **Recommended** |
| SportsDataIO MMA | "Editorial news feeds" (previews, recaps, player updates) | Not published; needs sales contact | Sales quote; trial covers a limited competition | Ask only if UFCalendar falls short |
| AI-licensed news vendors (Dappier, LexisNexis News API, AP, NewsAPI.ai) | General news cleared for AI or RAG use | Sold as AI-cleared, terms on request | Enterprise or opaque pricing | Out of budget for a personal project |
| Guardian Open Platform | Full article text | Terms reportedly ban machine learning and text mining even on free keys (unconfirmed) | Free developer key | Reject: little MMA coverage and likely no AI use |

Two caveats on UFCalendar articles:
- The terms speak of "the data" and never mention articles separately. Get written confirmation from api@ufcalendar.com that article bodies are covered by section 4 (AI input, storage) before an LLM reads them.
- The articles are written from the same records as our stats, so they add analysis and narrative rather than independent reporting or interviews. Article bodies are UFCalendar's own text: store them in bronze for LLM use, but show only the title, description and a link in the app.

`api.ufcalendar.com` is reachable from Databricks serverless, so article ingestion can run as a step of the existing UFCalendar job rather than as an external scraper (decision 2026-10-30).

## What this means for Phase 2

The large English MMA news sites all forbid automated collection and AI use. The plan is: UFCalendar articles as the main licensed text source for LLM features, OKTAGON and RIZIN official news, GDELT for headlines and links from the wider press (links only where the publisher opts out of AI), and Cageside Press for display only. Interviews stay thin until the YouTube second wave.
