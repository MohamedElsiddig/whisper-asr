"""DR-1 independent QA (qa-engineer, 30 Oct): the owner's "no TTS download unless asked" rule on the worker's
lifecycle paths the builder's NoAutoDownloadTest does not reach — idle unload, eviction for a transcription or the
text model, a child that fails to start (and the retries after it), the weights removed after a load, and a
truncated (corrupt) install. Each must answer model_missing / a child error and never start `TTS_DOWNLOAD`."""
import os
import shutil
import time
import unittest
from unittest.mock import patch

import server
import ttsmodels
from test_tts_routes import TtsRouteTestBase
from ttsfixtures import install

TTS_ID = ttsmodels.DEFAULT_ID


class NoDownloadLifecycleTest(TtsRouteTestBase):
    def setUp(self):
        super().setUp()
        self.starts = []
        real = self.tts_download.start

        def watch(model_id):
            self.starts.append(model_id)
            return real(model_id)
        p = patch.object(self.tts_download, "start", watch)
        p.start()
        self.addCleanup(p.stop)

    def assert_no_download(self):
        self.assertEqual(self.starts, [])
        self.assertEqual(self.tts_download.snapshot()["status"], "idle")

    def speak_status(self, voice="female", lang="en"):
        status, payload, _ = self.speak(self.body(voice=voice, lang=lang))
        return status, payload

    def test_idle_unload_then_weights_gone_answers_missing(self):
        install()
        self.assertEqual(self.speak_status()[0], 200)
        self.assertIsNotNone(self.tts.loaded_model())
        with self.tts._meta:
            self.tts._used = time.monotonic() - 3600                  # idle well past 30 min (MI: monotonic)
        self.assertTrue(self.tts.maybe_idle_unload())
        self.assertIsNone(self.tts.loaded_model())
        self.assertEqual(self.speak_status("male", "en")[0], 200)       # reloads from disk, no fetch
        self.tts.unload("qa")
        shutil.rmtree(ttsmodels.folder(TTS_ID))                          # the weights went
        for voice, lang in (("female", "en"), ("male", "ar")):
            status, payload = self.speak_status(voice, lang)
            self.assertEqual((status, payload["error"]), (409, "model_missing"))
        status, payload = self.unpack(server.tts_load({}))
        self.assertEqual((status, payload["error"]), (404, "model_missing"))
        self.assertFalse(server.tts_models()["models"][0]["installed"])
        self.assert_no_download()

    def test_evictions_never_fetch(self):
        install()
        self.assertEqual(self.speak_status()[0], 200)
        self.assertTrue(server._evict_idle_tts_for_transcription())
        self.assertEqual(self.speak_status("female", "ar")[0], 200)
        self.assertTrue(server._evict_idle_tts_for_text())
        self.assertFalse(server._evict_idle_tts_for_text())              # nothing left to evict
        self.assert_no_download()

    def test_a_child_that_fails_to_start_is_retried_without_fetching(self):
        install()
        with patch.dict(os.environ, {"FAKE_LLAMA_MODE": "exit_on_start"}):
            for _ in range(3):
                status, _payload = self.speak_status()
                self.assertGreaterEqual(status, 500)
        self.assert_no_download()
        self.tts.unload("qa")                                            # the owner's reset clears the failure
        self.assertEqual(self.speak_status()[0], 200)
        self.assert_no_download()

    def test_a_truncated_install_is_missing_not_refetched(self):
        install()
        name, size, _sha = ttsmodels.get(TTS_ID).files[0]
        os.truncate(ttsmodels.folder(TTS_ID) / name, size - 1)
        self.assertFalse(ttsmodels.installed(TTS_ID))
        status, payload = self.speak_status()
        self.assertEqual((status, payload["error"]), (409, "model_missing"))
        self.assertFalse(server.health()["tts"]["installed"])
        self.assert_no_download()

    def test_unknown_language_or_voice_is_refused_before_any_load(self):
        install()
        for voice, lang in (("female", "fr"), ("en_female", "en"), ("robot", "ar")):
            status, _payload = self.speak_status(voice, lang)
            self.assertEqual(status, 422, (voice, lang))
        self.assertIsNone(self.tts.loaded_model())
        self.assert_no_download()


if __name__ == "__main__":
    unittest.main()
