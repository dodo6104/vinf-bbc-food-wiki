"""Unit tests for the Wikipedia REGEX parser (spark/wiki_regex.py) and the join keys
(spark/join_keys.py).

Sample data: 25 real pages from the dump enwiki-20261101-pages-articles1.xml-p1p41242
in tests/wiki_pages/ (22 articles, 1 redirect, 1 non-article page, 1 non-food article).

    python -m unittest test_wiki_regex
"""
import os
import sys
import unittest

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE_DIR, "spark"))

from wiki_regex import (parse_page, food_record, parse_infobox, clean_value, split_list,  # noqa: E402
                        strip_templates, abstract)
from join_keys import normalize, ngrams, cuisine_keys  # noqa: E402

PAGES_DIR = os.path.join(BASE_DIR, "tests", "wiki_pages")


def load(name):
    with open(os.path.join(PAGES_DIR, name + ".xml"), encoding="utf-8") as f:
        return parse_page(f.read())


def food(name):
    return food_record(load(name))


class TestParsePage(unittest.TestCase):
    def test_article(self):
        page = load("Gazpacho")
        self.assertEqual(page["page_id"], 12357)
        self.assertEqual(page["title"], "Gazpacho")
        self.assertIsNone(page["redirect"])
        self.assertIn("{{Infobox food", page["text"])

    def test_redirect(self):
        page = load("Cous_cous")
        self.assertEqual(page["title"], "Cous cous")
        self.assertEqual(page["redirect"], "Couscous")

    def test_non_article_namespace_is_skipped(self):
        self.assertIsNone(load("Wikipedia_Adding_Wikipedia_articles_to_Nupedia"))

    def test_xml_entities_unescaped(self):
        self.assertEqual(load("Ros")["title"], "Rosół")
        self.assertNotIn("&lt;ref", load("Pizza")["text"])


class TestFoodRecord(unittest.TestCase):
    INFOBOX_DISHES = ["Bubble_and_squeak", "Bubble_tea", "Caesar_salad", "Couscous", "Cream",
                      "Espagnole_sauce", "French_fries", "Gazpacho", "Haggis", "Kvass", "Macaroni",
                      "Minestrone", "Miso", "Pizza", "Ros", "Submarine_sandwich", "Supr_me_sauce",
                      "Sushi", "Taco", "Zuppa_del_canavese"]

    def test_all_infobox_dishes_found(self):
        for name in self.INFOBOX_DISHES:
            with self.subTest(name=name):
                rec = food(name)
                self.assertIsNotNone(rec)
                self.assertTrue(rec["has_infobox"])
                self.assertTrue(rec["url"].startswith("https://en.wikipedia.org/wiki/"))

    def test_food_by_category_only(self):
        for name in ["Spaghetti", "Spanish_cuisine"]:
            with self.subTest(name=name):
                rec = food(name)
                self.assertFalse(rec["has_infobox"])
                self.assertTrue(rec["food_categories"])

    def test_not_food(self):
        self.assertIsNone(food("Anarchism"))

    def test_gazpacho(self):
        rec = food("Gazpacho")
        self.assertEqual(rec["country"], ["Spain", "Portugal"])
        self.assertEqual(rec["region"], ["Andalusia", "Alentejo", "Algarve"])
        self.assertEqual(rec["alternate_name"], ["Andalusian gazpacho", "gaspacho"])
        self.assertEqual(rec["course"], ["Appetizer"])
        self.assertEqual(rec["served"], "Cold")
        self.assertEqual(rec["main_ingredient"][:6],
                         ["water", "olive oil", "vinegar", "garlic", "tomato", "cucumber"])
        self.assertEqual(rec["main_ingredient_links"],
                         ["olive oil", "vinegar", "garlic", "tomato", "cucumber"])
        self.assertIn("Andalusian cuisine", rec["food_categories"])

    def test_country_single(self):
        for name, country in [("Pizza", ["Italy"]), ("Macaroni", ["Italy"]),
                              ("Minestrone", ["Italy"]), ("Zuppa_del_canavese", ["Italy"])]:
            with self.subTest(name=name):
                self.assertEqual(food(name)["country"], country)

    def test_region_not_split_on_and(self):
        self.assertIn("Central and Eastern Europe", food("Kvass")["region"])

    def test_main_ingredients(self):
        self.assertEqual(food("Bubble_and_squeak")["main_ingredient"], ["Potato", "cabbage"])
        self.assertEqual(food("Sushi")["main_ingredient"], ["Vinegared rice", "Nori"])
        self.assertEqual(food("Haggis")["main_ingredient"][:3], ["Sheep's heart", "liver", "lungs"])
        self.assertEqual(food("Kvass")["main_ingredient"],
                         ["Rye bread", "rye flour", "rye malt", "water", "yeast"])

    def test_alternate_names(self):
        self.assertIn("Pearl milk tea", food("Bubble_tea")["alternate_name"])
        self.assertIn("frites", food("French_fries")["alternate_name"])
        self.assertEqual(food("Ros")["alternate_name"][0], "Rosół z kury")

    def test_abstract_starts_with_title(self):
        for name, start in [("Gazpacho", "Gazpacho"), ("Sushi", "Sushi is"), ("Miso", "Miso is"),
                            ("Taco", "A taco is"), ("Pizza", "Pizza is"), ("Haggis", "Haggis is")]:
            with self.subTest(name=name):
                self.assertTrue(food(name)["abstract"].startswith(start), food(name)["abstract"][:60])

    def test_abstract_without_markup(self):
        for name in self.INFOBOX_DISHES:
            text = food(name)["abstract"]
            with self.subTest(name=name):
                for markup in ["[[", "]]", "{{", "}}", "<ref", "'''", "()"]:
                    self.assertNotIn(markup, text)


class TestInfobox(unittest.TestCase):
    def test_one_line_layout(self):
        text = ("{{Infobox food | name = Red peach cake | alternate_name = Png kuih, png tho kuih "
                "| country = [[China]] | course = Snack | main_ingredient = [[Glutinous rice flour]], "
                "[[mushroom]]s, [[shallot]]s | other = }}")
        box = parse_infobox(text)
        self.assertEqual(box["alternate_name"], ["Png kuih", "png tho kuih"])
        self.assertEqual(box["country"], ["China"])
        self.assertEqual(box["course"], ["Snack"])
        self.assertEqual(box["main_ingredient"], ["Glutinous rice flour", "mushrooms", "shallots"])

    def test_pipes_inside_links_and_templates(self):
        text = "{{Infobox food\n| country = [[United States|USA]]\n| main_ingredient = {{hlist|Bacon|lettuce}}\n}}"
        box = parse_infobox(text)
        self.assertEqual(box["country"], ["USA"])
        self.assertEqual(box["main_ingredient"], ["Bacon", "lettuce"])

    def test_names_not_split_on_and(self):
        box = parse_infobox("{{Infobox food\n| alternate_name = Bacon, lettuce and tomato\n}}")
        self.assertEqual(box["alternate_name"], ["Bacon", "lettuce and tomato"])

    def test_no_infobox(self):
        self.assertIsNone(parse_infobox("'''Spaghetti''' is a long pasta."))


class TestCleaning(unittest.TestCase):
    def test_clean_value(self):
        self.assertEqual(clean_value("[[Olive oil|oil]], ''salt''<ref>x</ref> <!-- note -->"), "oil, salt")
        self.assertEqual(clean_value("[[Spain]]<br>[[Portugal]]"), "Spain, Portugal")

    def test_split_list(self):
        self.assertEqual(split_list("water, olive oil and garlic (raw); other"), ["water", "olive oil", "garlic"])

    def test_strip_nested_templates(self):
        self.assertEqual(strip_templates("a {{x|{{y}}|z}} b {{w}}c"), "a  b c")

    def test_abstract_skips_images_and_templates(self):
        text = ("{{Short description|x}}\n[[File:A.jpg|thumb|[[B]] c]]\n"
                "'''Dish''' ({{lang|fr|plat}}) is a [[food|meal]] eaten mostly in [[France]]<ref>x</ref> and Belgium.")
        self.assertEqual(abstract(text), "Dish (plat) is a meal eaten mostly in France and Belgium.")


class TestJoinKeys(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize("Hunter's Chickens (dish)"), "hunter chicken")
        self.assertEqual(normalize("Poulet sauté chasseur"), "poulet saute chasseur")
        self.assertEqual(normalize("Mary Berry’s scones"), "mary berry scone")
        self.assertEqual(normalize("Fish and chips"), normalize("fish and chip"))

    def test_ngrams_head(self):
        grams = {g: (n, head) for g, n, head in ngrams("Slow cooker chicken chasseur")}
        self.assertEqual(grams["chicken chasseur"], (2, True))
        self.assertEqual(grams["slow cooker"], (2, False))
        self.assertEqual(len(grams), 10)

    def test_ngrams_only_before_with(self):
        grams = {g: head for g, n, head in ngrams("Thai basil fried rice with chicken")}
        self.assertTrue(grams["fried rice"])
        self.assertNotIn("chicken", grams)
        self.assertNotIn("rosemary", {g for g, _, _ in ngrams("Sea bass fillet with rosemary")})

    def test_cuisine_keys(self):
        self.assertEqual(cuisine_keys("French"), ["french cuisine"])
        self.assertEqual(cuisine_keys("Thai and South-East Asian"),
                         ["thai cuisine", "south east asian cuisine", "southeast asian cuisine"])
        self.assertEqual(cuisine_keys("East European"), ["eastern european cuisine"])
        self.assertEqual(cuisine_keys(None), [])


if __name__ == "__main__":
    unittest.main()
