# AI Daily Dashboard

Automated daily intelligence system that collects external feeds across topic streams, summarizes them with an LLM, and publishes structured digests to an interactive web dashboard and email newsletter.

## Language

**Channel**:
An independent topic stream (such as `ai`, `pdp`, or `design`) with its own **Feed** list, category taxonomy, editorial rules, email inclusion flag, and output **Digest**.
_Avoid_: Topic, tab, pipeline, script

**Feed**:
An external RSS or Atom source subscribed by a **Channel**.
_Avoid_: Source URL, endpoint, blog

**RawArticle**:
A single unprocessed item fetched from a **Feed** before AI selection and summarization.
_Avoid_: Entry, raw item, post

**Digest**:
The validated, normalized daily JSON summary produced for a single **Channel**, consumed by the web dashboard and **EmailDelivery**.
_Avoid_: Report, output, payload

**SeenUrlStore**:
The rolling 7-day per-**Channel** URL index (`public/data/seen_urls.json`) used by **DigestPipeline** to filter already-published articles and skip LLM calls when a **Channel** has no new articles.
_Avoid_: Dedup cache, url log, history file

**DigestPipeline**:
The single deep module responsible for turning a **Channel**'s **Feed**s into a validated **Digest**, updated **SeenUrlStore**, and **FeedHealthReport** on disk.
_Avoid_: Fetcher, scraper, worker, service

**FeedHealthReport**:
The JSON health snapshot (`public/data/feed_health.json`) recording per-**Feed** fetch status (`ok`, `empty`, `error`), article count, latency, error details, and per-**Channel** run status (`updated`, `unchanged`, `error`) across active **Channel**s.
_Avoid_: Health log, rss status json, ping report

**EmailDelivery**:
The single deep module responsible for loading one or more **Channel** **Digest**s, rendering the combined HTML newsletter, and dispatching it across a **MailTransport** seam.
_Avoid_: Mailer, sender, email script, notification service

**ChannelManifest**:
The exported JSON contract (`public/data/channels.json`) listing all active **Channel**s and their display metadata, generated from the backend registry and consumed by the web dashboard.
_Avoid_: Config json, metadata file, channel index

**FocusProfile**:
The user-editable JSON context (`public/data/focus.json`) storing active projects and current blockers configured from the dashboard UI, injected into **InspirationSynthesizer** and **WeeklySynthesizer** prompts with zero extra API calls.
_Avoid_: User settings, preferences file, prompt config

**Spark**:
A single structured inspiration card produced under a fixed thinking lens, linking back to the **Digest** items that triggered it and proposing a concrete 15-minute micro-experiment.
_Avoid_: Idea, tip, insight card

**InspirationBrief**:
The daily JSON collection (`public/data/inspirations.json`) of **Spark**s synthesized across active **Channel**s, consumed by the dashboard inspiration view and **EmailDelivery**.
_Avoid_: Inspiration payload, sparks json

**InspirationArchive**:
The rolling JSON history (`public/data/inspirations_history.json`) retaining up to 14 daily **InspirationBrief**s in reverse chronological order, used for cross-day anti-repetition prompting and dashboard history browsing.
_Avoid_: History log, spark cache, backup json

**InspirationSynthesizer**:
The deep module responsible for reading active **Channel** **Digest**s and **FocusProfile** to synthesize a validated **InspirationBrief** (and update **InspirationArchive**) across a **Summarizer** seam.
_Avoid_: Idea generator, brainstormer, prompt script

**WeeklyBrief**:
The Sunday JSON synthesis (`public/data/weekly_brief.json`) distilled from up to 7 days of **InspirationArchive**, capturing 3 cross-day hidden themes and 1 concrete 2-hour weekend micro-project.
_Avoid_: Weekly report, Sunday digest, recap json

**WeeklySynthesizer**:
The deep module responsible for reading **InspirationArchive** and **FocusProfile** on Sundays (or when forced) and synthesizing a validated **WeeklyBrief** across a **Summarizer** seam.
_Avoid_: Weekly job, recap script, Sunday generator
