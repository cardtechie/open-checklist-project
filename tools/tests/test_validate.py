"""Tests for tools/validate.py: the `base: false` (parallel-only row) coverage check,
symlink rejection, and the category-vs-sports check (stdlib unittest; fixtures built in temp dirs)."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import validate as v  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

U1 = "11111111-1111-4111-8111-111111111111"
U2 = "22222222-2222-4222-8222-222222222222"
U3 = "33333333-3333-4333-8333-333333333333"
SET_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
NODE_UUID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def schemas():
    sd = REPO / "schemas"
    return {k: v.load_schema(sd / k / "schema.yaml") for k in ("set", "manifest", "checklist")}


def run_set(rows, parallels, sections=None):
    """Write a one-node set and return the validator's error list."""
    with tempfile.TemporaryDirectory() as root:
        d = Path(root) / "s1"
        (d / "checklists").mkdir(parents=True)
        (d / "set.yaml").write_text(yaml.safe_dump({
            "set_id": "s1", "uuid": SET_UUID, "name": "S1", "genre": "Sports",
            "category": ["NFL"], "manufacturer": "M",
            "source": {"name": "Test", "url": "https://example.com"}}))
        node = {"id": "n1", "uuid": NODE_UUID, "name": "N1", "parallels": parallels}
        if sections:
            node["sections"] = sections
        (d / "manifest.yaml").write_text(yaml.safe_dump({"set_id": "s1", "base_sets": [node]}))
        (d / "checklists" / "n1.yaml").write_text(yaml.safe_dump(rows))
        rep = v.Report()
        v.validate_v03(d, schemas(), rep)
        return rep.errors


def base_false_errors(errors):
    return [e for e in errors if "base: false" in e]


class ParallelCoversTest(unittest.TestCase):
    def test_default_covers_all(self):
        self.assertTrue(v.parallel_covers("all", "1", []))
        self.assertTrue(v.parallel_covers(None, "1", []))

    def test_numbers_and_except(self):
        self.assertTrue(v.parallel_covers({"numbers": ["1"]}, "1", []))
        self.assertFalse(v.parallel_covers({"numbers": ["2"]}, "1", []))
        self.assertFalse(v.parallel_covers({"except": ["1"]}, "1", []))
        self.assertTrue(v.parallel_covers({"except": ["2"]}, "1", []))

    def test_malformed_values_never_raise(self):
        secs = [{"id": "a", "numbers": ["1"]}, {"id": {"bad": 1}, "numbers": ["1"]}]
        # Mapping inside applies_to.sections, non-list containers, unhashable section id.
        self.assertTrue(v.parallel_covers({"sections": ["a", {"x": 1}]}, "1", secs))
        self.assertFalse(v.parallel_covers({"sections": [{"x": 1}]}, "1", secs))
        self.assertFalse(v.parallel_covers({"sections": "a"}, "1", secs))
        self.assertFalse(v.parallel_covers({"sections": ["a"]}, "1", "not-a-list"))
        self.assertFalse(v.parallel_covers({"numbers": 5}, "1", []))
        self.assertTrue(v.parallel_covers({"except": 5}, "1", []))

    def test_sections(self):
        secs = [{"id": "a", "numbers": ["1"]}, {"id": "b", "numbers": ["2"]}]
        self.assertTrue(v.parallel_covers({"sections": ["a"]}, "1", secs))
        self.assertFalse(v.parallel_covers({"sections": ["b"]}, "1", secs))


class BaseFalseValidationTest(unittest.TestCase):
    def test_covered_by_parallel_passes(self):
        errors = run_set([{"number": "1", "uuid": U1, "base": False}], [{"name": "Gold"}])
        self.assertEqual(errors, [])

    def test_no_parallels_fails(self):
        errors = run_set([{"number": "1", "uuid": U1, "base": False}], [])
        self.assertEqual(len(base_false_errors(errors)), 1, errors)

    def test_excluded_by_except_fails(self):
        errors = run_set([{"number": "1", "uuid": U1, "base": False}],
                         [{"name": "Gold", "applies_to": {"except": ["1"]}}])
        self.assertEqual(len(base_false_errors(errors)), 1, errors)

    def test_covered_via_sections_passes(self):
        rows = [{"number": "1", "uuid": U1, "base": False}, {"number": "2", "uuid": U2}]
        sections = [{"id": "a", "name": "A", "numbers": ["1"]}, {"id": "b", "name": "B", "numbers": ["2"]}]
        errors = run_set(rows, [{"name": "Gold", "applies_to": {"sections": ["a"]}}], sections)
        self.assertEqual(errors, [])

    def test_not_covered_via_sections_fails(self):
        rows = [{"number": "1", "uuid": U1, "base": False}, {"number": "2", "uuid": U2}]
        sections = [{"id": "a", "name": "A", "numbers": ["1"]}, {"id": "b", "name": "B", "numbers": ["2"]}]
        errors = run_set(rows, [{"name": "Gold", "applies_to": {"sections": ["b"]}}], sections)
        self.assertEqual(len(base_false_errors(errors)), 1, errors)

    def test_default_rows_unaffected(self):
        errors = run_set([{"number": "1", "uuid": U1}, {"number": "2", "uuid": U2, "base": True}], [])
        self.assertEqual(errors, [])

    def test_non_boolean_base_is_schema_error(self):
        errors = run_set([{"number": "1", "uuid": U1, "base": "no"}], [{"name": "Gold"}])
        self.assertTrue(any("schema" in e and "base" in e for e in errors), errors)

    def test_only_uncovered_row_reported(self):
        rows = [{"number": "1", "uuid": U1, "base": False},
                {"number": "2", "uuid": U2, "base": False},
                {"number": "3", "uuid": U3}]
        errors = run_set(rows, [{"name": "Gold", "applies_to": {"numbers": ["1"]}}])
        be = base_false_errors(errors)
        self.assertEqual(len(be), 1, errors)
        self.assertIn("card 2", be[0])


class SymlinkRejectionTest(unittest.TestCase):
    """Any symlink under data/ is an error (#129): validate.main must exit non-zero."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def run_main(self, data_dir=None):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = v.main(["validate.py", str(data_dir or self.data), str(REPO / "schemas")])
        return rc, out.getvalue()

    def test_clean_tree_passes(self):
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)

    def test_file_symlink_is_rejected(self):
        (self.root / "real.yaml").write_text("x: 1\n")
        (self.data / "link.yaml").symlink_to(self.root / "real.yaml")
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)
        self.assertIn("link.yaml", out)
        self.assertIn("symlinks are not allowed under data/", out)

    def test_directory_symlink_is_rejected(self):
        (self.root / "elsewhere").mkdir()
        (self.data / "genre").symlink_to(self.root / "elsewhere", target_is_directory=True)
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)
        self.assertIn("symlinks are not allowed under data/", out)

    def test_dangling_symlink_is_rejected(self):
        (self.data / "gone.yaml").symlink_to(self.root / "missing.yaml")
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)
        self.assertIn("gone.yaml", out)

    def test_directory_symlink_cycle_does_not_hang(self):
        (self.data / "loop").symlink_to(self.data, target_is_directory=True)
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)

    def test_symlink_beside_a_real_set_fails_the_run(self):
        d = self.data / "football" / "s1"
        d.mkdir(parents=True)
        (self.data / "football" / "alias").symlink_to(d, target_is_directory=True)
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)
        self.assertIn("football/alias", out)

    def test_symlinked_data_dir_is_rejected(self):
        link = self.root / "linked-data"
        link.symlink_to(self.data, target_is_directory=True)
        rc, out = self.run_main(link)
        self.assertEqual(rc, 1, out)


class CategoryRepeatsSportTests(unittest.TestCase):
    def test_equal_values_flagged(self):
        self.assertEqual(v.category_repeats_sport({"category": ["Baseball"], "sports": ["Baseball"]}), ["Baseball"])

    def test_case_insensitive_match_flagged(self):
        self.assertEqual(v.category_repeats_sport({"category": ["football"], "sports": ["Football"]}), ["football"])

    def test_league_passes(self):
        self.assertEqual(v.category_repeats_sport({"category": ["MLB"], "sports": ["Baseball"]}), [])

    def test_missing_or_non_list_fields_do_not_crash(self):
        for doc in (None, {}, {"category": "MLB", "sports": ["Baseball"]},
                    {"category": ["MLB"], "sports": None}, {"category": [1], "sports": [2]}):
            self.assertEqual(v.category_repeats_sport(doc), [])


if __name__ == "__main__":
    unittest.main()
