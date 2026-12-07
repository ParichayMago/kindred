import unittest

from kindred.names import surname


class SurnameTest(unittest.TestCase):

    def test_last_word(self):
        self.assertEqual(surname("William Hadley"), "Hadley")
        self.assertEqual(surname("Mary Ann Hale"), "Hale")
        self.assertEqual(surname("Daniel O'Donovan"), "O'Donovan")
        self.assertEqual(surname("Ann Hadley-Smith"), "Hadley-Smith")

    def test_skips_suffixes(self):
        self.assertEqual(surname("William Hadley Jr"), "Hadley")
        self.assertEqual(surname("William Hadley Jr."), "Hadley")
        self.assertEqual(surname("William Hadley III"), "Hadley")
        self.assertEqual(surname("William Hadley, Sr."), "Hadley")

    def test_keeps_particles(self):
        self.assertEqual(surname("Jan van der Berg"), "van der Berg")
        self.assertEqual(surname("Ann Le Fevre"), "Le Fevre")
        # The first word is a given name even when it looks like a particle.
        self.assertEqual(surname("La Toya Jackson"), "Jackson")

    def test_one_word_name_has_no_surname(self):
        self.assertEqual(surname("Mary"), "")
        self.assertEqual(surname("Mary Jr"), "")


if __name__ == "__main__":
    unittest.main()
