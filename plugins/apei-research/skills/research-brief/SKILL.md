---
name: research-brief
description: Runs a research task from the decision behind the question to a brief with the answer first. Use when comparing tools or vendors, checking a contested claim, preparing a recommendation, or turning interviews, surveys, or support tickets into findings.
argument-hint: "[question or folder with material]"
---

# Research brief

A long list of links is not research. The reader has to decide something and wants to know what to do, how sure you are, and what could prove you wrong. Work toward that from the first minute.

**Skip this skill** for a fact that one official page answers: open the page, answer, link it. Skip it too when the choice can be undone in an afternoon; trying both is cheaper than a brief.

## 1. Fix the decision before you search

Write three lines. Show them to the user only if one of them is a guess:

- **Decision**: what will be done differently depending on the answer, by whom, and until when.
- **Answer that would change it**: "If B costs more than 400 a month at our volume, we stay with A."
- **Enough**: what evidence would let you stop. Spend more where the choice costs money, safety, or trust.

If no answer would change the decision, say so. That is the most useful result you can deliver early.

## 2. Go to the source of each claim

| For the claim | Go to | It will not tell you |
|---|---|---|
| What is allowed, defined, or priced | The law, the standard, the vendor's own page, with its date | How it works out in practice |
| What the product does | Source code, changelog, documentation of the version in question | What breaks at your size |
| That something works | The study itself: who, how many, compared with what | Whether you are like the people in it |
| What goes wrong | Issue trackers, incident reports, court files, people who left | How often it goes right |
| What people say | Forums, reviews, social posts | Anything on its own; use it to find words and leads |

**Read sideways.** When you do not know a site, leave it and look for what others say about it before you read on. In a Stanford study, fact checkers did this and judged better and faster than historians and students, who stayed on the page and were taken in by logos and footnotes ([10 fact checkers, 10 historians, 25 students](https://news.stanford.edu/stories/2017/10/fact-checkers-outperform-historians-evaluating-online-information)).

**Search against yourself.** For your favorite answer, search for "problem", "lawsuit", "deprecated", "migrated away from", and the name of the strongest rival. Give this as much time as the search that found the favorite.

**Count origins, not pages.** Ten articles that repeat one press release are one source. Follow each number back until nobody cites anybody. If the chain ends at "according to experts", the number has no source. Two sources are independent when each would have found out if the other were wrong.

**Write down two dates**: when it was published, and what period it describes. A report from this year on data from 2021 is about 2021. Prices, laws, model names, and version numbers need a source from the last weeks.

## 3. Keep a ledger while you read

For each claim that the answer rests on: the claim in one sentence, the source with link and date, the exact words or figure, what speaks against it, and one of three labels:

- **Read**: I opened the source and it says this.
- **Inferred**: it follows from things I read; name them.
- **Not found**: I looked there and there, and found nothing. Never write "does not exist".

Save the text of key pages. Pages change, and `quote-check` needs the text.

## 4. Interviews, surveys, and tickets

Count before you interpret, and keep every count traceable.

1. Give each interview or ticket an id. Read about ten and note what they are about in the people's own words.
2. Make a short list of themes from that. Define each in one line with one example that belongs and one that does not.
3. Go through **all** items and note the ids under each theme. An item can have several themes. Keep "none of these".
4. Report "7 of 23 interviews (I02, I05, ...)", never "many users". From a few interviews never make a percentage of all customers: they were chosen, not drawn.
5. Read the items that contradict the main theme again. They go into the report.
6. Tell apart what people did, what they say they do, and what they wish. The first weighs most.
7. Ask who is missing. Tickets come from people who stayed and complained. Those who left quietly are not in the pile.

Take one quotation for each theme, typical and not the loudest. Leave names out unless the person agreed.

## 5. Stop

Stop when the answer holds on the evidence that you defined as enough **and** the last three searches brought nothing that would change it. Stop as well when the open question can be tested for less than another hour of reading costs: a trial, a call, a quote from the vendor. If the evidence stays thin, say "we do not know, and this is the cheapest way to find out".

## 6. Write the answer first

1. **The answer** in two sentences, with how sure you are in plain words: "I would bet on it", "more likely than not", "open".
2. **Why**: the three to five facts that carry it, each with link and date beside it.
3. **What speaks against it**, in its strongest form, and when the second choice would be the better one.
4. **What I could not find out**, next to the claim it weakens and not in a note at the end.
5. **What would change the answer**: a price, a date, a result to watch for.
6. **Next step**: the smallest one that can be undone.

Put method and the full ledger below, for those who want to check. For law, medicine, tax, and safety, name the professional or authority that has to confirm it before anyone acts.

## 7. Check it cold

- Run `quote-check` on the brief with the saved sources, and `reference-check` on the reference list.
- Read each conclusion and ask: does the source say this, or do I?
- Read only the first two sentences. Could the reader act on them?

## Limits

- **Effect not measured.** We have not compared briefs written with and without this skill. `/deep-research` in Claude Code searches wider with several agents; this skill is about the decision, the ledger, and counting.
- It cannot judge a field for you. A source can be real, recent, and wrong.

## Remember

> The value of a brief is the shortest way from a decision to the evidence that could overturn it.
