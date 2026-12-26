---
name: locale-check
description: Compares translation files with their source - missing keys, lost or translated placeholders, broken ICU messages, missing plural forms, damaged encoding. Use when adding a language, after translating or renaming texts, when i18n shows raw keys or {name}, or before a release with several languages.
argument-hint: "[folder | --source en | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_locales.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_locales.py" *)
---

# Locale check

A translated placeholder or a missing plural form does not show in review: the text is in a language the reviewer may not know, and only some users see the page. The files can be compared exactly, so this script does it for every language at once.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_locales.py"                    # finds the files in this project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_locales.py" --source de        # when English is not the source
python3 "${CLAUDE_SKILL_DIR}/scripts/check_locales.py" --base main        # only new or changed texts, and new text typed into components
python3 "${CLAUDE_SKILL_DIR}/scripts/check_locales.py" locales/tr.json    # one language
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something could not be compared, or no translations were found. Exit 2 is not a pass.

It reads JSON (i18next, next-intl, vue-i18n, FormatJS, Chrome extensions), ARB, Android `strings.xml`, iOS `.strings` and `.xcstrings`, gettext `.po`, Java `.properties`, Rails YAML, XLIFF (Angular `messages.de.xlf`, Xcode exports), .NET `.resx`, and files that hold one plain object: `en.ts`, `enUS.js`, Laravel's `lang/en/*.php`. Code that puts texts together, Fluent, TOML, JSON5, and `.stringsdict` are listed as not checked.

## What each finding means

| Rule | Severity | Meaning |
|---|---|---|
| `placeholder` | HIGH | A name or a value that the source does not have: `{ad}` for `{name}`, `%d` for `%s`. MEDIUM when a value is missing, or when several languages agree and the source probably changed |
| `icu-syntax` | HIGH | The message has no `other`, or a brace is open. ICU formatters throw |
| `select-key` | HIGH | The keys of `{x, select, ...}` were translated, so they never match |
| `plural-forms` | MEDIUM | The language needs forms that are not there. HIGH when a `.po` entry has fewer than its header promises |
| `plural-number` | MEDIUM, LOW | The text for `one` has no number, but `one` covers more than 1 in this language |
| `missing-keys`, `empty` | MEDIUM, LOW | One finding per file. LOW when a quarter or more is missing: a translation in progress |
| `extra-keys`, `untranslated` | LOW | Left over after a rename, or the same as the source |
| `array-length` | MEDIUM | An Android string array is shorter than the source. It has no fallback for one entry |
| `tags` | MEDIUM | A tag is not closed, or a link from the source is gone |
| `mojibake`, `encoding`, `syntax`, `duplicate-key`, `apostrophe` | varies | The file is damaged, or a build tool will refuse it |
| `hard-coded` | LOW, only with `--base` | New visible text inside a component |

## How to act on it

1. Fix HIGH first. These texts crash or show the wrong thing now.
2. Copy placeholders, tags, and select keys from the source. Translate only what stands between them. Word order may change; for printf-style values number them (`%1$s`, `%2$d`).
3. Missing keys: translate them with the screen in view, or leave them out so that the fallback shows. Do not copy the English text in, because then nobody can see that it is missing.
4. When you write a translation yourself, say so and mark it for review by a speaker. You can check form, not tone.
5. Do not delete extra keys before you have searched the code for them, including keys that are put together at run time.

## Traps

- **Plural forms are not singular and plural.** For whole numbers Russian, Ukrainian, and Polish need `one`, `few`, `many`; Arabic needs six forms; Turkish needs `one` and `other`; Japanese and Chinese only `other`. In Russian `one` is also 21 and 31, in French also 0.
- French, Spanish, Italian, Portuguese, and Catalan have a form `many` for exact millions. It is optional in practice and not demanded here.
- CLDR 49 (October 2026) gave Vietnamese a form `one`. Browsers and Node ship older data for a while, so keep `other` complete.
- i18next before 27.1 does not fall back from a missing `_few` to `_other`: it goes to the fallback language or shows the key. From 27.1 it uses `_other`, with the wrong ending ([changelog](https://github.com/i18next/i18next/blob/master/CHANGELOG.md)).
- i18next before 27.0 shows an empty string as empty; from 27.0 it falls back. Know the version before you call an empty value harmless.
- In ICU messages an apostrophe directly before a brace starts quoted text: `l'{name}` prints `{name}`. Write `l''{name}` or `l’{name}`. In Java `MessageFormat` any single apostrophe does this.
- In i18next, `$t(other.key)` inside a text is a key, not a word. Translated, it shows the key.
- In Laravel `:name`, `:Name`, and `:NAME` are the same value in three spellings, so changing the case at the start of a sentence is right.
- One quote typed as `“` inside an XLIFF tag makes the whole file unreadable, so every text of that language is lost.
- In Android an apostrophe needs a backslash: `L\'heure`.
- Rails passes `attribute`, `model`, `value`, and `count` to error messages, so those names may appear without being in the source.

The full table with its source is in [references/plural-rules.md](references/plural-rules.md); read it when you add plural forms for a language.

## When something else is better

`i18next-cli` or `eslint-plugin-formatjs` find keys that the code uses and no file has; this script does not read calls. `msgfmt --check` validates one `.po` file completely. Android Lint and Xcode check their own formats at build time.

## Limits

- It compares form, not meaning. A fluent wrong translation passes.
- Lists inside JSON and device variants in `.xcstrings` are not compared. Vue's `one | many` texts are checked for placeholders only.
- Regional files such as `pt-BR` next to `pt` may be partial and get no missing-key finding.

Measured on 24 December 2026, on seven projects not used while writing the new readers (koel, ghostfolio, monica, ant-design-vue, jellyfin-web, homepage, naive-ui; 885 files): 7 HIGH findings. We read all; 6 are right, for example `autres` in place of `other` in a French plural, and one may be a value that Laravel passes without its source showing it. While tuning, it also found two XLIFF files in paperless-ngx that no XML parser can read.

## Remember

> Compare every language with the source by script, and leave the wording to someone who speaks it.
