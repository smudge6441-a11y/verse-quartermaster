"""Features made for one particular setup, off and out of sight unless you ask for them: lights on SignalRGB
devices and VIRPIL sticks, VoiceAttack callouts, and a Stream Deck key that has VoiceAttack's HCS voice pack
set the course of a cargo run. They're untested on anyone else's hardware.

An empty file called "extras" in ~/.config/sc-planner turns them on, from the next start of the app."""
import os


def on():
    return os.path.exists(os.path.expanduser("~/.config/sc-planner/extras"))
