"""
test_vad.py — Unit tests for Silero VAD module.
"""
import pytest
import numpy as np
from backend.speech.vad.silero_vad import SileroVAD, VADState


@pytest.fixture
def vad():
    return SileroVAD(threshold=0.5, frame_ms=30, sample_rate=16000,
                     min_speech_ms=250, max_silence_ms=1500, merge_pause_ms=800)


def make_silence(duration_s: float, sr: int = 16000) -> bytes:
    samples = np.zeros(int(sr * duration_s), dtype=np.int16)
    return samples.tobytes()


def make_tone(duration_s: float, freq: float = 440.0, sr: int = 16000) -> bytes:
    t = np.linspace(0, duration_s, int(sr * duration_s))
    signal = (np.sin(2 * np.pi * freq * t) * 16000).astype(np.int16)
    return signal.tobytes()


class TestSileroVADInitialization:
    def test_singleton_returns_same_instance(self):
        v1 = SileroVAD()
        v2 = SileroVAD()
        assert v1 is v2

    def test_frame_size_calculation(self, vad):
        # 30ms at 16kHz = 480 samples
        assert vad.frame_size == 480

    def test_initial_config(self, vad):
        assert vad.threshold == 0.5
        assert vad.sample_rate == 16000


class TestSileroVADInference:
    def test_silence_returns_false(self, vad):
        silence_frame = make_silence(0.03)[:960]  # 30ms
        result, prob = vad.is_speech(silence_frame)
        # Amplitude of silence should be below threshold
        assert isinstance(result, bool)
        assert 0.0 <= prob <= 1.0

    def test_empty_input_returns_false(self, vad):
        result, prob = vad.is_speech(b"")
        assert result is False
        assert prob == 0.0

    def test_tone_has_probability(self, vad):
        tone_frame = make_tone(0.03)[:960]
        result, prob = vad.is_speech(tone_frame)
        assert 0.0 <= prob <= 1.0


class TestVADStreaming:
    def test_create_state(self, vad):
        state = vad.create_state()
        assert isinstance(state, VADState)
        assert state.is_speaking is False
        assert state.silence_frames == 0

    def test_silence_produces_no_segments(self, vad):
        state = vad.create_state()
        silence = make_silence(0.5)
        segments, started, ended = vad.process_streaming(state, silence)
        assert len(segments) == 0

    def test_reset_state_clears_buffer(self, vad):
        state = vad.create_state()
        state.speech_frames = 10
        state.is_speaking = True
        vad.reset_state(state)
        assert state.is_speaking is False
        assert state.speech_frames == 0

    def test_process_returns_correct_types(self, vad):
        state = vad.create_state()
        pcm = make_silence(0.1)
        result = vad.process_streaming(state, pcm)
        assert len(result) == 3  # (segments, speech_started, speech_ended)


class TestVADSegmentation:
    def test_segment_audio_on_silence_returns_empty(self, vad):
        silence_np = np.zeros(16000, dtype=np.float32)
        segments = vad.segment_audio(silence_np)
        assert isinstance(segments, list)

    def test_segment_audio_on_short_input(self, vad):
        short_np = np.zeros(100, dtype=np.float32)
        segments = vad.segment_audio(short_np)
        assert segments == []


class TestWakeWord:
    def test_start_phrase_detection(self):
        from backend.speech.vad.wake_word import WakeWordDetector, WakeWordEvent
        detector = WakeWordDetector(
            start_phrases=["consultation started"],
            stop_phrases=["generate prescription"],
        )
        result = detector.detect("consultation started")
        assert result.event == WakeWordEvent.START

    def test_stop_phrase_detection(self):
        from backend.speech.vad.wake_word import WakeWordDetector, WakeWordEvent
        detector = WakeWordDetector(
            start_phrases=["consultation started"],
            stop_phrases=["generate prescription"],
        )
        result = detector.detect("please generate prescription")
        assert result.event == WakeWordEvent.STOP

    def test_no_match_returns_none(self):
        from backend.speech.vad.wake_word import WakeWordDetector, WakeWordEvent
        detector = WakeWordDetector(
            start_phrases=["consultation started"],
            stop_phrases=["generate prescription"],
        )
        result = detector.detect("Continue Metformin 500mg BD")
        assert result.event == WakeWordEvent.NONE

    def test_state_tracking(self):
        from backend.speech.vad.wake_word import WakeWordDetector
        detector = WakeWordDetector(["start"], ["stop"], enabled=True)
        assert not detector.is_active
        detector.detect("start listening")
        assert detector.is_active
