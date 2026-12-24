"""What the cube is doing now, as its parts tell each other. The mic's thread and the event loop share it."""


class CubeState:
    def __init__(self):
        self.listening = False
        self.speaking = False
        self.muted = False
        self.computer_playing = False   # one of the owner's computers is playing sound
        self.voice_muted = False        # muted by voice: the brain ignores everything but "unmute"
        self.linked = False              # connected and introduced: the brain knows which cube this is
        self.ear_on = False              # the mic is going to the brain while it talks, with no wake word
        self.always = False              # the brain listens all the time through this cube: the ear stays on while quiet
