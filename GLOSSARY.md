# AI Daily Dashboard

Automated daily intelligence system that collects external feeds across topic streams, summarizes them with an LLM, and publishes structured digests to an interactive web dashboard and email newsletter.

## Language

**Channel**:
An independent topic stream (such as `ai` or `pdp`) with its own **Feed** list, category taxonomy, editorial rules, and output **Digest**.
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

**DigestPipeline**:
The single deep module responsible for turning a **Channel**'s **Feed**s into a validated **Digest** on disk.
_Avoid_: Fetcher, scraper, worker, service

**EmailDelivery**:
The single deep module responsible for loading one or more **Channel** **Digest**s, rendering the combined HTML newsletter, and dispatching it across a **MailTransport** seam.
_Avoid_: Mailer, sender, email script, notification service

**ChannelManifest**:
The exported JSON contract (`public/data/channels.json`) listing all active **Channel**s and their display metadata, generated from the backend registry and consumed by the web dashboard.
_Avoid_: Config json, metadata file, channel index
