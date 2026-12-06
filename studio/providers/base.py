"""What the rest of the app may call. A provider is swapped by name in .env, nothing else changes."""
from abc import ABC, abstractmethod


class ProviderError(RuntimeError):
    pass


class VisionProvider(ABC):
    @abstractmethod
    def complete(self, system: str, user: str, images: list[bytes] | None = None) -> str:
        """Text answer from a prompt plus optional photos."""


class ImageProvider(ABC):
    @abstractmethod
    def generate(self, prompt: str, references: list[bytes]) -> bytes:
        """One image (PNG/JPEG bytes). references[0] is the product photo."""
