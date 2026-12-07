import unittest

from lucene_search import LuceneSearcher


class TestLuceneSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = LuceneSearcher()

    def names(self, query, top=5, **kwargs):
        return [r["name"] for r in self.s.search(query, top, **kwargs)["results"]]

    def test_understand_filters(self):
        text, filters, must_not, notes = self.s.understand(
            "vegan pasta rated above 4 ready in under 30 minutes without mushrooms")
        self.assertEqual(text, "pasta")
        self.assertEqual(len(filters), 3)
        self.assertEqual(len(must_not), 1)
        self.assertIn("diet = vegan", notes)
        self.assertIn("total_minutes <= 30", notes)

    def test_numeric_syntax(self):
        text, filters, _, notes = self.s.understand("curry rating>=4.5 servings:[2 TO 4]")
        self.assertEqual(text, "curry")
        self.assertEqual(len(filters), 2)

    def test_alias_from_wikipedia(self):
        self.assertIn("Chicken chasseur", self.names("poulet chasseur", 3))
        self.assertIn("Hunter's chicken", self.names("poulet chasseur", 5))

    def test_phrase(self):
        res = self.s.search('"chicken chasseur"', 10)
        self.assertTrue(all("chasseur" in r["name"].lower() or r["dish"] == "Chicken chasseur" for r in res["results"]))

    def test_phrase_bonus(self):
        self.assertEqual(self.names("butter chicken", 1), ["Butter chicken"])
        self.assertTrue(all("chocolate orange" in n.lower() for n in self.names("chocolate orange", 5)))
        self.assertIn('"butter chicken"~2', self.s.search("butter chicken", 1)["lucene"])

    def test_fuzzy(self):
        self.assertTrue(any("chicken curry" in n.lower() for n in self.names("chiken~ currry~")))

    def test_range_rating(self):
        res = self.s.search("slow cooker chicken rated above 4", 10)
        self.assertTrue(all(float(r["rating"]) > 4 for r in res["results"]))

    def test_diet_filter(self):
        res = self.s.search("vegan pasta", 10)
        self.assertGreater(res["hits"], 0)
        self.assertIn("diet = vegan", res["notes"])

    def test_without(self):
        self.assertTrue(all("egg" not in n.lower() or "eggless" in n.lower()
                            for n in self.names("chocolate cake without eggs", 10)))

    def test_nationality(self):
        res = self.s.search("French chicken dishes with mushrooms and wine", 10)
        self.assertGreaterEqual(sum(r["dish"] == "Chicken chasseur" for r in res["results"]), 2)

    def test_like_dish(self):
        res = self.s.search("chicken chasseur", 5, like_dish=True)
        self.assertIn("Chicken chasseur", res["notes"][0])
        self.assertTrue(all(r["score"] >= 3 for r in res["results"]))


if __name__ == "__main__":
    unittest.main()
