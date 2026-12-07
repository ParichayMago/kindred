import unittest

from kindred.search import fold, matches, query_words


class SearchTest(unittest.TestCase):

    def test_fold_ignores_case_accents_and_apostrophes(self):
        self.assertEqual(fold("Seán"), "sean")
        self.assertEqual(fold("Máire Ní Shúilleabháin"),
                         "maire ni shuilleabhain")
        self.assertEqual(fold("O’Donovan"), fold("O'Donovan"))
        self.assertEqual(fold("O'Donovan"), "odonovan")

    def test_query_words(self):
        self.assertEqual(query_words("  Harold, HADLEY "), ["harold", "hadley"])
        self.assertEqual(query_words("Co. Cork"), ["co", "cork"])
        self.assertEqual(query_words("o'donovan"), ["odonovan"])
        self.assertEqual(query_words(" '. "), [])

    def test_every_word_must_match_part_of_the_text(self):
        self.assertTrue(matches(["hadley"], "William Henry Hadley"))
        self.assertTrue(matches(["had"], "William Henry Hadley"))
        self.assertTrue(matches(["hadley", "william"], "William Henry Hadley"))
        self.assertFalse(matches(["hadley", "john"], "William Henry Hadley"))
        self.assertTrue(matches(["sean"], "Seán O’Donovan"))
        self.assertTrue(matches(["seán"], "Sean Donovan"))
        self.assertTrue(matches(["odonovan"], "Seán O’Donovan"))
        self.assertTrue(matches(["co", "cork"], "Castlehaven, Co. Cork"))


if __name__ == "__main__":
    unittest.main()
