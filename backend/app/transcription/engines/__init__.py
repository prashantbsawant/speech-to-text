from ...config import Settings
from .base import EngineError, Mode, TranscriptionEngine

__all__ = ["EngineError", "Mode", "TranscriptionEngine", "create_engine"]


def create_engine(settings: Settings) -> TranscriptionEngine:
    if settings.stt_engine == "transformers":
        from .transformers_engine import TransformersEngine

        return TransformersEngine(settings)
    if settings.stt_engine == "openai_compatible":
        from .openai_compatible import OpenAICompatibleEngine

        return OpenAICompatibleEngine(settings)
    if settings.stt_engine == "fake":
        if settings.app_env != "test":
            raise RuntimeError("STT_ENGINE=fake is only allowed when APP_ENV=test.")
        from .fake import FakeEngine

        return FakeEngine()
    raise RuntimeError(f"Unknown STT_ENGINE '{settings.stt_engine}'.")
