"""Tesseract configuration, language registry, and executable discovery."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

# Extensible language registry (English initially; Hindi 'hin' / 'eng+hin' ready to enable)
SUPPORTED_LANGUAGES: Dict[str, str] = {
    "eng": "English",
}

FUTURE_LANGUAGES: Dict[str, str] = {
    "hin": "Hindi",
    "eng+hin": "English + Hindi",
}

def resolve_tesseract_executable(explicit_cmd: Optional[str] = None) -> Optional[str]:
    """
    Locate the Tesseract executable without exposing paths in public responses.
    Checks explicit argument, PATH first, and TESSERACT_CMD environment variable.
    """
    candidates = []
    if explicit_cmd:
        candidates.append(explicit_cmd)

    which_cmd = shutil.which("tesseract")
    if which_cmd:
        candidates.append(which_cmd)

    env_cmd = os.environ.get("TESSERACT_CMD")
    if env_cmd:
        candidates.append(env_cmd)

    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


@dataclass(frozen=True)
class TesseractConfig:
    language: str = "eng"
    psm: int = 11
    oem: int = 3

    def validate(self) -> None:
        if self.language not in SUPPORTED_LANGUAGES:
            supported = ", ".join(sorted(SUPPORTED_LANGUAGES.keys()))
            raise ValueError(f"Unsupported OCR language '{self.language}'. Supported: {supported}.")
        if not isinstance(self.psm, int) or self.psm < 0 or self.psm > 13:
            raise ValueError("Page segmentation mode (psm) must be an integer between 0 and 13.")
        if not isinstance(self.oem, int) or self.oem < 0 or self.oem > 3:
            raise ValueError("OCR Engine mode (oem) must be an integer between 0 and 3.")

    def to_cli_config(self) -> str:
        self.validate()
        return f"--oem {self.oem} --psm {self.psm}"
