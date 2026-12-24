# Examples

Walkthroughs of the APEI cycle (Analyze, Plan, Execute, Iterate) on small tasks. The output in them comes from running the code, not from imagination. Each page says at the top what was run, with which versions, and what was not.

| Example | For | What it shows |
|---|---|---|
| [A weakened test, caught](weakened-test-example.md) | Developers | A green build that proves nothing, and three checks that notice |
| [A model that is too good](leaky-model-example.md) | Analysts | A score of 1.00 that comes from a column written after the event |
| [A small site before launch](site-launch-example.md) | People who publish websites | Search, accessibility, and translation problems found without a browser |
| [An API that dies after ten bad requests](debugging-example.md) | Developers | An error message that names the victim, not the cause |
| [A product list that takes three seconds](performance-optimization-example.md) | Developers | The plan clears the obvious suspect |
| [A race test that did not catch the race](testing-strategies-example.md) | Developers | How to force two users to overlap |
| [Three clean scans and five open doors](security-audit-example.md) | Reviewers | Rules that only a test can hold |
| [Express 4 to 5, answer by answer](migration-upgrade-example.md) | Developers | The old version as the specification |
| [A pipeline and a plan, read before they run](cloud-infrastructure-example.md) | People who deploy | Files checked, nothing deployed |
| [The data layer of a todo app](fullstack-app-example.md) | Developers | Ownership tests that types cannot replace |
| [A reviewer built on the Claude API](ai-agent-example.md) | Developers | Failures that look like success; tested without a model |

## How to use them

1. Pick the one closest to your task and read "Analyze". In several of these the first idea about the cause is wrong.
2. Run the skill or prompt it names on your own project.
3. Compare reports: yours should also end with what was not checked.

## Adding one

Run it, then write it. Paste output and shorten it without changing it. Put the date and the versions in the first lines. If a part was not run, say so there and next to the part.
