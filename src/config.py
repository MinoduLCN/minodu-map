"""Device configuration shared by the firmware and the emulator."""

NUM_BUTTONS = 4
NUM_STRIP = 16
NUM_PIXELS = NUM_BUTTONS + NUM_STRIP  # 20
STRIP_START = NUM_BUTTONS

NUM_ENCODERS = 2

BRIGHTNESS = 0.3

MODE_COLORS = {
    "agri_fr": (40, 80, 255),
    "agri_kab": (0, 220, 220),
    "forum": (255, 140, 0),
    "weather": (0, 220, 80),
}

BUTTON_MODES = ["agri_fr", "agri_kab", "forum", "weather"]

# Main loop period. The Pi HAL polls buttons and I2C encoders once per tick.
TICK_S = 0.01

# ---- Raspberry Pi hardware (see hardware/tests/keys_strip_encoder_sound.py) --

# BCM GPIO numbers of the NeoKey switches, in the same order as the key pixels.
BUTTON_GPIOS = [26, 5, 6, 13]
DEBOUNCE_S = 0.03

# Stemma QT rotary encoders (seesaw). Index 0 = left, 1 = right.
ENCODER_I2C_ADDRS = [0x36, 0x37]
ENCODER_SWITCH_PIN = 24  # seesaw pin for the push switch (same on each board)
# seesaw I2C reads sometimes return a corrupted 32-bit value; any single-tick
# delta larger than this is treated as a glitch and discarded.
ENCODER_MAX_SANE_DELTA = 100

# ALSA device of the ReSpeaker 2-Mic HAT.
AUDIO_DEVICE = "plughw:1,0"

# ---- Minodu LCN API ---------------------------------------------------------

API_BASE_URL = "http://minodupi.local/api"
API_TIMEOUT_S = 10.0
TTS_TIMEOUT_S = 60.0  # synthesis of a long forum post can take a while
FORUM_PAGE_LIMIT = 50
