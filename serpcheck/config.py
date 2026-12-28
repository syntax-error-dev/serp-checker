from dataclasses import dataclass
from pathlib import Path

DEMO = Path(__file__).parent / "demo"


@dataclass(frozen=True)
class Settings:
    top: int = 10
    pages: int = 2
    timeout: int = 45
    retries: int = 2
    concurrency: int = 1
    delay: int = 5
    headed: bool = False
