import math
import unittest

from indexer import tokenize, singular, minutes, idf_classic, idf_prob, idf_smooth


class TestTokenize(unittest.TestCase):
    def test_name(self):
        self.assertEqual(tokenize("Air fryer sausage rolls with black pudding"),
                         ["air", "fryer", "sausage", "roll", "black", "pudding"])

    def test_numbers_and_units_dropped(self):
        self.assertEqual(tokenize("300g/10½oz sausagemeat or sausages with skins removed", keep_numbers=False),
                         ["sausagemeat", "sausage", "skin", "removed"])

    def test_numbers_kept(self):
        self.assertEqual(tokenize("15 minute pasta"), ["15", "minute", "pasta"])

    def test_free(self):
        self.assertEqual(tokenize("pregnancy_friendly | egg_free | gluten-free, dairy free"),
                         ["pregnancy", "friendly", "egg_free", "gluten_free", "dairy_free"])

    def test_free_not_joined(self):
        self.assertEqual(tokenize("for free, it's free-range"), ["free", "free", "range"])

    def test_without(self):
        self.assertEqual(tokenize("chocolate cake without eggs"), ["chocolate", "cake", "egg_free"])

    def test_accents_and_possessive(self):
        self.assertEqual(tokenize("Crème fraîche, purée and Mary Berry’s scones"),
                         ["creme", "fraiche", "puree", "mary", "berry", "scone"])

    def test_stopwords_and_hyphen(self):
        self.assertEqual(tokenize("Don't stir-fry it", keep_numbers=False), ["stir", "fry"])


class TestSingular(unittest.TestCase):
    def test_plurals(self):
        for plural, single in [("berries", "berry"), ("tomatoes", "tomato"), ("eggs", "egg"),
                               ("peaches", "peach"), ("boxes", "box"), ("pies", "pie")]:
            self.assertEqual(singular(plural), single)

    def test_same_form(self):
        self.assertEqual(singular("cookie"), singular("cookies"))

    def test_unchanged(self):
        for word in ["glass", "hummus", "couscous", "asparagus", "egg"]:
            self.assertEqual(singular(word), word)


class TestOther(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(minutes("PT1H30M"), 90)
        self.assertEqual(minutes("PT30M"), 30)
        self.assertEqual(minutes("PT0H0M0S"), 0)
        self.assertIsNone(minutes(""))

    def test_idf(self):
        self.assertAlmostEqual(idf_classic(100, 10), math.log(10))
        self.assertEqual(idf_classic(100, 100), 0)
        self.assertEqual(idf_prob(100, 60), 0)
        self.assertGreater(idf_prob(100, 1), idf_prob(100, 10))

    def test_idf_smooth(self):
        self.assertAlmostEqual(idf_smooth(100, 10), math.log(11))
        self.assertAlmostEqual(idf_smooth(100, 100), math.log(2))  # never 0
        self.assertGreater(idf_smooth(100, 1), idf_smooth(100, 10))
        self.assertGreater(idf_smooth(100, 60), 0)


if __name__ == "__main__":
    unittest.main()
