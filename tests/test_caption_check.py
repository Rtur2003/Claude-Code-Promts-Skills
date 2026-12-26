"""Tests for plugins/apei-research/skills/caption-check. No network."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_quote_check import load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("caption-check", "check_captions")
cues = tool.cues
SAID = ["We opened the first shop here", "and nobody came for three weeks.", "Then Maria Lopez called us", "from her office in Berlin.", "She had read about it", "and she did not believe a word.", "In 1998 we sold 4500 chairs,", "which was more than we could build.",
        "You can read it on example.org", "if you want to know the details.", "My father was never there", "but he knew every number.", "We are still a small company", "with 48 people in two towns.", "What do you want to ask", "before we go to the workshop?", "This is the room", "where it all began.", "The table is from Berlin", "and it is not for sale."]
TOLD = ["İlk dükkânı burada açtık", "ve üç hafta kimse gelmedi.", "Sonra Maria Lopez bizi aradı,", "Berlin'deki ofisinden.", "Bunu bir yerde okumuş", "ve tek kelimesine inanmamış.", "1998'de 4.500 sandalye sattık,", "bu yapabildiğimizden çoktu.",
        "Bunu example.org'da okuyun,", "ayrıntıları merak ediyorsanız.", "Babam hiç orada değildi", "ama her sayıyı bilirdi.", "Hâlâ küçük bir şirketiz,", "iki şehirde 48 kişiyiz.", "Ne sormak istersiniz,", "atölyeye gitmeden önce?", "Burası o oda,", "her şeyin başladığı yer.", "Masa Berlin'den geldi", "ve satılık değil."]


def stamp(ms, mark=","):
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{mark}{ms % 1000:03}"


def srt(texts, shift=0, rate=1.0, times=None):
    times = times or [(i * 3000 + i * i * 7 % 900, i * 3000 + 2500) for i in range(len(texts))]  # uneven, as people speak
    return "\n".join(f"{i}\n{stamp(int(a * rate) + shift)} --> {stamp(int(b * rate) + shift)}\n{t}\n" for i, (t, (a, b)) in enumerate(zip(texts, times), 1))


class Base(TempCase):
    def check(self, text, *args, name="talk.srt", source=None):
        write(self.root, {name: text})
        if source:
            write(self.root, {"talk.en.srt": source})
            args = (*args, "--source", self.root / "talk.en.srt")
        return call_main(tool, self.root / name, *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))


class OneFile(Base):
    def test_good_files_are_quiet(self):
        good = srt(SAID)
        vtt = "WEBVTT - a talk\n\nNOTE by hand\n\nSTYLE\n::cue { color: red }\n\nintro\n00:01.000 --> 00:03.000 line:0\n<v Ann>Hello &amp; <i>welcome</i>\n\n00:00:03.000 --> 00:00:05.000\nto the talk\n"
        sbv = "0:00:01.000,0:00:03.000\nHello there\n\n0:00:03.000,0:00:05.000\nto the talk\n"
        ass = "[Script Info]\nTitle: x\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:01.00,0:00:03.00,Main,,0,0,0,,{\\i1}Hello, you{\\i0}\\Nthere\nDialogue: 0,0:00:01.00,0:00:03.00,Sign,,0,0,0,,{\\pos(1,2)}EXIT\n"
        for name, text in (("a talk ş.srt", good), ("a.vtt", vtt), ("a.sbv", sbv), ("a.ass", ass), ("b.srt", "\ufeff" + good.replace("\n", "\r\n"))):
            code, output = self.check(text, name=name)
            self.assertEqual((code, self.rules(output)), (0, []), f"{name}\n{output}")
        file = cues.parse(vtt, ".vtt")
        self.assertEqual([(c.start, c.end, c.plain, c.line) for c in file.cues], [(1000, 3000, "Hello & welcome", 9), (3000, 5000, "to the talk", 12)])
        self.assertEqual(cues.parse(ass, ".ass").cues[0].rows, ["Hello, you", "there"])

    def test_faults(self):
        good = srt(SAID)
        for change, severity, rule in (
                (("00:00:06,028 --> 00:00:08,500", "00:00:08,500 --> 00:00:06,028"), "HIGH", "ends-before-it-starts"), (("00:00:06,028 -->", "00:00:06:028 -->"), "HIGH", "broken-time"), (("00:00:06,028 -->", "00:61:06,028 -->"), "HIGH", "broken-time"),
                (("00:00:06,028 -->", "00:00:01,028 -->"), "MEDIUM", "overlap"), (("called us\n", "called us\n\nin the evening\n"), "MEDIUM", "text-without-time"), (("called us\n\n", "called us\n"), "MEDIUM", "no-empty-line"), (("4500 chairs", "[inaudible] chairs"), "MEDIUM", "placeholder"),
                (("\n4\n00:", "\n5\n00:"), "LOW", "numbering"), (("Then Maria Lopez called us", ""), "LOW", "empty"), (("called us", "called us, and she asked whether we would like to come to her on the next day"), "LOW", "long-line"), (("called us", "a\nb\nc"), "LOW", "many-lines")):
            code, output = self.check(good.replace(*change, 1))
            self.assertIn((severity, rule), self.rules(output), f"{change}\n{output}")
            self.assertEqual(code, int(severity == "HIGH"), output)

    def test_order_and_length(self):
        rows = srt(SAID).split("\n\n")
        output = self.check("\n\n".join([rows[1], rows[0], *rows[2:]]))[1]
        self.assertIn(("MEDIUM", "wrong-order"), self.rules(output))
        self.assertEqual(self.check(srt(SAID), "--length", "1:00")[0], 0)
        code, output = self.check(srt(SAID), "--length", "0:50")
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "after-the-video")]), output)
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
            self.check(srt(SAID), "--length", "soon")
        self.assertEqual(stop.exception.code, 2)

    def test_webvtt(self):
        cue = "00:00:01.000 --> 00:00:03.000\nHello there\n"
        self.assertEqual(self.rules(self.check(cue, name="a.vtt")[1]), [("HIGH", "no-header")])
        output = self.check("WEBVTT\n\n" + cue.replace(".", ","), name="a.vtt")[1]
        self.assertEqual(self.rules(output), [("HIGH", "broken-time")])
        self.assertIn("point and three digits", output)

    def test_letters(self):
        (self.root / "a.srt").write_bytes(srt(["Çok güzel günler gördük", "Çay içtik"]).encode("cp1254"))
        code, output = call_main(tool, self.root / "a.srt")
        self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", "encoding")]))
        broken = srt([t.encode("utf-8").decode("cp1252", "replace").replace("\ufffd", "") for t in ("Çok güzel günler", "é o café", "das wäre schön")])
        self.assertEqual(self.rules(self.check(broken)[1]), [("HIGH", "damaged-letters")])
        self.assertEqual(self.rules(self.check(srt(["Âme sœur, à bientôt", "São João, Ångström", "Größe über alles"]))[1]), [])

    def test_speed(self):
        times = [(i * 1000, i * 1000 + 900) for i in range(20)]
        output = self.check(srt(SAID, times=times))[1]
        self.assertEqual(self.rules(output), [("MEDIUM", "too-fast")], output)
        self.assertEqual(self.rules(self.check(srt(SAID, times=times), "--cps", "60")[1]), [])
        self.assertIn("faster than 17", self.check(srt(TOLD, times=times), name="talk.tr.srt")[1])
        japanese = self.check(srt(["これはとても長い日本語の字幕です" * 3] * 5))[1]
        self.assertEqual(self.rules(japanese), [])
        self.assertIn("--cps", japanese)

    def test_rolling_captions_are_one_remark(self):
        times = [(i * 2000, i * 2000 + 3900) for i in range(40)]
        self.assertEqual(self.rules(self.check(srt(SAID * 2, times=times))[1]), [("LOW", "overlap")])

    def test_not_checked(self):
        self.assertEqual(self.check("Just words\n")[0], 2)
        self.assertEqual(call_main(tool, self.root / "none.srt")[0], 2)
        write(self.root, {"d/a.txt": "x"})
        self.assertEqual(call_main(tool, self.root / "d")[0], 2)
        self.assertEqual(self.check(srt(SAID), "--source", self.root / "none.srt")[0], 2)


class TwoLanguages(Base):
    def test_a_good_translation_is_quiet(self):
        code, output = self.check(srt(TOLD), name="talk.tr.srt", source=srt(SAID))
        self.assertEqual((code, self.rules(output)), (0, []), output)
        joined = [f"{a} {b}" for a, b in zip(TOLD[::2], TOLD[1::2])]  # two subtitles became one
        times = [(i * 6000 + (2 * i) ** 2 * 7 % 900, i * 6000 + 5500) for i in range(10)]
        code, output = self.check(srt(joined, times=times), "--chars", "90", "--cps", "30", name="talk.tr.srt", source=srt(SAID))
        self.assertEqual((code, self.rules(output)), (0, []), output)

    def test_missing_parts(self):
        rows = srt(TOLD).split("\n\n")
        code, output = self.check("\n\n".join(rows[:8] + rows[15:]), name="talk.tr.srt", source=srt(SAID))
        self.assertEqual(code, 1)
        self.assertIn(("HIGH", "part-missing"), self.rules(output))
        self.assertIn("7 subtitles of talk.en.srt from 0:00:24.448", output)
        output = self.check("\n\n".join(rows[:8] + rows[9:]), name="talk.tr.srt", source=srt(SAID))[1]
        self.assertIn(("MEDIUM", "cue-missing"), self.rules(output))
        silent = srt(["[music]" if i == 8 else t for i, t in enumerate(SAID)])
        self.assertNotIn("cue-missing", self.check("\n\n".join(rows[:8] + rows[9:]), name="talk.tr.srt", source=silent)[1])

    def test_shifted(self):
        code, output = self.check(srt(TOLD, shift=2300), name="talk.tr.srt", source=srt(SAID))
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "shifted")]), output)
        self.assertIn("2.3 s later", output)
        long = [(i * 3000 + i * i * 37 % 1900, i * 3000 + 2900) for i in range(200)]
        code, output = self.check(srt(TOLD * 10, rate=25 / 23.976, times=long), name="talk.tr.srt", source=srt(SAID * 10, times=long))
        self.assertIn(("HIGH", "other-frame-rate"), self.rules(output), output)
        self.assertIn("23.976 and 25", output)

    def test_words(self):
        for change, severity, rule in ((("4.500", "5.400"), "MEDIUM", "number-differs"), (("48 kişiyiz", "84 kişiyiz"), "MEDIUM", "number-differs"), (("example.org", "ornek.org"), "MEDIUM", "address-missing"), (("Berlin'deki ofisinden.", SAID[3]), "MEDIUM", "still-original")):
            code, output = self.check(srt(TOLD).replace(*change), name="talk.tr.srt", source=srt(SAID))
            self.assertEqual((code, self.rules(output)), (0, [(severity, rule)]), output)
        output = self.check(srt(TOLD * 2).replace("ve satılık değil", "ve satılık"), name="talk.tr.srt", source=srt(SAID * 2))[1]
        self.assertEqual(self.rules(output), [("LOW", "negation")], output)

    def test_numbers_that_say_the_same(self):
        for said, told in (("It is 100 miles away", "161 kilometre uzakta"), ("in the year 1980 or so", "80'li yıllarda"), ("We have 1,000,000 of them", "Bizde 1 milyon var"), ("It was 72 degrees outside", "Dışarısı 22 dereceydi"), ("About 1.5 hours", "Yaklaşık 1,5 saat")):
            output = self.check(srt([told, *TOLD[7:]]), name="talk.tr.srt", source=srt([said, *SAID[7:]]))[1]
            self.assertNotIn("number-differs", output, told)

    def test_the_wrong_file(self):
        code, output = self.check(srt(SAID), name="talk.tr.srt", source=srt(SAID))
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "not-translated"), ("HIGH", "wrong-language")]), output)
        self.assertEqual(self.rules(self.check(srt(SAID), name="sub/talk.de.srt")[1]), [("HIGH", "wrong-language")])


if __name__ == "__main__":
    unittest.main()
