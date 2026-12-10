"""A model server that does not answer is left alone for a while, by every process, and then tried again.

Before this, every CLI call paid its own failed connection (about three seconds with Ollama stopped), and a
long-lived MCP server that failed once never asked again.
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from memdex import embed
from memdex.store import Store


class Reply:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


class EmbedPauseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"MEMDEX_EMBED": "ollama:bge-m3"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MEMDEX_EMBED_RETRY", None)
        os.environ.pop("MEMDEX_OLLAMA_URL", None)
        saved = (embed.state_dir, embed._disabled_after_error, embed._retry_at)
        self.addCleanup(lambda: [setattr(embed, k, v) for k, v in
                                 zip(("state_dir", "_disabled_after_error", "_retry_at"), saved)])
        embed.state_dir, embed._disabled_after_error, embed._retry_at = self.tmp, False, 0.0
        self.marker = os.path.join(self.tmp, "embed-unreachable")

    def new_process(self):
        """What another memdex process on the same database starts with."""
        embed._disabled_after_error, embed._retry_at = False, 0.0

    def down(self):
        return mock.patch.object(embed.urllib.request, "urlopen", side_effect=OSError("refused"))

    def up(self):
        body = b'{"embeddings": [[1.0, 0.0]]}'
        return mock.patch.object(embed.urllib.request, "urlopen", return_value=Reply(body))

    def test_one_failure_spares_this_process_and_the_next(self):
        with self.down() as urlopen:
            self.assertIsNone(embed.embed("hello"))
            self.assertIsNone(embed.embed("again"))
            self.assertFalse(embed.warm())
            self.new_process()
            self.assertIsNone(embed.embed("from another process"))
            self.assertIsNone(embed.model_name())
            self.assertEqual(urlopen.call_count, 1)  # every later call returned without touching the network
        self.assertTrue(os.path.exists(self.marker))
        self.assertGreater(embed.unreachable_for(), 290)

    def test_the_server_is_asked_again_after_the_pause_and_a_good_answer_clears_it(self):
        with self.down():
            self.assertIsNone(embed.embed("hello"))
        old = time.time() - embed.RETRY_SECONDS - 5
        os.utime(self.marker, (old, old))
        self.new_process()
        self.assertEqual(embed.unreachable_for(), 0)
        with self.up() as urlopen:
            self.assertIsNotNone(embed.embed("hello"))
            self.assertEqual(urlopen.call_count, 1)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(embed.model_name(), "bge-m3")

    def test_a_long_lived_process_recovers_too(self):
        with self.down():
            self.assertIsNone(embed.embed("hello"))
        embed._retry_at = time.time() - 1                      # its own pause ran out
        old = time.time() - embed.RETRY_SECONDS - 5
        os.utime(self.marker, (old, old))
        with self.up():
            self.assertIsNotNone(embed.embed("hello"))

    def test_no_answer_from_the_warm_check_pauses_but_a_missing_model_does_not(self):
        with self.up() as urlopen:
            urlopen.return_value = Reply(b'{"models": [{"name": "other:latest"}]}')
            self.assertFalse(embed.warm())
        self.assertEqual(embed.unreachable_for(), 0)
        with self.down():
            self.assertFalse(embed.warm())
        self.assertGreater(embed.unreachable_for(), 0)

    def test_another_model_or_address_is_not_held_back_by_the_marker(self):
        with self.down():
            self.assertIsNone(embed.embed("hello"))
        self.new_process()
        with mock.patch.dict(os.environ, {"MEMDEX_EMBED": "ollama:nomic-embed-text"}):
            self.assertEqual(embed.unreachable_for(), 0)
        self.new_process()
        with mock.patch.dict(os.environ, {"MEMDEX_OLLAMA_URL": "http://127.0.0.1:9999"}):
            self.assertEqual(embed.unreachable_for(), 0)

    def test_retry_zero_asks_every_time_and_doctor_can_always_see_the_configuration(self):
        with self.down():
            self.assertIsNone(embed.embed("hello"))
        self.assertIsNone(embed.config())
        self.assertEqual(embed.config(live=True), ("ollama", "bge-m3"))
        with mock.patch.dict(os.environ, {"MEMDEX_EMBED_RETRY": "0"}):
            self.new_process()
            self.assertEqual(embed.unreachable_for(), 0)
            with self.down() as urlopen:
                embed.embed("a")
                embed.embed("b")
                self.assertEqual(urlopen.call_count, 2)

    def test_the_marker_lives_beside_the_database(self):
        home = os.path.join(self.tmp, "elsewhere")
        store = Store(os.path.join(home, "memdex.db"))
        self.addCleanup(store.close)
        self.assertEqual(os.path.normcase(embed.state_dir), os.path.normcase(os.path.abspath(home)))
        with self.down():
            self.assertIsNone(embed.embed("hello"))
        self.assertTrue(os.path.exists(os.path.join(home, "embed-unreachable")))
        self.assertFalse(os.path.exists(self.marker))


if __name__ == "__main__":
    unittest.main()
