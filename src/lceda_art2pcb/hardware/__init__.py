"""Real functional PCB hardware add-on generators (13.56MHz NFC antenna, keepouts, pads)."""

from .nfc_antenna import NfcAntennaDesign, NfcAntennaSpec, generate_nfc_antenna_design

__all__ = [
    "NfcAntennaDesign",
    "NfcAntennaSpec",
    "generate_nfc_antenna_design",
]
