# Signs of a generated interface

Each sign is fine when it was chosen for a reason. Together, without a reason, they say that nobody decided anything. Our list comes from reading generated pages and from [Anthropic's prompting notes for Opus 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5), which names some of them (cream backgrounds, italic accent words, numbered section labels, monospace labels, pill buttons). It is a list of habits, not a measurement.

## Layout

| Sign | Instead |
|---|---|
| Hero with a badge, a two-line slogan, two buttons, and three feature cards below | Open with the product doing its job: a real screen, a real result, a price, a search field |
| Everything in a card with border, shadow, and the same radius | Headings, space, and alignment. Keep cards for things that can be moved, opened, or compared |
| Every section centered, with the same height and spacing | A left edge that holds the page together. Change the rhythm where the content changes |
| Three or four equal columns because the grid has them | As many as there are things to say, sized by importance |
| A dashboard that opens with four number tiles | The question people come with. A number needs a comparison: before, target, or limit |
| Sidebar, top bar, and tabs for five pages | One kind of navigation |

## Type and color

| Sign | Instead |
|---|---|
| Purple to blue gradient, glowing blobs, glass panels | The colors of the brand or the subject; flat surfaces |
| Cream page, large serif title, one word in italics | A typeface chosen for the content, tested with real headings |
| Black page with one neon accent, for any product | Dark because of the place of use, or a real dark theme next to a light one |
| Gradient text in headings | Size and weight |
| Small capitals with wide spacing above every heading, "01 / 02 / 03" | Leave it out. Number only what has an order |
| Monospace for labels, to look technical | Monospace for code, ids, and figures in columns |
| Gray text on gray, 12px, for everything that is not a title | Three text colors that pass 4.5:1, body text of 16px |

## Details

| Sign | Instead |
|---|---|
| An icon in a tinted rounded square beside each heading | Icons where they are faster than the word, all from one set |
| Emoji as icons | One icon set, or none |
| A colored bar on the left edge of a card | Use it for a state such as "error", or not at all |
| Everything lifts on hover and fades in on scroll | Movement for what can be pressed, and for what changed |
| Pills for buttons, tags, inputs, and tabs alike | Different things look different |
| Invented logos, quotes with full names, "10,000+ happy teams" | Real evidence, or a marked gap |
| Words such as "seamless", "effortless", "unlock", "supercharge" | What it does, for whom, how fast |

## Code that gives it away

- A theme file with colors that nothing uses, next to hex values in the components.
- The same twelve classes copied into nine places instead of one component.
- `z-50` and `!important` to win against its own styles.
- Comments that describe the markup (`{/* Hero section */}`).
- Only the full, happy state exists.

## A test before handing over

Cover the logo and the product name. Could a competitor use this page unchanged? If so, go back to the content and name the one thing that only this product can show.
