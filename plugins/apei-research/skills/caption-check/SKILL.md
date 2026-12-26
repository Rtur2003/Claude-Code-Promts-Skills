---
name: caption-check
description: "Checks subtitle files (.srt, .vtt, .sbv, .ass) for broken times, overlaps, and unreadable speed, and a translation against its original: missing parts, shifted timing, changed numbers. Use before publishing a video, or when asked whether subtitles are complete or in sync."
argument-hint: "[talk.tr.srt] [--source talk.en.srt] [--length 12:34]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_captions.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_captions.py" *)
---

# Caption check

A translated subtitle file that ends after two minutes looks fine for two minutes. A comma where WebVTT wants a point makes the browser drop the line without a message. Nobody watches the whole video in five languages, so this script reads the files.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_captions.py" talk.srt --length 12:34
python3 "${CLAUDE_SKILL_DIR}/scripts/check_captions.py" talk.tr.srt talk.de.srt --source talk.en.srt
python3 "${CLAUDE_SKILL_DIR}/scripts/check_captions.py" public/captions/           # every file below this folder
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. No network. Get the length of the video with `ffprobe -v error -show_entries format=duration -of csv=p=0 talk.mp4`.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = a file could not be read or there was no subtitle.

## What it reports

| Finding | Severity | Means |
|---|---|---|
| `broken-time`, `no-header` | HIGH | A player or browser drops the subtitle, or the whole file |
| `ends-before-it-starts`, `after-the-video` | HIGH | Nobody ever sees it |
| `damaged-letters` | HIGH | "Ã¶" for "ö": the file went through a wrong encoding |
| `part-missing` | HIGH | A stretch of the original with five or more subtitles has no translation |
| `shifted`, `other-frame-rate` | HIGH, MEDIUM under a second | The whole file is early or late, or drifts away |
| `not-translated`, `wrong-language` | HIGH | The translation is a copy of the original, or the text is not in the language of the file name |
| `overlap`, `wrong-order`, `text-without-time`, `no-empty-line`, `encoding`, `placeholder` | MEDIUM | Two texts at once, words without a time, `[inaudible]` |
| `cue-missing`, `still-original`, `number-differs`, `address-missing` | MEDIUM | Single gaps, lines in the original language, 196,883 that became 196.833, a lost web address |
| `too-fast`, `long-line`, `many-lines`, `too-short`, `too-long`, `flicker` | LOW, `too-fast` MEDIUM when a quarter of the file is far too fast | Limits of a style, counted once for the file, the worst first |
| `negation`, `name-missing`, `number-missing`, `cue-extra`, `numbering`, `empty` | LOW | Lines to read, mostly harmless |

## Act on the findings

1. Repair the times first. A shift is one correction for the whole file, in the subtitle editor or with `ffmpeg -itsoffset`. Then run it again, because the comparison of the words depends on the times.
2. `part-missing`: say how much is missing, and ask whether the translation was cut on purpose, for example because the video has another version.
3. `number-differs`: look at both lines. A spoken "sixteen hundreds" is "16. Jahrhundert" in German, and that is right.
4. `negation`: read the pairs. "Few people know" for "not enough people know" is fine; a "not" that is gone is the worst mistake a subtitle can have.
5. **Too fast**: shorten the sentence, do not speed up the reader. Do not rewrite the whole file for a limit of a style that this channel does not follow; ask which one it follows.
6. Do not translate missing lines from the words alone. Watch the scene: "it" is a different word in many languages.

## The limits, and where they come from

20 characters a second in English and 42 in a line, 2 lines ([Netflix, English (USA)](https://partnerhelp.netflixstudios.com/hc/en-us/articles/217350977-English-USA-Timed-Text-Style-Guide)); 17 a second for translations, as in the [Turkish guide](https://partnerhelp.netflixstudios.com/hc/en-us/articles/215342858-Turkish-Timed-Text-Style-Guide); 5/6 to 7 seconds for each subtitle ([general requirements](https://partnerhelp.netflixstudios.com/hc/en-us/articles/215758617-Timed-Text-Style-Guide-General-Requirements)); 2 frames between two ([timing guidelines](https://partnerhelp.netflixstudios.com/hc/en-us/articles/360051554394-Timed-Text-Style-Guide-Subtitle-Timing-Guidelines)). Opened on 24 December 2026. They hold for film. For children the numbers are lower, and other publishers have their own: `--cps`, `--chars`, `--lines`. Chinese, Japanese, Korean, and Thai have other limits, which are not built in.

## Traps

- WebVTT needs `WEBVTT` as the very first characters, UTF-8, a point before the milliseconds, and starts that never go back ([W3C](https://www.w3.org/TR/2019/CR-webvtt1-20190404/)). SubRip has a comma. Renaming `.srt` to `.vtt` is not a conversion.
- Compare by time, never by number. Translators join and split subtitles, so number 40 is rarely number 40.
- Captions for deaf people name sounds and speakers. A translation without `[door slams]` is not incomplete; the script leaves such lines out.
- A speech recognition invents a "Thank you." in the silence at the end. If only that line is missing in the translation, the original is wrong.

## Measured

24 December 2026. Tuned on 132 translations into Turkish, German, French, and Spanish of [3Blue1Brown's captions](https://github.com/3b1b/captions) from 2015 to 2018. The 8 HIGH findings there (five translations that stop early, three files 4 to 5 seconds early) are right. Then, unseen, 37 translations from 2019 to 2023: no HIGH, 11 MEDIUM, among them 196.833 for 196,883. 76 files from other public projects gave 13 HIGH, all right after reading them.

Faults planted in 68 other translations of that project, one at a time: a copied original was found in 68 of 68, a hole of eight subtitles in 67, a shift of 2.3 seconds in 62, a wrong frame rate in 55, a single deleted subtitle in 50, a changed number in 23 of 39. The misses are files whose translator cut the text in other places, and numbers that the neighboring lines have too.

## Limits

- It does not hear the video. Whether the words were spoken like this, or whether the translation is good, a person has to say.
- `negation`, `wrong-language`, and `name-missing` work for English, Turkish, German, French, Spanish, Italian, Portuguese, and Dutch only, or for Latin letters.
- Subtitles inside a video file have to be extracted first: `ffmpeg -i talk.mkv -map 0:s:0 talk.srt`.
- For the texts of a user interface, use `locale-check` in the pack `apei-web`.

## Remember

> Check the end of the file first. That is where translations stop, times drift, and nobody looks.
