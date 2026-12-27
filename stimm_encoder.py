"""Lädt das resemblyzer-Stimmmodell auch mit neuem PyTorch."""

from functools import partial
from unittest.mock import patch

import torch
from resemblyzer import VoiceEncoder


def lade_encoder(**kwargs) -> VoiceEncoder:
    """VoiceEncoder mit dem mitgelieferten Modell (pretrained.pt).
    Die Datei hat das alte Format von vor PyTorch 1.6, das torch.load nur noch mit weights_only=False liest.
    Das kann Code aus der Datei ausführen, daher nur hier und nur für die Datei aus dem resemblyzer-Paket."""
    with patch.object(torch, "load", partial(torch.load, weights_only=False)):
        return VoiceEncoder(device="cpu", **kwargs)
