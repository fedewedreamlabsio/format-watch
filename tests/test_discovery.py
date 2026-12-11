import json
import tempfile
import unittest
from pathlib import Path

from format_watch.annotate import evidence_lines, validated_beats
from format_watch.config import DAY
from format_watch.discovery import merge_library, patterns
from format_watch.library import QUERIES, SORTS, refresh, search_posts, write_json
from format_watch.monid import MonidError

NOW = 1_796_900_000


class Vector:
    def __init__(self, value):
        self.value = value

    def __matmul__(self, other):
        return 1.0 if self.value == other.value else 0.0


class Models:
    def embed(self, phrases):
        return {phrase: Vector(phrase) for phrase in phrases}

    def describe_sequence(self, examples):
        return [action for action, _ in examples[0]]

    def supports_sequence(self, beats, pair):
        return beats == [action for action, _ in pair]


def post(video_id, creator, actions=("draw a diagram", "explain the connection"), stamp=NOW):
    return {
        "id": str(video_id),
        "creator": creator,
        "url": f"https://www.tiktok.com/@{creator}/video/{video_id}",
        "posted_at": stamp,
        "evidence": "Caption",
        "beats": [(action, f"{creator}'s source for {action}") for action in actions],
    }


class DiscoveryTests(unittest.TestCase):
    def test_short_source_clauses_are_preserved(self):
        self.assertEqual(evidence_lines("Launch Sunday. Check profile."), ["Launch Sunday.", "Check profile."])

    def test_orders_beats_and_uses_actual_source_lines(self):
        data = {"beats": [
            {"line": 2, "action": "Draw a diagram"},
            {"line": 1, "action": "Show a tool"},
            {"line": 3, "action": "Explain the connection"},
            {"line": 4, "action": "Invent an event"},
        ]}
        lines = ["A tool.", "I drew a picture.", "Here is how the pieces connect."]
        self.assertEqual(validated_beats(data, lines), [
            ("draw a diagram", lines[1]), ("explain the connection", lines[2]),
        ])

    def test_open_patterns_require_three_creators_and_correct_order(self):
        examples = [
            post(10123456, "ada"),
            post(10123457, "ada"),
            post(10123458, "bea"),
            post(10123459, "cal", ("explain the connection", "draw a diagram")),
        ]
        self.assertEqual(patterns(examples, Models()), [])
        examples.append(post(10123460, "dan"))
        found = patterns(examples, Models())
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0]["clips"]), 3)
        self.assertEqual(found[0]["beats"], ["draw a diagram", "explain the connection"])
        self.assertTrue(all(clip["quotes"] for clip in found[0]["clips"]))

    def test_archive_merges_new_creators_and_deduplicates_old_clips(self):
        round_a = [post(10123456, "ada"), post(10123457, "bea"), post(10123458, "cal")]
        round_b = [*round_a[1:], post(10123459, "dan", stamp=NOW + 9 * DAY)]
        initial = {"formats": patterns(round_a, Models())}
        result = merge_library(initial, patterns(round_b, Models()), Models(), NOW + 9 * DAY)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["creators"], 4)
        self.assertEqual(result[0]["clipCount"], 4)
        self.assertEqual(result[0]["recentCreators"], 1)

    def test_reposted_caption_does_not_create_a_third_creator(self):
        first = post(10123456, "ada")
        copied = post(10123457, "bea")
        third = post(10123458, "cal")
        first["caption"] = "I drew a diagram this morning to show how all the different parts connect together."
        copied["caption"] = "I drew a diagram this morning to show how all the different parts connect together! #tiktok"
        third["caption"] = "I like drawing structures at night to make my project easier for new people to follow."
        self.assertEqual(patterns([first, copied, third], Models()), [])

    def test_search_deduplicates_and_filters_to_rolling_week(self):
        class Client:
            def __init__(self):
                self.calls = []

            def search(self, query, sort):
                self.calls.append((query, sort))
                return [
                    {"id": "10123456", "author": {"handle": "ada"}, "postedAt": NOW - DAY},
                    {"id": "10123457", "author": {"handle": "bea"}, "postedAt": NOW - 8 * DAY},
                    {"id": "10123458", "author": {"handle": "cal"}, "postedAt": NOW + 1},
                ]

        client = Client()
        collected, keywords, searches = search_posts(client, NOW)
        self.assertEqual(len(collected), 1)
        self.assertEqual(set(client.calls), {(query, sort) for query in QUERIES for sort in SORTS})
        self.assertEqual((keywords, searches), (12, 36))
        self.assertEqual(collected[0]["queries"], set(QUERIES))

    def test_failed_search_never_replaces_public_library(self):
        class LimitedClient:
            def search(self, query, sort):
                raise MonidError(429)

        existing = {"formats": [{"title": "existing evidence"}]}
        with self.assertLogs("format_watch.library", level="WARNING"):
            self.assertIsNone(refresh(LimitedClient(), existing, Models(), NOW))
        self.assertEqual(existing["formats"][0]["title"], "existing evidence")

    def test_output_guard_leaves_existing_file_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "formats.json"
            write_json(path, {"formats": []})
            bad_value = "_".join(("monid", "live", "placeholder123456"))
            with self.assertRaises(ValueError):
                write_json(path, {"formats": [bad_value]})
            self.assertEqual(json.loads(path.read_text()), {"formats": []})


if __name__ == "__main__":
    unittest.main()
