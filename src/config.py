"""Device configuration shared by the firmware and the emulator."""

NUM_BUTTONS = 4
NUM_STRIP = 16
NUM_PIXELS = NUM_BUTTONS + NUM_STRIP  # 20
STRIP_START = NUM_BUTTONS

NUM_ENCODERS = 2

BRIGHTNESS = 0.3

MODE_COLORS = {
    "agri_fr": (40, 80, 255),
    "agri_kb": (0, 220, 220),
    "forum": (255, 140, 0),
    "weather": (0, 220, 80),
}

# Encoder roles.
ENC_SCROLL = 0  # left: scroll items / restart playback
ENC_VOLUME = 1  # right: volume / pause

VOLUME_DEFAULT = 50  # 0..100
VOLUME_STEP = 5  # per encoder detent
VOLUME_OVERLAY_S = 3.0  # how long the strip shows the volume after a change
AUTOPLAY_DELAY_S = 0.75  # left knob must rest this long before the item is requested
SCROLL_LOCK_S = 1.0  # left knob is ignored for up to this long while a request is in flight
STALL_S = 0.25  # a main-loop pass slower than this drops the scroll clicks counted meanwhile
SIMULATED_PLAY_S = 5.0  # stand-in playback length until real audio exists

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
# Mixer used for volume (amixer -c <card> sset <control>). The card is addressed
# by name because ALSA card numbers can change between boots.
AUDIO_MIXER_CARD = "seeed2micvoicec"
AUDIO_MIXER_CONTROL = "Playback"
# How far the player writes ahead of the speaker; bounds pause latency.
AUDIO_LEAD_S = 0.2

# ---- Minodu LCN API ---------------------------------------------------------

API_BASE_URL = "http://minodupi.local/api"
API_TIMEOUT_S = 10.0
TTS_TIMEOUT_S = 60.0  # synthesis of a long forum post can take a while
FORUM_PAGE_LIMIT = 50

# --api fake: offline sample data with generated tones
FAKE_API_DELAY_S = 0.5  # per call, so the loading animation is visible
FAKE_AUDIO_S = 6.0  # length of each generated tone
