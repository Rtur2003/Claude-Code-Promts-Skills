# Plural forms by language

Cardinal numbers (1 file, 5 files), from [Unicode CLDR 49, `plurals.json`](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/plurals.json), read 23 December 2026. The script knows all 225 entries of that file; this table shows the common languages. Ordinals (1st, 2nd) have different rules and are not covered.

| Needed for whole numbers | Only for fractions or exact millions | `one` covers | Languages |
|---|---|---|---|
| `other` | - | - | Indonesian (`id`), Japanese (`ja`), Korean (`ko`), Malay (`ms`), Thai (`th`), Chinese (`zh`) |
| `one`, `other` | - | exactly 1 | Bulgarian (`bg`), Danish (`da`), German (`de`), Greek (`el`), English (`en`), Estonian (`et`), Finnish (`fi`), Hungarian (`hu`), Georgian (`ka`), Kazakh (`kk`), Norwegian (`nb`), Dutch (`nl`), Swedish (`sv`), Swahili (`sw`), Tamil (`ta`), Turkish (`tr`), Urdu (`ur`), Uzbek (`uz`) |
| `one`, `other` | - | 1 and more numbers | Filipino (`fil`), Icelandic (`is`), Macedonian (`mk`) |
| `one`, `other` | - | 0 and 1 | Bengali (`bn`), Persian (`fa`), Hindi (`hi`), Vietnamese (`vi`, new in CLDR 49, see below) |
| `one`, `other` | `many` | exactly 1 | Catalan (`ca`), Spanish (`es`), Galician (`gl`), Italian (`it`), Portuguese (Portugal) (`pt-PT`) |
| `one`, `other` | `many` | 0 and 1 | French (`fr`), Portuguese (`pt`) |
| `one`, `few`, `many` | `other` | exactly 1 | Polish (`pl`) |
| `one`, `few`, `many` | `other` | 1 and more numbers | Belarusian (`be`), Russian (`ru`), Ukrainian (`uk`) |
| `one`, `few`, `other` | - | exactly 1 | Romanian (`ro`) |
| `one`, `few`, `other` | - | 1 and more numbers | Bosnian (`bs`), Croatian (`hr`), Serbian (`sr`) |
| `one`, `few`, `other` | `many` | exactly 1 | Czech (`cs`), Slovak (`sk`) |
| `one`, `few`, `other` | `many` | 1 and more numbers | Lithuanian (`lt`) |
| `one`, `two`, `other` | - | exactly 1 | Hebrew (`he`) |
| `zero`, `one`, `other` | - | 1 and more numbers | Latvian (`lv`) |
| `one`, `two`, `few`, `other` | - | 1 and more numbers | Slovenian (`sl`) |
| `one`, `two`, `few`, `many`, `other` | - | exactly 1 | Irish (`ga`), Maltese (`mt`) |
| `zero`, `one`, `two`, `few`, `many`, `other` | - | exactly 1 | Arabic (`ar`), Welsh (`cy`) |

## Which numbers take which form

| Language | `one` | `few` | `many` | Rest |
|---|---|---|---|---|
| Russian, Ukrainian, Belarusian | 1, 21, 31, 101 | 2-4, 22-24, 32-34 | 0, 5-20, 25-30, 100 | fractions: `other` |
| Polish | 1 | 2-4, 22-24, 32-34 | 0, 5-21, 25-31, 100 | fractions: `other` |
| Czech, Slovak | 1 | 2-4 | fractions | 0, 5 and up: `other` |
| Lithuanian | 1, 21, 31 | 2-9, 22-29 | fractions | 0, 10-20, 30: `other` |
| Arabic | 1 | 3-10, 103-110 | 11-99, 111-199 | 0: `zero`, 2: `two`, 100: `other` |
| Latvian | 1, 21, 31 | - | - | 0, 10-20, 30: `zero`; 2-9: `other` |
| Turkish | 1 | - | - | `other`; the noun stays singular after a number: `{count} dosya` |

Consequences:

- Vietnamese has `one` only since CLDR 49. Runtimes with older data use `other` for every number, and one with new data falls back to `other` when `one` is missing. So `other` has to fit every number, and the script does not ask for `one`. If you write it, show the number, because it also covers 0.
- A text for `one` may leave out the number only where `one` is exactly 1. In Russian "one file" is wrong for 21.
- ICU messages always need `other`, also in languages where whole numbers never use it. Repeat the `many` text or write the form for fractions.
- For an empty list use an exact choice, `=0 {...}` in ICU or `_zero` in i18next. The category `zero` exists only in a few languages.
- gettext does not use these names. The header `Plural-Forms` gives the count and the formula, and `msgstr[0]`, `msgstr[1]` ... follow it.
- Newer CLDR data reaches users late. To see what a runtime does: `node -e "console.log(new Intl.PluralRules('vi').resolvedOptions().pluralCategories, process.versions.cldr)"`.
