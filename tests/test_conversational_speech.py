"""Synthetic speech contracts. No OS audio or microphone calls."""
import unittest
from unittest.mock import Mock, patch

from assistant import delivery, local_voice, speech_text


class DeliveryTests(unittest.TestCase):
    def test_protected(self):
        for message in (
            "Confirm transfer of $1,002.30 to Sohail at 12:00?",
            "Do not run clean_up.py. Never enter 0149.",
            "ERROR: CPU usage is 87%. Exit code -4.",
            "I am glad the API did not return 404.",
            "You must keep 1.50 GB free.",
            "Deleted 0 files. 2 failed.", "I can't approve that.",
            "Saved report_v2.py at 09:00.", "Are you sure? Yes or no.",
        ):
            with self.subTest(message=message):
                self.assertEqual(speech_text.spoken(message), message)
                self.assertEqual(delivery.profile(message), "serious")

    def test_spoken_only(self):
        self.assertEqual(speech_text.spoken("I am glad you asked, Sohail."),
                         "I'm glad you asked, Sohail.")
        self.assertEqual(speech_text.spoken("Here is how the CPU uses 1.25GB in 1ms."),
                         "Here's how the C P U uses 1.25 gigabytes in 1 millisecond.")
        self.assertEqual(speech_text.spoken("Sohail uses C++ and foo_bar.py."),
                         "Sohail uses C++ and foo_bar.py.")
        self.assertEqual(speech_text.spoken("I am Gladys."), "I am Gladys.")
        self.assertEqual(speech_text.spoken("At 12:00:45, $1.50."), "At 12:00:45, 1.50 dollars.")
        self.assertEqual(speech_text.spoken("Wait... what happened?"), "Wait... what happened?")

    def test_all_profiles(self):
        examples = ("Hey Sohail!", "Oh, really?", "Another feature?", "Nice one!",
                    "Hmm...", "For example,", "It's okay.", "Warning!", "Yep, on it.", "API")
        self.assertEqual([delivery.profile(x) for x in examples], list(delivery.PROFILES))
        for settings in delivery.PROFILES.values():
            self.assertTrue(.9 <= settings.rate <= 1.1)

    def test_context(self):
        text = "Dr. Lee measured 3.14 volts. " * 12
        parts = list(speech_text.chunks(text))
        self.assertEqual(" ".join(parts), text.strip())
        self.assertTrue(all(p.endswith("volts.") for p in parts))
        self.assertEqual(len(list(speech_text.chunks(text[:175]))), 1)
        self.assertEqual(speech_text.spoken("Confirm " + "file " * 100 + "or cancel?"),
                         "Please read the full message on screen.")

    def test_interpolation(self):
        import numpy as np
        model = Mock()
        model.get_voice_style.side_effect = lambda v: np.arange(3, dtype=np.float32)[:, None, None] + (
            np.ones((3, 1, 256), np.float32) * local_voice.STOCK.index(v))
        for name, weights in local_voice.BLENDS.items():
            self.assertEqual(sum(weights), 100)
            style = local_voice.style(model, name)
            self.assertEqual(style.shape, (3, 1, 256))
            self.assertEqual(style.dtype, np.float32)
            np.testing.assert_allclose(style[:, 0, 0], np.arange(3) + np.average(range(4), weights=weights))
        model.get_voice_style.side_effect = [np.zeros((3, 1, 256)), np.zeros((2, 1, 256))]
        with self.assertRaises(ValueError):
            local_voice.style(model, "alina_a")

    def test_adaptive_and_baseline(self):
        import numpy as np
        model = Mock()
        model.create.return_value = (np.array([-.5, 1.2]), 24000)
        output = Mock()
        with patch.dict("os.environ", ALINA_VOICE_PACK="fake"), patch.dict("sys.modules", soundfile=output), \
                patch.object(local_voice, "load", return_value=model):
            local_voice.synthesize("It's okay.", "fake", "af_heart")
            self.assertEqual(model.create.call_args.kwargs["speed"], 1)
            local_voice.synthesize("It's okay.", "fake", "af_heart", adaptive=True)
            self.assertLess(model.create.call_args.kwargs["speed"], 1)
            self.assertEqual(output.write.call_args.args[2], 24000)
            self.assertLessEqual(abs(output.write.call_args.args[1]).max(), .971)
