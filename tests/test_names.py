import unittest

from rep.names import NAME_MAX, isolated, name_key, tidy_name


class Names(unittest.TestCase):
    def test_kept(self):
        for name in ("Red Foxes", "Go! Team & Co-op?", "It's 5", "Élèves", "龍族", "ज़िंदगी", "ที่นี่", "x" * NAME_MAX):
            with self.subTest(name):
                self.assertEqual(name_key(tidy_name(name)), name_key(name))

    def test_tidied(self):
        fancy = (("𝐑𝐞𝐝", "Red"), ("Ｒｅｄ", "Red"), ("e\u0301t", "ét"))
        for typed, stored in (("  Red \u2003 Foxes\n", "Red Foxes"), *fancy):
            with self.subTest(typed):
                self.assertEqual(tidy_name(typed), stored)

    def test_refused(self):
        too_short_or_long = ("", " ", "a", "x" * (NAME_MAX + 1))
        markdown = ("**bold**", "a_b_", "`code`", "||a||", "# big", "- list", "-# small", "> quote", "[a](b)", "a\\b")
        mentions_and_links = ("@everyone", "＠here", "<@123>", "<#5>", "<:a:1>", "a.gg/b", "https://a.b")
        invisible = ("a\u200bb", "a\u202eb", "a\u3164b", "\uffa0\uffa0", "a\u2800b", "a\ufe0fb", "a\u034fb", "a\x00b")
        others = ("'ab", "!!", "a—b", "Z\u0300\u0316\u0301\u0317\u0302", "😀😀")
        for name in too_short_or_long + markdown + mentions_and_links + invisible + others:
            with self.subTest(name), self.assertRaises(ValueError):
                tidy_name(name)

    def test_same_name(self):
        self.assertEqual(name_key("RED  foxes"), name_key("Red Foxes"))
        self.assertEqual(name_key("STRASSE"), name_key("Straße"))
        self.assertNotEqual(name_key("Red Foxes"), name_key("RedFoxes"))

    def test_right_to_left(self):
        self.assertEqual(isolated("Red"), "Red")
        self.assertEqual(isolated("حزب"), "\u2068حزب\u2069")


if __name__ == "__main__":
    unittest.main()
