from ..config import env
from .base import ImageProvider, ProviderError, VisionProvider


def get_vision() -> VisionProvider:
    name = env("VISION_PROVIDER", "mock").lower()
    if name == "mock":
        from .mock import MockVision
        return MockVision()
    if name == "ollama":
        from .ollama import OllamaVision
        return OllamaVision(env("OLLAMA_BASE_URL", "http://localhost:11434"), env("OLLAMA_MODEL", "qwen2.5vl:3b"))
    if name == "gemini":
        from .gemini import GeminiVision
        return GeminiVision(env("GEMINI_API_KEY"), env("GEMINI_VISION_MODEL", "gemini-3.8-flash"))
    raise ProviderError(f"Unknown VISION_PROVIDER '{name}' (use mock, ollama or gemini).")


def get_image() -> ImageProvider:
    name = env("IMAGE_PROVIDER", "mock").lower()
    if name == "mock":
        from .mock import MockImage
        return MockImage()
    if name == "gemini":
        from .gemini import GeminiImage
        return GeminiImage(env("GEMINI_API_KEY"), env("GEMINI_IMAGE_MODEL", "gemini-nano-banana-2.1"))
    if name == "comfyui":
        from .comfyui import ComfyUIImage
        return ComfyUIImage(env("COMFYUI_URL", "http://127.0.0.1:8188"), env("COMFYUI_WORKFLOW", "comfyui_workflow.json"))
    raise ProviderError(f"Unknown IMAGE_PROVIDER '{name}' (use mock, comfyui or gemini; Ollama can't make images).")
