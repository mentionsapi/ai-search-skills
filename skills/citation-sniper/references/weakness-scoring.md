# How snipe.py scores cited sources

Every source an AI answer cites gets a weakness score from 0 to 100. A source scoring 30 or more is
"beatable". Each question then gets an opportunity score and a status. These are rules of thumb for
picking which pages to write first. They are not Google's ranking factors.

## Source weakness (per cited URL)

| Signal | Points | How it's detected | Common false positives |
|---|---|---|---|
| Forum / Q&A thread | +40 | reddit, quora, Stack Exchange sites (stackoverflow, superuser, serverfault, askubuntu, mathoverflow, *.stackexchange.com), Yahoo Answers, known forums; hosts starting `forum.`, `forums.`, `community.`, `discuss.`, `boards.`, `answers.`; paths with `/forum/`, `/threads/`, `/questions/`, `/community/`, `/t/` (Discourse), `/r/<sub>/comments/`; Facebook groups; TripAdvisor forum topics | A brand's official support community, which can be the best answer for its own product questions |
| Social post | +35 | facebook, x/twitter, instagram, tiktok, pinterest, threads, linkedin (non-article) | Official brand accounts announcing something |
| Open publishing platform | +25 | medium, dev.to, hashnode, substack, blogspot, wordpress.com, tumblr, hubpages, LinkedIn Pulse | Respected writers who publish on Medium or Substack |
| Dated two or more years ago | +30 (+40 at four years) | The latest year (1990-2039) in the URL path or title, or the page's own `dateModified` / `datePublished` / `<time>` date when the page was fetched (the page date wins) | Evergreen facts that haven't changed; a year that is a product model number |
| About a different topic | +20 (+30 for a listicle) | Fewer than 25% of the question's topic words appear in the source's title and URL. Listicle: title starts with a number ("12 best ..."), "list of", or "best ... of/in 2024" | Short titles with synonyms ("loose-lead walking" for "stop pulling on the leash") |
| Thin page | +20 | Fetched page has under 300 words outside nav/header/footer | Calculators and tools where the tool is the answer; pages that render text with JavaScript (those are skipped when detected) |
| Authoritative reference | -25 | wikipedia, .gov/.edu/.mil and academic hosts, WHO, NHS, CDC, NIH, Mayo Clinic, Cleveland Clinic, Britannica, MDN | None in practice: these are hard to displace for definitions and health or legal facts |
| Video | 0 | youtube, vimeo | Video answers compete for a video slot, not a page slot. Noted, not scored |

## Question status and opportunity

For each question and surface:

1. **no_ai_answer**: `surface_present` is `false`. Google showed no AI answer. That's a different
   opportunity: classic rankings, or a longer version of the question that is more likely to get one.
2. **defend**: your domain is among the citations. Keep the page current; don't spend effort sniping.
3. **snipe** with opportunity 90: an answer exists but cites no web page at all (Google's own shopping
   links don't count). A focused page has an open slot.
4. Otherwise: `opportunity = 0.5 x (weakest source's score) + 40 x (share of beatable sources)`, plus 15
   when only one or two sources are cited (Google has little to choose from). Capped at 100.
   - **snipe**: at least one beatable source (or only 1-2 sources) and opportunity 35 or more.
   - **hard**: everything cited is strong, current and on topic.
5. **failed**: the surface returned no answer (an upstream error). Shown as "no data captured", not as weak
   or strong. Failed calls are refunded.

With `--modes ai_overview,ai_mode`, a question takes its best status across surfaces in this order:
defend, snipe (highest opportunity), hard, no_ai_answer, failed.

## How to read the snipe list

- Sort by opportunity, then sanity-check the top five by hand: open the cited page. Is it really old,
  thin, or off-topic? Drop the ones where it isn't.
- Prefer questions you can answer from real experience or data. A page that only rewrites the cited
  sources rarely displaces them.
- AI answers change between runs, regions and users. One snapshot is a lead, not a measurement. Re-check
  a question before you build a page around it, and again a few weeks after publishing.
- The angle line is a starting point generated from the strongest weakness. Refine it for the user's
  audience; never invent facts to fill it.
