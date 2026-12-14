# Reading default_stack.py results

## What each surface gives

| Surface | MentionsAPI call | What it returns | Used for |
|---|---|---|---|
| ChatGPT (live) | `/v1/check` mode `chatgpt_live`, 35 credits | The brands it named, in answer order (`brand_entities`), a ~250-character excerpt around your product, cited pages, pages it found while searching (`retrieved`, with `cited` true/false), the search sub-queries | Default pick = first tool named. Your position in that list. |
| ChatGPT model API + web search | `/v1/ask` provider `openai`, `web_search: true`, about 80 credits | The full answer text and its citations | Default pick = first package its code installs or imports, mapped to a product. Falls back to the first tool named when there is no code. |

`/v1/check` does not return the full answer, so code choices can only be read from the `/v1/ask` answers.

## Definitions

- **Default pick:** the tool a developer would end up with if they followed the answer. Live: first tool named.
  Model API: first install/import. If an answer installs two products (e.g. `resend @react-email/components`),
  the first one counts and the rest are listed under "Code uses".
- **Named at #N:** position of your product in the named list (live) or in the order of first mention plus code
  packages (model API).
- **No answer captured:** the surface failed (refunded). Never count it as "not named".
- **Found but not cited:** pages ChatGPT read while searching but didn't cite. These are the nearest wins: a
  better code sample or a fresher date there can turn them into citations.

## Package mapping

`references/packages.md` maps packages to products. Your product and competitor names are also matched inside
package names (`acme-mail-node` counts for Acme Mail). Pass `--package pkg=Product` for anything else. Unmapped
packages appear under "Other packages installed"; check them before saying a competitor won.

## How to talk about it

- It's a sample of a few answers. Say "in 3 of 4 tasks", never "75% of the time".
- Live ChatGPT and the model API are different products. Report them separately.
- Don't claim why a tool was picked. Point at the cited pages and the readiness issues as places to look.
- The useful follow-ups: the third-party tutorials and comparison pages that keep getting cited (is your product
  listed, with a working code sample?), and the framework tasks you lost (is there a guide for that framework?).
