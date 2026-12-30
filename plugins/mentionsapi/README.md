# MentionsAPI: Live AI Answer Checks

Ask the question your buyers ask, and see what the AI engines answer. For each engine you get whether your brand is named, its position, the pages the answer cites, and whether one of them is yours.

Covers ChatGPT, Claude, Gemini, Perplexity, Google AI Overviews, Google AI Mode, Microsoft Copilot and Grok.

## What you can ask

- "Does ChatGPT name Acme CRM when people ask for the best CRM for a small sales team?"
- "Google's AI answer cites my competitor's guide. What do I change on my page to be cited instead?"
- "Build the AI visibility report for our client Acme CRM, for these five questions."
- "I'm pitching Acme Roofing on Thursday. How do they stand in AI answers next to Globex and Initech?"

## What's inside

| Skill | What you get | Credits |
|---|---|---|
| `check-my-brand` | A verdict per engine for one question | 15 to 165 |
| `win-a-citation` | Who is cited today, why, and the rewrite for your page | 85 |
| `client-report` | A report page for a client, question by question | 165 per question |
| `pitch-snapshot` | One page on a prospect next to its competitors | 165 per question |

It also connects the MentionsAPI server, whose tools cover past results, scheduled watches, share of voice, trends and the most cited pages in a topic.

## Setup

1. Install the plugin.
2. Connect MentionsAPI when Claude asks, and sign in or create an account. There is no API key to copy.

## Cost

MentionsAPI is a paid service. New accounts get 300 free credits with no card, enough for a first check with any of these skills. After that, plans are on the [pricing page](https://mentionsapi.com/pricing). The skills state the cost and wait for your yes before spending credits. If an engine fails to answer, you are not charged for it.

## What it sends

The plugin contains no scripts and no hooks. It connects to one server, `https://api.mentionsapi.com/mcp`. A check sends the question, the brand name, the country and, if you give it, your website's domain. If you set up a watch, it also sends the webhook address and signing secret you provide. MentionsAPI stores questions and results with your account so you can read them later. To compare pages, the `win-a-citation` skill asks Claude to read the public pages involved with its own web tools.

See the [privacy policy](https://mentionsapi.com/legal/privacy).

## Limits

AI answers change between days, places and people, so one check is a snapshot. Being named is not the same as being recommended, and nobody can guarantee a citation.

## Help

Setup and troubleshooting: [mentionsapi.com/docs/mcp](https://mentionsapi.com/docs/mcp). Support: support@mentionsapi.com. Security: security@mentionsapi.com.

MentionsAPI is an independent service. It is not affiliated with, endorsed by or sponsored by Anthropic, OpenAI, Google, Microsoft, Perplexity or xAI.
