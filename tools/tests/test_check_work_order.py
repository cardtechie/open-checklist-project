"""Unit tests for tools/check_work_order.py (stdlib unittest; fixtures built inline)."""
import copy
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_work_order as cwo  # noqa: E402

UUID = "a1e7c40a-d72f-47ca-860d-6d4f603b876f"

BLOCK = """<!-- ocp-discover:v1 -->
Resolved by Discover.

```yaml
name: 2025 Panini Prizm Draft Picks
genre: Sports
sports: [Football]
year: 2025
sources:
  - url: https://example.org/2025-prizm-draft-picks
    card_count: 100
    parallels_listed: true
subsets:
  - name: Rookie Autographs
    type: autograph
    card_count: 40
    parallels_listed: true
  - name: Draft Class Inserts
    type: insert
    card_count: 20
    parallels_listed: false
```
"""


def comment(body, created="2026-10-01T00:00:00Z", assoc="MEMBER"):
    return {"body": body, "created_at": created, "author_association": assoc}


def ready_payload():
    return {
        "issue": {"number": 77, "state": "open", "title": "[Work Order] 2025 Panini Prizm Draft Picks (Football)",
                  "type": {"name": "Work Order"}, "labels": []},
        "field_values": [
            {"issue_field_id": 44649933, "issue_field_name": "set_id", "value": "2025-panini-prizm-draft-picks"},
            {"issue_field_id": 44650144, "issue_field_name": "Reserved set UUID", "value": UUID},
        ],
        "comments": [comment("unrelated"), comment(BLOCK)],
    }


class CheckWorkOrderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name) / "data"
        (self.data / "football").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self, payload):
        return cwo.check(payload, self.data)

    def assertSymlinkRejected(self, verdict, path_fragment):
        self.assertFalse(verdict["ready"])
        self.assertTrue(any("symlink under" in r and path_fragment in r for r in verdict["reasons"]),
                        f"symlink reason for {path_fragment!r} not in {verdict['reasons']}")

    def assertNotReady(self, verdict, fragment):
        self.assertFalse(verdict["ready"])
        self.assertTrue(any(fragment in r for r in verdict["reasons"]),
                        f"{fragment!r} not in {verdict['reasons']}")

    def test_block_with_standing_rule_note_line_is_ready(self):
        # #118: a block written under a standing rule carries a note line below the
        # yaml block citing the rule; the checker reads only the yaml block.
        payload = ready_payload()
        payload["comments"][-1] = comment(BLOCK + "\nstanding rule subset-ladder-checklist-insider\n")
        v = self.run_check(payload)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["name"], "2025 Panini Prizm Draft Picks")

    def test_ready(self):
        v = self.run_check(ready_payload())
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["set_id"], "2025-panini-prizm-draft-picks")
        self.assertEqual(v["reserved_uuid"], UUID)
        self.assertEqual(v["name"], "2025 Panini Prizm Draft Picks")
        self.assertEqual(v["name_source"], "discover-block")
        self.assertEqual(v["sports"], ["Football"])
        self.assertEqual(v["year"], 2025)
        self.assertEqual(v["sources"], [{"url": "https://example.org/2025-prizm-draft-picks",
                                         "card_count": 100, "parallels_listed": True}])

    # --- item 1
    def test_wrong_type(self):
        p = ready_payload()
        p["issue"]["type"] = {"name": "Task"}
        self.assertNotReady(self.run_check(p), "issue type")

    def test_label_alone_is_not_enough(self):
        p = ready_payload()
        p["issue"]["type"] = None
        p["issue"]["labels"] = [{"name": "work-order"}]
        self.assertNotReady(self.run_check(p), "issue type")

    def test_closed(self):
        p = ready_payload()
        p["issue"]["state"] = "closed"
        self.assertNotReady(self.run_check(p), "not open")

    def test_pull_request(self):
        p = ready_payload()
        p["issue"]["pull_request"] = {"url": "x"}
        self.assertNotReady(self.run_check(p), "pull request")

    # --- item 2
    def test_missing_set_id(self):
        p = ready_payload()
        p["field_values"] = p["field_values"][1:]
        self.assertNotReady(self.run_check(p), "set_id is empty")

    def test_bad_slug(self):
        p = ready_payload()
        p["field_values"][0]["value"] = "2025 Panini Prizm"
        self.assertNotReady(self.run_check(p), "not a lowercase slug")

    def test_set_id_with_surrounding_whitespace_rejected(self):
        p = ready_payload()
        p["field_values"][0]["value"] = " 2025-panini-prizm-draft-picks "
        self.assertNotReady(self.run_check(p), "surrounding whitespace")

    def test_set_id_dir_collision(self):
        (self.data / "football" / "2025-panini-prizm-draft-picks").mkdir()
        self.assertNotReady(self.run_check(ready_payload()), "already has a data directory")

    def own_set_dir(self, set_uuid=UUID, genre="football", set_id="2025-panini-prizm-draft-picks"):
        d = self.data / genre / set_id
        (d / "checklists").mkdir(parents=True)
        (d / "set.yaml").write_text(f"uuid: {set_uuid}\nset_id: {set_id}\nname: x\n")
        (d / "checklists" / "base.yaml").write_text(f"- number: '1'\n  uuid: {set_uuid}\n")
        return d

    def test_own_set_branch_is_ready(self):
        # #121: run from the set's own PR branch, its directory and reserved UUID
        # are the work order's own output, not collisions.
        self.own_set_dir()
        v = self.run_check(ready_payload())
        self.assertTrue(v["ready"], v["reasons"])

    def test_own_set_branch_with_uppercase_reserved_uuid_is_ready(self):
        self.own_set_dir()
        p = ready_payload()
        p["field_values"][1]["value"] = UUID.upper()
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])

    def test_set_id_dir_with_other_uuid_is_collision(self):
        self.own_set_dir(set_uuid="0b8a5d39-1c3e-4f7a-9d2b-5e6f7a8b9c0d")
        self.assertNotReady(self.run_check(ready_payload()), "already has a data directory")

    def test_set_id_dir_without_set_yaml_is_collision(self):
        d = self.data / "football" / "2025-panini-prizm-draft-picks"
        d.mkdir()
        (d / "base.yaml").write_text(f"uuid: {UUID}\n")
        v = self.run_check(ready_payload())
        self.assertNotReady(v, "already has a data directory")
        self.assertNotReady(v, "already used")

    def test_set_id_dir_in_second_genre_is_collision(self):
        self.own_set_dir()
        (self.data / "baseball" / "2025-panini-prizm-draft-picks").mkdir(parents=True)
        self.assertNotReady(self.run_check(ready_payload()), "already has a data directory")

    def test_own_set_dir_in_two_genres_is_collision(self):
        # Two fully populated directories with the same set_id both carrying the
        # reserved UUID: only one can be the work order's own output.
        self.own_set_dir()
        self.own_set_dir(genre="baseball")
        v = self.run_check(ready_payload())
        self.assertNotReady(v, "already has a data directory")
        self.assertNotReady(v, "already used")

    def test_symlinked_set_dir_is_rejected(self):
        # Aliasing data/<genre>/<set_id> to another in-tree set directory is a symlink
        # under data/, and any symlink there is an error.
        other = self.own_set_dir(set_id="other-set")
        (self.data / "football" / "2025-panini-prizm-draft-picks").symlink_to(
            other, target_is_directory=True)
        self.assertSymlinkRejected(self.run_check(ready_payload()),
                                   "football/2025-panini-prizm-draft-picks")

    def test_symlinked_set_yaml_is_rejected(self):
        other = self.own_set_dir(set_id="other-set")
        d = self.data / "football" / "2025-panini-prizm-draft-picks"
        d.mkdir(parents=True)
        (d / "set.yaml").symlink_to(other / "set.yaml")
        self.assertSymlinkRejected(self.run_check(ready_payload()),
                                   "2025-panini-prizm-draft-picks/set.yaml")

    def test_own_set_dir_with_invalid_reserved_uuid_is_collision(self):
        self.own_set_dir()
        p = ready_payload()
        p["field_values"][1]["value"] = "not-a-uuid"
        self.assertNotReady(self.run_check(p), "already has a data directory")

    def test_reserved_uuid_elsewhere_still_collides_on_own_branch(self):
        self.own_set_dir()
        d = self.data / "football" / "other-set"
        d.mkdir(parents=True)
        (d / "set.yaml").write_text(f"uuid: {UUID}\n")
        v = self.run_check(ready_payload())
        self.assertNotReady(v, "already used")
        self.assertFalse(any("already has a data directory" in r for r in v["reasons"]))

    def test_file_symlink_into_own_set_dir_is_rejected(self):
        own = self.own_set_dir()
        d = self.data / "football" / "other-set"
        d.mkdir(parents=True)
        (d / "alias.yaml").symlink_to(own / "set.yaml")
        self.assertSymlinkRejected(self.run_check(ready_payload()), "other-set/alias.yaml")

    def test_directory_symlink_into_own_set_dir_is_rejected(self):
        own = self.own_set_dir()
        (self.data / "football" / "other-set").symlink_to(own, target_is_directory=True)
        self.assertSymlinkRejected(self.run_check(ready_payload()), "football/other-set")

    def test_directory_symlink_cycle_does_not_hang(self):
        self.own_set_dir()
        (self.data / "football" / "loop").symlink_to(self.data, target_is_directory=True)
        self.assertSymlinkRejected(self.run_check(ready_payload()), "football/loop")

    def test_directory_symlink_outside_data_root_is_rejected_not_read(self):
        # The target lies outside data/: it is rejected like any other symlink, and
        # nothing out there is read, so the reserved UUID sitting in it is not reported.
        self.own_set_dir()
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        (outside / "set.yaml").write_text(f"uuid: {UUID}\n")
        (self.data / "football" / "escape").symlink_to(outside, target_is_directory=True)
        v = self.run_check(ready_payload())
        self.assertSymlinkRejected(v, "football/escape")
        self.assertFalse(any("already used" in r for r in v["reasons"]), v["reasons"])

    def test_dangling_symlink_is_rejected(self):
        (self.data / "football" / "gone.yaml").symlink_to(self.data / "missing.yaml")
        self.assertSymlinkRejected(self.run_check(ready_payload()), "football/gone.yaml")

    def test_symlinked_data_dir_is_rejected(self):
        real = Path(self._tmp.name) / "real-data"
        real.mkdir()
        link = Path(self._tmp.name) / "linked-data"
        link.symlink_to(real, target_is_directory=True)
        v = cwo.check(ready_payload(), link)
        self.assertNotReady(v, "symlink under")

    def test_many_symlinks_are_counted_and_capped(self):
        n = cwo.SYMLINK_REASON_LIMIT + 3
        for i in range(n):
            (self.data / "football" / f"link{i}.yaml").symlink_to(self.data / "missing.yaml")
        v = self.run_check(ready_payload())
        reason = next(r for r in v["reasons"] if "symlink under" in r)
        self.assertIn(f"{n} found", reason)
        self.assertIn("and 3 more", reason)
        self.assertEqual(sum("symlink under" in r for r in v["reasons"]), 1)

    def test_no_symlinks_is_still_ready(self):
        self.own_set_dir()
        self.assertTrue(self.run_check(ready_payload())["ready"])

    def test_own_set_yaml_uuid_with_whitespace_is_not_owned(self):
        d = self.own_set_dir()
        (d / "set.yaml").write_text(f'uuid: " {UUID} "\nset_id: x\nname: x\n')
        self.assertNotReady(self.run_check(ready_payload()), "already has a data directory")

    def test_field_resolved_by_id_when_name_absent(self):
        p = ready_payload()
        for f in p["field_values"]:
            del f["issue_field_name"]
        self.assertTrue(self.run_check(p)["ready"])

    # --- item 3
    def test_missing_uuid(self):
        p = ready_payload()
        p["field_values"] = p["field_values"][:1]
        self.assertNotReady(self.run_check(p), "Reserved set UUID is empty")

    def test_bad_uuid(self):
        p = ready_payload()
        p["field_values"][1]["value"] = "not-a-uuid"
        self.assertNotReady(self.run_check(p), "not a valid UUID")

    def test_non_hyphenated_uuid_forms_rejected(self):
        for form in ("{" + UUID + "}", "urn:uuid:" + UUID, UUID.replace("-", "")):
            p = ready_payload()
            p["field_values"][1]["value"] = form
            self.assertNotReady(self.run_check(p), "not a valid UUID")

    def test_reserved_uuid_returned_unchanged(self):
        p = ready_payload()
        p["field_values"][1]["value"] = UUID.upper()
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["reserved_uuid"], UUID.upper())

    def test_uppercase_uuid_collides_with_lowercase(self):
        d = self.data / "football" / "other-set"
        d.mkdir(parents=True)
        (d / "set.yaml").write_text(f"uuid: {UUID}\n")
        p = ready_payload()
        p["field_values"][1]["value"] = UUID.upper()
        self.assertNotReady(self.run_check(p), "already used")

    def test_uuid_collision(self):
        d = self.data / "football" / "other-set" / "checklists"
        d.mkdir(parents=True)
        (d / "base.yaml").write_text(f"- number: '1'\n  uuid: {UUID.upper()}\n")
        self.assertNotReady(self.run_check(ready_payload()), "already used")

    # --- item 4
    def test_no_discover_block(self):
        p = ready_payload()
        p["comments"] = [comment("hello")]
        self.assertNotReady(self.run_check(p), "no discover block")

    def test_untrusted_discover_block_ignored(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, assoc="NONE")]
        self.assertNotReady(self.run_check(p), "owner, member or collaborator")

    def test_newest_block_wins(self):
        p = ready_payload()
        newer = BLOCK.replace("card_count: 100", "card_count: 110")
        p["comments"] = [comment(newer, "2026-10-05T00:00:00Z"), comment(BLOCK, "2026-10-01T00:00:00Z")]
        self.assertEqual(self.run_check(p)["sources"][0]["card_count"], 110)

    def test_newest_untrusted_block_does_not_override(self):
        p = ready_payload()
        evil = BLOCK.replace("https://example.org/", "https://evil.example/")
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         comment(evil, "2026-10-05T00:00:00Z", assoc="NONE")]
        v = self.run_check(p)
        self.assertTrue(v["ready"])
        self.assertIn("example.org", v["sources"][0]["url"])

    def test_stop_newer_than_block_revokes_it(self):
        p = ready_payload()
        stop = "<!-- ocp-discover-stop:v1 -->\nreason: source-disagreement\n\n**Discover stopped.**\n"
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"), comment(stop, "2026-10-05T00:00:00Z")]
        v = self.run_check(p)
        self.assertNotReady(v, "discover stopped (source-disagreement)")
        self.assertEqual(v["sources"], [])

    def test_stop_patched_after_block_revokes_it(self):
        # A re-run PATCHes its earlier stop in place: updated_at, not created_at, counts.
        p = ready_payload()
        stop = comment("<!-- ocp-discover-stop:v1 -->\nreason: api-mismatch\n", "2026-09-01T00:00:00Z")
        stop["updated_at"] = "2026-10-05T00:00:00Z"
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"), stop]
        self.assertNotReady(self.run_check(p), "discover stopped (api-mismatch)")

    def test_block_rewritten_after_stop_is_effective(self):
        p = ready_payload()
        block = comment(BLOCK, "2026-09-01T00:00:00Z")
        block["updated_at"] = "2026-10-05T00:00:00Z"
        p["comments"] = [block, comment("<!-- ocp-discover-stop:v1 -->\nreason: no-source\n",
                                        "2026-10-01T00:00:00Z")]
        self.assertTrue(self.run_check(p)["ready"])

    def test_rerun_patching_older_block_makes_it_effective(self):
        # Two trusted blocks; a re-run PATCHes the OLDER one, so it is the last written.
        p = ready_payload()
        older = comment(BLOCK.replace("card_count: 100", "card_count: 120"), "2026-09-01T00:00:00Z")
        older["updated_at"] = "2026-10-10T00:00:00Z"
        newer = comment(BLOCK, "2026-10-01T00:00:00Z")
        p["comments"] = [older, newer]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["sources"][0]["card_count"], 120)

    def test_stop_older_than_patched_older_block_does_not_revoke(self):
        # The stop post-dates the newer block's creation but pre-dates the re-run
        # that PATCHed the older block, so the patched block is effective.
        p = ready_payload()
        older = comment(BLOCK.replace("card_count: 100", "card_count: 120"), "2026-09-01T00:00:00Z")
        older["updated_at"] = "2026-10-10T00:00:00Z"
        newer = comment(BLOCK, "2026-10-01T00:00:00Z")
        stop = comment("<!-- ocp-discover-stop:v1 -->\nreason: source-disagreement\n",
                       "2026-10-05T00:00:00Z")
        p["comments"] = [older, newer, stop]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["sources"][0]["card_count"], 120)

    def test_untrusted_stop_does_not_revoke(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         comment("<!-- ocp-discover-stop:v1 -->\nreason: no-source\n",
                                 "2026-10-05T00:00:00Z", assoc="NONE")]
        self.assertTrue(self.run_check(p)["ready"])

    # --- reservation stops (ocp-reserve-stop:v1, written by the reserve workflow)
    RESERVE_STOP = ("<!-- ocp-reserve-stop:v1 -->\n\u23f8 **Identity not reserved** \u2014 the pinned "
                    "`Reserved set UUID` (`a`) differs from the Set UUID recorded in the body (`b`). "
                    "Nothing was written. Resolve it on the issue and re-run the workflow.")
    RESERVE_OK = "<!-- ocp-reserve:v1 -->\nrun: api-lookup\n\U0001f516 Reserved identity \u2014 `set_id`: `x`."
    RESERVE_OK_ISSUE_EVENT = ("<!-- ocp-reserve:v1 -->\nrun: issue-event\n\U0001f516 Identity confirmed "
                              "\u2014 `set_id`: `x`. Supersedes the earlier `ocp-reserve-stop:v1` comment.")
    RESERVE_OK_UNTAGGED = "<!-- ocp-reserve:v1 -->\n\U0001f516 Reserved identity \u2014 `set_id`: `x`."
    RESERVE_STOP_API = ("<!-- ocp-reserve-stop:v1 -->\nreason: api-uuid-mismatch\n\u23f8 **Identity not "
                        "reserved** \u2014 the pinned `Reserved set UUID` (`a`) differs from the Trading "
                        "Card API set's UUID (`c`). Nothing was written. Resolve it on the issue and "
                        "re-run the workflow.")

    @staticmethod
    def bot(body, created, updated=None):
        c = comment(body, created, assoc="NONE")
        c["user"] = {"login": "github-actions[bot]", "type": "Bot"}
        if updated:
            c["updated_at"] = updated
        return c

    def test_reserve_stop_newer_than_block_makes_not_ready(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z")]
        v = self.run_check(p)
        self.assertNotReady(v, "identity reservation stopped (the pinned `Reserved set UUID` (`a`) "
                               "differs from the Set UUID recorded in the body (`b`))")
        self.assertEqual(v["sources"], [])

    def test_reserve_stop_patched_after_block_makes_not_ready(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-09-01T00:00:00Z", "2026-10-05T00:00:00Z")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_discover_block_newer_than_reserve_stop_does_not_clear_it(self):
        p = ready_payload()
        p["comments"] = [self.bot(self.RESERVE_STOP, "2026-09-01T00:00:00Z"),
                         comment(BLOCK, "2026-10-01T00:00:00Z")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_discover_block_rewritten_after_reserve_stop_does_not_clear_it(self):
        p = ready_payload()
        block = comment(BLOCK, "2026-09-01T00:00:00Z")
        block["updated_at"] = "2026-10-10T00:00:00Z"
        p["comments"] = [block, self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_rerun_window_between_block_and_lookup_is_not_ready(self):
        """Discover re-runs after a reserve stop: it posts a new block before its
        dispatch has re-checked the UUID. That window is not Ready; the dispatch's
        api-lookup reserve comment, written after the stop, is what makes it Ready."""
        stop = self.bot(self.RESERVE_STOP_API, "2026-10-05T00:00:00Z")
        block = comment(BLOCK, "2026-10-06T00:00:00Z")
        p = ready_payload()
        p["comments"] = [stop, block]
        self.assertNotReady(self.run_check(p), "identity reservation stopped (api-uuid-mismatch: ")
        p["comments"] = [stop, block, self.bot(self.RESERVE_OK, "2026-10-07T00:00:00Z")]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["sources"][0]["card_count"], 100)

    def test_normal_discover_flow_without_a_stop_is_ready(self):
        """No stop ever: block, then dispatch, then the api-lookup reserve comment."""
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z")]
        self.assertTrue(self.run_check(p)["ready"])
        p["comments"].append(self.bot(self.RESERVE_OK, "2026-10-02T00:00:00Z"))
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])

    def test_member_api_lookup_reservation_does_not_clear_reserve_stop(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z"),
                         comment(self.RESERVE_OK, "2026-10-06T00:00:00Z")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_reservation_written_after_reserve_stop_is_ready(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z"),
                         self.bot(self.RESERVE_OK, "2026-09-01T00:00:00Z", "2026-10-06T00:00:00Z")]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["sources"][0]["card_count"], 100)

    def test_issue_event_reservation_after_reserve_stop_does_not_clear_it(self):
        for ok in (self.RESERVE_OK_ISSUE_EVENT, self.RESERVE_OK_UNTAGGED):
            p = ready_payload()
            p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                             self.bot(self.RESERVE_STOP_API, "2026-10-05T00:00:00Z"),
                             self.bot(ok, "2026-09-01T00:00:00Z", "2026-10-06T00:00:00Z")]
            self.assertNotReady(self.run_check(p), "identity reservation stopped (api-uuid-mismatch: ")

    def test_api_mismatch_stop_then_label_event_then_matching_lookup(self):
        """The sequence the reserve workflow produces: a Discover dispatch stops on an API
        UUID mismatch, a later label event changes nothing (and must not be read as a
        clearing), then a Discover dispatch whose lookup matches rewrites the reserve
        comment as a lookup run."""
        block = comment(BLOCK, "2026-10-01T00:00:00Z")
        # Before any stop, an issue-event run had written its reserve comment.
        early = self.bot(self.RESERVE_OK_ISSUE_EVENT, "2026-09-01T00:00:00Z")
        stop = self.bot(self.RESERVE_STOP_API, "2026-10-05T00:00:00Z")
        p = ready_payload()
        p["comments"] = [early, block, stop]
        self.assertNotReady(self.run_check(p), "identity reservation stopped (api-uuid-mismatch: ")
        # A label event: even if a reserve comment from it were (wrongly) rewritten after
        # the stop, it is tagged issue-event and does not clear the stop.
        relabel = self.bot(self.RESERVE_OK_ISSUE_EVENT, "2026-09-01T00:00:00Z", "2026-10-06T00:00:00Z")
        p["comments"] = [relabel, block, stop]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")
        # The matching lookup dispatch rewrites the same comment as a lookup run.
        cleared = self.bot(self.RESERVE_OK, "2026-09-01T00:00:00Z", "2026-10-07T00:00:00Z")
        p["comments"] = [cleared, block, stop]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])

    def test_reservation_older_than_reserve_stop_does_not_clear_it(self):
        p = ready_payload()
        p["comments"] = [self.bot(self.RESERVE_OK, "2026-09-01T00:00:00Z"),
                         comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_reserve_stop_from_trusted_member_counts(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         comment(self.RESERVE_STOP, "2026-10-05T00:00:00Z")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_untrusted_reserve_stop_does_not_revoke(self):
        p = ready_payload()
        spoof = comment(self.RESERVE_STOP, "2026-10-05T00:00:00Z", assoc="NONE")
        spoof["user"] = {"login": "github-actions", "type": "User"}
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"), spoof]
        self.assertTrue(self.run_check(p)["ready"])

    def test_untrusted_reservation_does_not_clear_reserve_stop(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z"),
                         comment(self.RESERVE_OK, "2026-10-06T00:00:00Z", assoc="NONE")]
        self.assertNotReady(self.run_check(p), "identity reservation stopped")

    def test_reserve_stop_with_no_discover_block_reports_both(self):
        p = ready_payload()
        p["comments"] = [self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z")]
        v = self.run_check(p)
        self.assertNotReady(v, "identity reservation stopped")
        self.assertNotReady(v, "no discover block comment")

    def test_reserve_and_discover_stops_both_reported(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         self.bot(self.RESERVE_STOP, "2026-10-05T00:00:00Z"),
                         comment("<!-- ocp-discover-stop:v1 -->\nreason: identity-conflict\n",
                                 "2026-10-06T00:00:00Z")]
        v = self.run_check(p)
        self.assertNotReady(v, "identity reservation stopped")
        self.assertNotReady(v, "discover stopped (identity-conflict)")

    def test_block_without_fenced_yaml(self):
        p = ready_payload()
        p["comments"] = [comment("<!-- ocp-discover:v1 -->\nsources: none here")]
        self.assertNotReady(self.run_check(p), "no fenced yaml")

    def test_malformed_yaml(self):
        p = ready_payload()
        p["comments"] = [comment("<!-- ocp-discover:v1 -->\n```yaml\nsources: [\n```\n")]
        self.assertNotReady(self.run_check(p), "malformed")

    def test_no_sources(self):
        p = ready_payload()
        p["comments"] = [comment("<!-- ocp-discover:v1 -->\n```yaml\nname: X\n```\n")]
        self.assertNotReady(self.run_check(p), "no sources")

    def test_bad_card_counts(self):
        for bad in ("0", "-3", "'100'", "true", "12.5"):
            p = ready_payload()
            p["comments"] = [comment(BLOCK.replace("card_count: 100", f"card_count: {bad}"))]
            self.assertNotReady(self.run_check(p), "card_count")

    def test_bad_url(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK.replace("https://example.org/2025-prizm-draft-picks",
                                               "ftp://example.org/x"))]
        self.assertNotReady(self.run_check(p), "not http/https")

    def test_malformed_bracketed_url_is_not_ready(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK.replace("https://example.org/2025-prizm-draft-picks", "http://[::1"))]
        self.assertNotReady(self.run_check(p), "not http/https")

    def test_non_public_source_hosts_rejected(self):
        for bad in ("http://localhost/x", "http://127.0.0.1/x", "http://169.254.169.254/latest/meta-data/",
                    "http://10.0.0.5/x", "http://192.168.1.1/x", "http://[::1]/x", "http://[fd00::1]/x",
                    "http://2130706433/x", "http://0x7f.1/x", "http://metadata.google.internal/x",
                    "http://printer.local/x", "http://intranet/x", "https://user:pw@example.org/x",
                    "http://example.org:notaport/x"):
            p = ready_payload()
            p["comments"] = [comment(BLOCK.replace("https://example.org/2025-prizm-draft-picks", bad))]
            self.assertNotReady(self.run_check(p), "source 1 url")

    def test_public_source_hosts_accepted(self):
        for good in ("https://www.beckett.com/x", "http://93.184.216.34/x", "https://example.org:8443/x"):
            p = ready_payload()
            p["comments"] = [comment(BLOCK.replace("https://example.org/2025-prizm-draft-picks", good))]
            self.assertTrue(self.run_check(p)["ready"], good)

    def test_name_falls_back_to_title(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK.replace("name: 2025 Panini Prizm Draft Picks\n", ""))]
        v = self.run_check(p)
        self.assertTrue(v["ready"])
        self.assertEqual(v["name"], "2025 Panini Prizm Draft Picks (Football)")
        self.assertEqual(v["name_source"], "title")

    def test_subsets_are_echoed_in_the_verdict(self):
        v = self.run_check(ready_payload())
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["subsets"], [
            {"name": "Rookie Autographs", "type": "autograph", "card_count": 40, "parallels_listed": True},
            {"name": "Draft Class Inserts", "type": "insert", "card_count": 20, "parallels_listed": False}])

    def test_base_only_product_says_so_with_an_empty_list(self):
        head = BLOCK.split("subsets:")[0]
        p = ready_payload()
        p["comments"] = [comment(head + "subsets: []\n```\n")]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["subsets"], [])

    def test_absent_subsets_is_not_ready(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK.split("subsets:")[0] + "```\n")]
        self.assertNotReady(self.run_check(p), "has no subsets")

    def test_malformed_subsets_are_not_ready(self):
        cases = {
            "subsets must be a list": "subsets: Rookie Autographs\n",
            "subset 1 is not a mapping": "subsets: [just-a-name]\n",
            "subset 1 name must be a non-empty string": "subsets:\n  - {name: ' ', type: insert, card_count: 5}\n",
            "subset 1 type must be one of": "subsets:\n  - {name: A, type: parallel, card_count: 5}\n",
            "subset 1 card_count must be a positive integer": "subsets:\n  - {name: A, type: insert, card_count: 0}\n",
            "subset 1 parallels_listed must be true or false":
                "subsets:\n  - {name: A, type: insert, card_count: 5, parallels_listed: 'yes'}\n",
            "repeats an earlier subset":
                "subsets:\n  - {name: A, type: insert, card_count: 5, parallels_listed: false}\n  - {name: ' a ', type: relic, card_count: 5}\n",
        }
        for reason, tail in cases.items():
            p = ready_payload()
            p["comments"] = [comment(BLOCK.split("subsets:")[0] + tail + "```\n")]
            self.assertNotReady(self.run_check(p), reason)

    def test_absent_parallels_listed_is_not_ready(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK.split("subsets:")[0]
                                 + "subsets:\n  - {name: A, type: insert, card_count: 5}\n```\n")]
        self.assertNotReady(self.run_check(p), "subset 1 parallels_listed must be true or false")

    def test_bad_genre(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK.replace("genre: Sports", "genre: Football"))]
        self.assertNotReady(self.run_check(p), "genre must be one of")

    # --- CLI
    def test_cli_from_json_exit_codes(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "wo.json"
            f.write_text(json.dumps(ready_payload()))
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cwo.main(["--from-json", str(f), "--data-dir", str(self.data)])
            self.assertEqual(rc, cwo.EXIT_READY)
            self.assertTrue(json.loads(buf.getvalue())["ready"])

            bad = copy.deepcopy(ready_payload())
            bad["comments"] = []
            f.write_text(json.dumps(bad))
            with redirect_stdout(io.StringIO()):
                rc = cwo.main(["--from-json", str(f), "--data-dir", str(self.data)])
            self.assertEqual(rc, cwo.EXIT_NOT_READY)

    def test_cli_usage_errors(self):
        with redirect_stdout(io.StringIO()), unittest.mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(cwo.main([]), cwo.EXIT_USAGE)
            self.assertEqual(cwo.main(["77", "--repo", "bad repo; rm -rf"]), cwo.EXIT_USAGE)
            self.assertEqual(cwo.main(["--from-json", "/nonexistent/x.json"]), cwo.EXIT_USAGE)
            with tempfile.TemporaryDirectory() as t:
                f = Path(t) / "bad-utf8.json"
                f.write_bytes(b'{"issue": {"title": "\xff\xfe"}}')
                self.assertEqual(cwo.main(["--from-json", str(f)]), cwo.EXIT_USAGE)


    # --- operator ruling on a source-disagreement stop (ocp-discover-ruling:v1, #91)
    RULING = ("<!-- ocp-discover-ruling:v1 -->\nRuling on the source-disagreement stop.\n\n"
              "```yaml\nreason: source-disagreement\n"
              "authoritative: https://example.org/2025-prizm-draft-picks\n"
              "drop: [https://example.com/other-list]\n```\n")
    STOP_SD = "<!-- ocp-discover-stop:v1 -->\nreason: source-disagreement\n"

    def ruling(self, created="2026-10-06T00:00:00Z", assoc="MEMBER", body=None, cid=501):
        c = comment(body or self.RULING, created, assoc)
        c["id"] = cid
        return c

    def test_no_ruling_is_null(self):
        self.assertIsNone(self.run_check(ready_payload())["ruling"])

    def test_trusted_ruling_surfaces(self):
        p = ready_payload()
        p["comments"].append(self.ruling())
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["ruling"], {"comment_id": 501,
                                       "authoritative": "https://example.org/2025-prizm-draft-picks",
                                       "drop": ["https://example.com/other-list"]})

    def test_untrusted_ruling_is_ignored(self):
        p = ready_payload()
        p["comments"].append(self.ruling(assoc="NONE"))
        self.assertIsNone(self.run_check(p)["ruling"])

    def test_newer_trusted_ruling_wins_by_updated_at(self):
        p = ready_payload()
        older = self.ruling("2026-10-06T00:00:00Z", cid=601)
        newer_body = self.RULING.replace("https://example.org/2025-prizm-draft-picks",
                                         "https://example.net/checklist")
        newer = self.ruling("2026-10-02T00:00:00Z", body=newer_body, cid=602)
        newer["updated_at"] = "2026-10-08T00:00:00Z"
        p["comments"] += [older, newer]
        v = self.run_check(p)
        self.assertEqual(v["ruling"]["comment_id"], 602)
        self.assertEqual(v["ruling"]["authoritative"], "https://example.net/checklist")

    def test_ruling_drop_defaults_to_empty(self):
        p = ready_payload()
        body = ("<!-- ocp-discover-ruling:v1 -->\n```yaml\nreason: source-disagreement\n"
                "authoritative: https://example.org/x\n```\n")
        p["comments"].append(self.ruling(body=body))
        self.assertEqual(self.run_check(p)["ruling"]["drop"], [])

    def test_malformed_trusted_ruling_is_null_and_adds_no_reason(self):
        bad_bodies = [
            "<!-- ocp-discover-ruling:v1 -->\nno fence here\n",
            "<!-- ocp-discover-ruling:v1 -->\n```yaml\n: [unbalanced\n```\n",
            self.RULING.replace("reason: source-disagreement", "reason: identity-conflict"),
            self.RULING.replace("https://example.org/2025-prizm-draft-picks", "http://127.0.0.1/x"),
            self.RULING.replace("drop: [https://example.com/other-list]", "drop: https://example.com/x"),
            self.RULING.replace("drop: [https://example.com/other-list]", "drop: [ftp://example.com/x]"),
        ]
        for body in bad_bodies:
            p = ready_payload()
            p["comments"].append(self.ruling(body=body))
            v = self.run_check(p)
            self.assertIsNone(v["ruling"], body)
            self.assertTrue(v["ready"], (body, v["reasons"]))

    def test_ruling_alone_does_not_clear_stop(self):
        p = ready_payload()
        p["comments"] = [comment(BLOCK, "2026-10-01T00:00:00Z"),
                         comment(self.STOP_SD, "2026-10-05T00:00:00Z"),
                         self.ruling("2026-10-06T00:00:00Z")]
        v = self.run_check(p)
        self.assertNotReady(v, "discover stopped (source-disagreement)")
        self.assertEqual(v["ruling"]["comment_id"], 501)

    def test_block_after_stop_and_ruling_is_ready_with_ruling(self):
        p = ready_payload()
        p["comments"] = [comment(self.STOP_SD, "2026-10-05T00:00:00Z"),
                         self.ruling("2026-10-06T00:00:00Z"),
                         comment(BLOCK, "2026-10-07T00:00:00Z")]
        v = self.run_check(p)
        self.assertTrue(v["ready"], v["reasons"])
        self.assertEqual(v["ruling"]["authoritative"], "https://example.org/2025-prizm-draft-picks")

    def test_ruling_yaml_the_loader_rejects_outside_yamlerror_is_null(self):
        # yaml.safe_load raises these itself rather than a YAMLError; a malformed
        # trusted ruling must stay `null`, never abort the checker.
        base = ("<!-- ocp-discover-ruling:v1 -->\n```yaml\nreason: source-disagreement\n"
                "authoritative: https://example.org/x\n%s\n```\n")
        extras = {
            "impossible date": "when: 2025-02-30",
            "impossible date key": "? !!timestamp 2025-13-01\n: v",
            "integer over the digit limit": "n: " + "9" * 5000,
            "nesting past the recursion limit": "x: " + "[" * 3000 + "]" * 3000,
        }
        for label, extra in extras.items():
            with self.subTest(label):
                self.assertIsNone(cwo.parse_ruling(base % extra))
                p = ready_payload()
                p["comments"].append(self.ruling(body=base % extra))
                v = self.run_check(p)
                self.assertIsNone(v["ruling"])
                self.assertTrue(v["ready"], v["reasons"])

    def test_ruling_wrong_types_are_null(self):
        head = "<!-- ocp-discover-ruling:v1 -->\n```yaml\n%s\n```\n"
        auth = "authoritative: https://example.org/x"
        bodies = [
            "- a\n- b", "just a scalar", "",
            "reason: [source-disagreement]\n" + auth,
            "reason: source-disagreement\nauthoritative: 5",
            "reason: source-disagreement\nauthoritative: [https://example.org/x]",
            "reason: source-disagreement\nauthoritative: {a: 1}",
            "reason: source-disagreement\nauthoritative: true",
            "reason: source-disagreement\nauthoritative: https://example.org:99999/x",
            "reason: source-disagreement\nauthoritative: http://[::1",
            "reason: source-disagreement\n%s\ndrop: {a: b}" % auth,
            "reason: source-disagreement\n%s\ndrop: [1, 2]" % auth,
            "reason: source-disagreement\n%s\ndrop: [[https://example.org/y]]" % auth,
            "reason: source-disagreement\n%s\ndrop: [null]" % auth,
            "reason: source-disagreement\n%s\ndrop:" % auth,
            "reason: source-disagreement\n%s\ndrop: null" % auth,
            "reason: source-disagreement\n%s\ndrop: ~" % auth,
            "reason: source-disagreement\n%s\ndrop: ''" % auth,
            "reason: source-disagreement\n%s\ndrops: [https://example.org/y]" % auth,
            "reason: source-disagreement\n%s\nnote: see thread" % auth,
        ]
        for body in bodies:
            with self.subTest(body):
                self.assertIsNone(cwo.parse_ruling(head % body))

    def test_ruling_explicit_empty_drop_is_accepted(self):
        body = ("<!-- ocp-discover-ruling:v1 -->\n```yaml\nreason: source-disagreement\n"
                "authoritative: https://example.org/x\ndrop: []\n```\n")
        self.assertEqual(cwo.parse_ruling(body)["drop"], [])

    def test_ruling_that_drops_its_authoritative_source_is_null(self):
        head = "<!-- ocp-discover-ruling:v1 -->\n```yaml\nreason: source-disagreement\n%s\n```\n"
        for body in ["authoritative: https://example.org/x\ndrop: [https://example.org/x]",
                     "authoritative: https://example.org/x\ndrop: ['  https://example.org/x ']"]:
            with self.subTest(body):
                self.assertIsNone(cwo.parse_ruling(head % body))

    def test_ruling_urls_are_trimmed_and_drop_deduplicated(self):
        body = ("<!-- ocp-discover-ruling:v1 -->\n```yaml\nreason: source-disagreement\n"
                "authoritative: '  https://example.org/x  '\n"
                "drop: [https://example.org/y, ' https://example.org/y']\n```\n")
        self.assertEqual(cwo.parse_ruling(body),
                         {"authoritative": "https://example.org/x",
                          "drop": ["https://example.org/y"]})

    def test_parse_ruling_direct(self):
        self.assertIsNone(cwo.parse_ruling(""))
        self.assertIsNone(cwo.parse_ruling(None))
        self.assertEqual(cwo.parse_ruling(self.RULING)["drop"], ["https://example.com/other-list"])


    def test_cli_malformed_github_json_is_read_error(self):
        cases = [
            ["not json", "[]", ""],                       # issue body
            ['{"number": 77}', "{oops", ""],               # field values
            ['{"number": 77}', "[]", '{"body": "ok"}\n{broken'],  # one paginated comment
            ['[]', "[]", ""],                               # issue is not an object
            ['{"number": 77}', "{}", ""],                   # field values not an array
            ['{"number": 77}', "[]", "[1, 2]"],             # comment is not an object
        ]
        for issue, fields, comments in cases:
            outs = iter([issue, fields, comments])
            with unittest.mock.patch.object(cwo, "_gh_json", side_effect=lambda args: next(outs)), \
                    redirect_stdout(io.StringIO()), unittest.mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(cwo.main(["77"]), cwo.EXIT_USAGE, (issue, fields, comments))

if __name__ == "__main__":
    unittest.main()
