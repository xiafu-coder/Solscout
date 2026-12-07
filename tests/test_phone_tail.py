"""Offline tests for the mobile (phone) tail on the Telegram delivery.

The brief is long (tables, YAML, grounding appendix); Telegram chunks it at
4000 chars and the last chunk a phone reader sees used to end mid-way
through the API call log. The phone tail closes the message series with the
final counts, the run reference and the disclaimer — and it must never be
split across two messages. No network, no API key.

Run: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import unittest
from unittest import mock

from solscout import telegram
from solscout.brief import phone_tail
from solscout.scout import RunResult

from test_checks import RULES


def make_result(watchlist=1, incomplete=2, dropped=3, run_id="run-42") -> RunResult:
    return RunResult(
        started_at="2026-12-07 03:00:00 UTC",
        finished_at="2026-12-07 03:00:10 UTC",
        rules=dict(RULES),
        screened=[None] * (watchlist + incomplete + dropped),
        watchlist=[None] * watchlist,
        incomplete=[None] * incomplete,
        dropped=[None] * dropped,
        api_calls=0,
        run_id=run_id,
    )


class PhoneTailTests(unittest.TestCase):
    def test_tail_carries_counts_run_and_disclaimer(self):
        tail = phone_tail(make_result())
        self.assertIn("watchlist 1", tail)
        self.assertIn("incomplete 2", tail)
        self.assertIn("dropped 3", tail)
        self.assertIn("run-42", tail)
        self.assertIn("Not financial advice", tail)
        self.assertIn("end of brief", tail)

    def test_tail_is_compact(self):
        """A phone footer longer than a screen defeats its purpose."""
        self.assertLess(len(phone_tail(make_result())), 500)

    def test_tail_survives_missing_run_id(self):
        tail = phone_tail(make_result(run_id=""))
        self.assertIn("03:00:10 UTC", tail)  # finished_at still present
        self.assertIn("watchlist 1", tail)


class SendBriefTailTests(unittest.TestCase):
    ENV = {"TG_BOT_TOKEN": "t", "TG_CHAT_ID": "c"}

    @staticmethod
    def _post_capture():
        posts = []

        def fake_post(url, json=None, timeout=None):
            posts.append(json["text"])
            return mock.Mock(**{"raise_for_status.return_value": None})

        return posts, fake_post

    def test_tail_glued_to_last_chunk(self):
        posts, fake_post = self._post_capture()
        tail = phone_tail(make_result())
        with mock.patch.dict("os.environ", self.ENV), \
             mock.patch.object(telegram.requests, "post", side_effect=fake_post):
            telegram.send_brief("x" * 4500, tail=tail)
        self.assertEqual(len(posts), 2)
        self.assertTrue(posts[-1].endswith(tail))
        self.assertTrue(posts[0].endswith("x"))  # body chunks untouched

    def test_tail_never_exceeds_telegram_limit(self):
        """Last chunk exactly full -> the tail goes out as its own final
        message, whole. It must never be split across two messages."""
        posts, fake_post = self._post_capture()
        tail = phone_tail(make_result())
        with mock.patch.dict("os.environ", self.ENV), \
             mock.patch.object(telegram.requests, "post", side_effect=fake_post):
            telegram.send_brief("y" * 4000, tail=tail)
        for msg in posts:
            self.assertLessEqual(len(msg), 4096)
        self.assertEqual(posts[-1], tail)

    def test_no_tail_behavior_unchanged(self):
        posts, fake_post = self._post_capture()
        with mock.patch.dict("os.environ", self.ENV), \
             mock.patch.object(telegram.requests, "post", side_effect=fake_post):
            telegram.send_brief("z" * 4500)
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0] + posts[1], "z" * 4500)

    def test_empty_body_tail_still_closes_the_series(self):
        posts, fake_post = self._post_capture()
        tail = phone_tail(make_result())
        with mock.patch.dict("os.environ", self.ENV), \
             mock.patch.object(telegram.requests, "post", side_effect=fake_post):
            telegram.send_brief("", tail=tail)
        self.assertEqual(posts, [tail])  # no leading blank line junk

    def test_not_configured_sends_nothing(self):
        posts, fake_post = self._post_capture()
        with mock.patch.dict("os.environ", {}, clear=True):
            telegram.send_brief("hello", tail="tail")
        self.assertEqual(posts, [])


if __name__ == "__main__":
    unittest.main()
