#!/usr/bin/env python3
"""
Cat Simulator - a singing, fish-eating terminal tamagotchi.
Created by Charley Roberts and martin3141.

Keep your cat fed, happy, rested and healthy. Stats drain in real time,
and a little while you're away too. Neglect it and it runs away!

Controls:
  f  feed fish (then pick 1-4)    s  sing a song
  p  pet                          y  play with yarn
  z  sleep / wake                 m  mute / unmute
  q  save and quit

Standard library only. Sound uses pw-play, paplay or aplay if one is installed.
"""
import curses
import json
import locale
import math
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import wave
from array import array
from collections import deque
from pathlib import Path

SAVE_PATH = Path(__file__).resolve().with_name("cat_save.json")
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "cat_simulator"
RATE = 22050
SYNTH_VERSION = 1
MIN_W, MIN_H = 80, 24

# --------------------------------------------------------------------------
# Content
# --------------------------------------------------------------------------

# name, art (swims left toward the cat), fullness, happiness, health
FISH = [
    ("Sardine", "<><", 15, 3, 0),
    ("Salmon", "<º)))><", 30, 6, 3),
    ("Tuna", "<°))))))><", 45, 10, 0),
    ("Golden Koi", "<*)))><~", 20, 25, 12),
]
GOLDEN_COOLDOWN = 300  # seconds

SONGS = [
    {
        "title": "Ode to Fish",
        "beat": 0.30,
        "lines": [
            ("Oh fishy, fishy, in the sea,", "C5:1 E5:1 G5:1 E5:1 G5:1 A5:1 G5:2"),
            ("won't you come and swim to me?", "F5:1 F5:1 E5:1 E5:1 D5:1 D5:1 C5:2"),
            ("Salmon, tuna, sardine too,", "G5:1 G5:1 A5:1 A5:1 G5:1 E5:1 C6:2"),
            ("meow meow, I'm thinking of you!", "C6:1 A5:1 G5:1 E5:1 D5:1 E5:1 C5:3"),
        ],
    },
    {
        "title": "Nap Time Blues",
        "beat": 0.36,
        "lines": [
            ("I slept all morning, slept all noon,", "C5:1 Eb5:1 C5:1 F5:1 C5:1 G5:2"),
            ("gonna sleep beneath the moon,", "Bb4:1 C5:1 Eb5:1 C5:1 Bb4:1 G4:2"),
            ("the sunbeam moved, so I moved too,", "F5:1 F5:1 Ab5:1 F5:1 Eb5:1 C5:2"),
            ("meeeow... the nap time blues.", "G5:2 F#5:1 F5:1 Eb5:1 C5:3"),
        ],
    },
    {
        "title": "Knock It Off the Table",
        "beat": 0.22,
        "lines": [
            ("There's a cup upon the table,", "E5:1 E5:1 E5:1 G5:1 C6:1 G5:1 E5:1 G5:2"),
            ("I will push it while I'm able,", "D5:1 D5:1 D5:1 F5:1 B5:1 G5:1 F5:1 D5:2"),
            ("splash and crash upon the floor,", "E5:1 G5:1 E5:1 G5:1 C6:1 B5:1 A5:1 G5:2"),
            ("MEOW! Now I'll push some more!", "C6:2 R:1 G5:1 A5:1 B5:1 C6:3"),
        ],
    },
    {
        "title": "Three A.M. Zoomies",
        "beat": 0.20,
        "lines": [
            ("Down the hallway, up the stairs,", "G5:1 A5:1 B5:1 G5:1 D6:1 B5:1 G5:2"),
            ("bouncing off of all the chairs,", "A5:1 B5:1 C6:1 A5:1 E6:1 C6:1 A5:2"),
            ("everybody's fast asleep,", "B5:1 C6:1 D6:1 B5:1 G5:1 A5:1 B5:2"),
            ("so I'll yowl and I won't keep!", "D6:1 C6:1 B5:1 A5:1 G5:1 F#5:1 G5:3"),
        ],
    },
]

IDLE_AWAKE = [
    "{n} stares intensely at absolutely nothing.",
    "{n} grooms a paw with great dedication.",
    "{n} knocks a pen off the desk. Oops.",
    "{n} chases their own tail. Almost got it!",
    "{n} sits in an empty box. Perfect fit.",
    "{n} does a big, long stretch.",
    "{n} gives you a slow blink. (That's cat for 'I love you'.)",
    "{n} hums a little tune under their breath.",
]
IDLE_HUNGRY = [
    "{n} stares at you, then at the fish bucket, then back at you.",
    "{n} meows pointedly at the fridge.",
    "{n} is sitting on your keyboard. Feed them, probably.",
]
IDLE_ASLEEP = [
    "{n} twitches their whiskers, dreaming about fish.",
    "{n} is snoring very softly.",
    "{n} rolls over and shows their belly. (It's a trap.)",
]
DEFAULT_NAMES = ["Whiskers", "Mittens", "Sardine", "Biscuit", "Pickles", "Noodle", "Mochi", "Pepper"]

# --------------------------------------------------------------------------
# Sound synthesis
# --------------------------------------------------------------------------

NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def parse_notes(text, beat):
    """'C5:1 Eb5:2 R:1' -> [(midi or None, seconds), ...]"""
    out = []
    for tok in text.split():
        name, beats = tok.split(":")
        secs = float(beats) * beat
        if name == "R":
            out.append((None, secs))
            continue
        pc = NOTE_PC[name[0]]
        rest = name[1:]
        if rest[0] == "#":
            pc += 1
            rest = rest[1:]
        elif rest[0] == "b":
            pc -= 1
            rest = rest[1:]
        out.append((12 * (int(rest) + 1) + pc, secs))
    return out


def song_notes(song):
    notes = []
    for _, mel in song["lines"]:
        notes += parse_notes(mel, song["beat"])
    return notes


def line_end_times(song, tempo):
    ends, t = [], 0.0
    for _, mel in song["lines"]:
        t += sum(d for _, d in parse_notes(mel, song["beat"])) * tempo
        ends.append(t)
    return ends


def synth_meow(notes, tempo=1.0, transpose=0):
    """Each note is a little 'mee-ow': pitch glides up then down while the
    tone opens (more harmonics) and closes again."""
    out = array("h")
    sin, cos, pi = math.sin, math.cos, math.pi
    phase = 0.0
    for midi, dur in notes:
        n = max(1, int(RATE * dur * tempo))
        if midi is None:
            out.extend([0] * n)
            continue
        f0 = 440.0 * 2 ** ((midi + transpose - 69) / 12)
        step = 2 * pi * f0 / RATE
        for i in range(n):
            p = i / n
            bend = 1 + 0.07 * sin(pi * p) - 0.05 * p * p
            vib = 1 + 0.012 * sin(34.5 * i / RATE) * p
            phase += step * bend * vib
            s1, c1 = sin(phase), cos(phase)
            s2 = 2 * s1 * c1
            c2 = c1 * c1 - s1 * s1
            s3 = s1 * (3 - 4 * s1 * s1)
            s4 = 2 * s2 * c2
            bright = sin(pi * min(1.0, p * 1.3))
            s = s1 + bright * (0.55 * s2 + 0.35 * s3 + 0.18 * s4)
            env = min(1.0, p * 12) * min(1.0, (1 - p) * 6)
            out.append(int(s * env * 6500))
    return out


def synth_noise(segments, alpha, seed=7):
    """segments: [(seconds, amplitude)], each with a decaying envelope;
    alpha: one-pole low-pass coefficient (small = darker)."""
    rnd = random.Random(seed)
    out = array("h")
    y = 0.0
    for dur, amp in segments:
        n = int(RATE * dur)
        for i in range(n):
            y += alpha * (rnd.uniform(-1, 1) - y)
            env = amp * (1 - i / n) ** 2
            out.append(int(max(-1.0, min(1.0, y * env * 2.5)) * 12000))
    return out


def synth_purr(dur=1.6):
    rnd = random.Random(3)
    out = array("h")
    y = 0.0
    for i in range(int(RATE * dur)):
        t = i / RATE
        y += 0.04 * (rnd.uniform(-1, 1) - y)
        am = 0.5 + 0.5 * math.sin(2 * math.pi * 26 * t)
        s = (y * 6 + 0.35 * math.sin(2 * math.pi * 130 * t)) * am
        env = min(1.0, t * 5) * min(1.0, (dur - t) * 5)
        out.append(int(max(-1.0, min(1.0, s * env)) * 11000))
    return out


def song_key(idx, sad):
    return f"song{idx}_{'sad' if sad else 'happy'}"


def song_params(sad):
    return (1.3, -5) if sad else (1.0, 0)  # tempo, transpose


SOUND_MAKERS = {
    "meow": lambda: synth_meow([(77, 0.6)]),
    "hungry": lambda: synth_meow([(79, 0.6), (None, 0.08), (76, 0.8)]),
    "yawn": lambda: synth_meow([(70, 1.1)]),
    "happy": lambda: synth_meow([(79, 0.18), (84, 0.35)]),
    "purr": synth_purr,
    "chomp": lambda: synth_noise([(0.08, 1), (0.1, 0), (0.08, 1), (0.1, 0), (0.08, 1)], 0.15),
    "hiss": lambda: synth_noise([(0.7, 1)], 0.85),
}
for _i, _song in enumerate(SONGS):
    for _sad in (False, True):
        _tempo, _tr = song_params(_sad)
        SOUND_MAKERS[song_key(_i, _sad)] = (
            lambda s=_song, te=_tempo, tr=_tr: synth_meow(song_notes(s), te, tr)
        )


def write_wav(path, samples):
    if sys.byteorder == "big":
        samples = array("h", samples)
        samples.byteswap()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())


class Sound:
    def __init__(self):
        self.player = next((p for p in ("pw-play", "paplay", "aplay") if shutil.which(p)), None)
        self.enabled = self.player is not None
        self.proc = None
        self.lock = threading.Lock()
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.player = None
            self.enabled = False
        if self.player:
            threading.Thread(target=self._warm_cache, daemon=True).start()

    def path(self, key):
        return CACHE_DIR / f"{key}_v{SYNTH_VERSION}.wav"

    def ready(self, key):
        return self.path(key).exists()

    def _generate(self, key):
        p = self.path(key)
        if p.exists():
            return p
        tmp = p.with_name(f"{p.stem}.{threading.get_ident()}.tmp")
        write_wav(tmp, SOUND_MAKERS[key]())
        tmp.replace(p)
        return p

    def _warm_cache(self):
        # short effects first so they are ready almost immediately
        for key in sorted(SOUND_MAKERS, key=lambda k: k.startswith("song")):
            try:
                self._generate(key)
            except OSError:
                pass

    def play(self, key):
        if not self.enabled:
            return

        def run():
            try:
                p = self._generate(key)
                args = [self.player, str(p)]
                if self.player == "aplay":
                    args.insert(1, "-q")
                with self.lock:
                    self._stop_locked()
                    self.proc = subprocess.Popen(
                        args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                    )
            except OSError:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _stop_locked(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None

    def stop(self):
        with self.lock:
            self._stop_locked()


# --------------------------------------------------------------------------
# Cat state
# --------------------------------------------------------------------------

class Cat:
    FIELDS = ("name", "born", "last_update", "fullness", "happiness", "energy",
              "health", "asleep", "fish_eaten", "songs_sung", "gone", "golden_ready_at")

    def __init__(self, name):
        now = time.time()
        self.name = name
        self.born = now
        self.last_update = now
        self.fullness = 70.0
        self.happiness = 70.0
        self.energy = 80.0
        self.health = 100.0
        self.asleep = False
        self.fish_eaten = 0
        self.songs_sung = 0
        self.gone = False
        self.golden_ready_at = 0.0

    def to_dict(self):
        return {f: getattr(self, f) for f in self.FIELDS}

    @classmethod
    def from_dict(cls, d):
        cat = cls(d.get("name", "Cat"))
        for f in cls.FIELDS:
            if f in d:
                setattr(cat, f, d[f])
        return cat

    def clamp(self):
        for f in ("fullness", "happiness", "energy", "health"):
            setattr(self, f, max(0.0, min(100.0, getattr(self, f))))


def save_cat(cat):
    cat.last_update = time.time()
    tmp = SAVE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cat.to_dict(), indent=2))
    tmp.replace(SAVE_PATH)


def load_cat():
    try:
        return Cat.from_dict(json.loads(SAVE_PATH.read_text()))
    except (OSError, ValueError):
        return None


def fmt_duration(secs):
    secs = int(secs)
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


# --------------------------------------------------------------------------
# Game logic
# --------------------------------------------------------------------------

class Game:
    def __init__(self, cat, sound):
        self.cat = cat
        self.sound = sound
        self.anim = None
        self.mode = "main"
        self.particles = []
        self.log = deque(maxlen=8)
        self.pets = deque()
        self.warned = set()
        now = time.time()
        self.next_idle = now + random.uniform(15, 30)
        self.next_blink = now + random.uniform(2, 6)
        self.blink_until = 0.0
        self.angry_until = 0.0
        self.last_save = now
        self.last_song = None
        self.next_particle = 0.0

    @property
    def n(self):
        return self.cat.name

    def say(self, msg):
        self.log.append(msg)

    # ---- time passing ---------------------------------------------------

    def catch_up(self):
        """Apply the time that passed while the game was closed."""
        c = self.cat
        if c.gone:
            return
        away = time.time() - c.last_update
        if away < 60:
            return
        sim = min(away, 12 * 3600)
        before = (c.fullness, c.happiness, c.energy)
        while sim > 0:
            step = min(60.0, sim)
            self.drain(step * 0.5, offline=True)
            sim -= step
        c.health = max(c.health, 10.0)
        c.clamp()
        self.say(f"You were away for {fmt_duration(away)}.")
        if c.fullness < before[0] - 20:
            self.say(f"{self.n} missed you, and missed dinner even more.")
        else:
            self.say(f"{self.n} looks up as you come in. Mrrp!")

    def drain(self, dt, offline=False):
        c = self.cat
        if c.asleep:
            c.fullness -= dt / 24
            c.energy += dt / 2.5
            c.happiness -= dt / 60
        else:
            c.fullness -= dt / 12
            c.happiness -= dt / 15
            c.energy -= dt / 25
        if offline:
            # nap through the absence instead of collapsing
            if c.energy < 20:
                c.asleep = True
            elif c.energy > 95:
                c.asleep = False
        neglect = (c.fullness < 20) + (c.happiness < 15) + (c.energy < 5)
        if neglect:
            c.health -= dt / 8 * neglect
        elif min(c.fullness, c.happiness, c.energy) > 50:
            c.health += dt / 20
        c.clamp()

    def check_warnings(self):
        c = self.cat
        rules = [
            ("hungry", c.fullness < 25, c.fullness > 40,
             f"{self.n} is HUNGRY! Meeeooow! (press f)", "hungry"),
            ("lonely", c.happiness < 25, c.happiness > 40,
             f"{self.n} looks lonely. Maybe a song or some pets?", "meow"),
            ("tired", c.energy < 15 and not c.asleep, c.energy > 30,
             f"{self.n} can barely keep their eyes open.", "yawn"),
            ("sick", c.health < 30, c.health > 45,
             f"{self.n} isn't looking well... take better care of them!", "hungry"),
        ]
        for key, bad, recovered, msg, snd in rules:
            if bad and key not in self.warned:
                self.warned.add(key)
                self.say(msg)
                self.sound.play(snd)
            elif recovered:
                self.warned.discard(key)

    def update(self, now, dt):
        c = self.cat
        self.particles = [p for p in self.particles if p["die"] > now]
        for p in self.particles:
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
        if c.gone:
            return

        self.drain(dt)
        self.check_warnings()

        if not c.asleep and c.energy <= 0:
            self.stop_anim()
            c.asleep = True
            self.say(f"{self.n} collapses into a nap from pure exhaustion.")
        if c.asleep and c.energy >= 100:
            c.asleep = False
            self.say(f"{self.n} wakes up refreshed and does a big stretch.")
            self.sound.play("meow")
        if c.health <= 0:
            self.stop_anim()
            c.gone = True
            self.mode = "main"
            self.say(f"{self.n} packed a tiny bindle and left to find a better home.")
            self.sound.play("hiss")
            save_cat(c)
            return

        self.update_anim(now)
        self.spawn_ambient(now)

        if now >= self.next_blink:
            self.blink_until = now + 0.15
            self.next_blink = now + random.uniform(2, 7)

        if now >= self.next_idle and self.anim is None and self.mode == "main":
            self.next_idle = now + random.uniform(20, 45)
            self.idle_event()

        if now - self.last_save > 30:
            self.last_save = now
            save_cat(c)

    def idle_event(self):
        c = self.cat
        if c.asleep:
            self.say(random.choice(IDLE_ASLEEP).format(n=self.n))
        elif c.fullness < 35:
            self.say(random.choice(IDLE_HUNGRY).format(n=self.n))
            self.sound.play("hungry")
        elif c.happiness > 80 and c.energy > 30 and random.random() < 0.35:
            self.say(f"{self.n} is so happy they burst into song!")
            self.start_song(spontaneous=True)
        else:
            self.say(random.choice(IDLE_AWAKE).format(n=self.n))

    # ---- animations -----------------------------------------------------

    def stop_anim(self):
        if self.anim and self.anim["kind"] in ("song", "warmup"):
            self.sound.stop()
        self.anim = None

    def update_anim(self, now):
        a = self.anim
        if not a:
            return
        t = now - a["start"]
        kind = a["kind"]
        if kind == "warmup":
            if self.sound.ready(a["key"]) or t > 20:
                self.begin_song(a["idx"], a["sad"])
        elif kind == "feed":
            if not a.get("chomped") and t >= 1.0:
                a["chomped"] = True
                self.sound.play("chomp")
            if t >= 2.6:
                self.finish_feed(a["fish"])
                self.anim = None
        elif kind == "song":
            if t >= a["ends"][-1] + 0.4:
                self.finish_song(a)
                self.anim = None
        elif kind == "yarn":
            if t >= 3.0:
                c = self.cat
                c.happiness += 18
                c.energy -= 12
                c.fullness -= 6
                c.clamp()
                self.say(f"{self.n} wins the fight against the yarn. Victory!")
                self.anim = None

    def spawn_ambient(self, now):
        if now < self.next_particle:
            return
        a = self.anim
        if a and a["kind"] == "song":
            self.next_particle = now + 0.28
            self.particles.append(dict(
                x=random.uniform(-2, 18), y=random.uniform(0, 2), vx=random.uniform(-1, 1),
                vy=-1.6, ch=random.choice("♪♫♩♬"), die=now + 2.2, color="note"))
        elif self.cat.asleep:
            self.next_particle = now + 1.2
            self.particles.append(dict(
                x=15, y=0, vx=1.2, vy=-0.8, ch=random.choice("zZ"), die=now + 3.5, color="dim"))
        else:
            self.next_particle = now + 0.5

    # ---- actions --------------------------------------------------------

    def busy(self):
        if self.anim and self.anim["kind"] in ("feed", "yarn"):
            self.say(f"{self.n} is busy right now.")
            return True
        return False

    def open_fish_menu(self):
        if self.cat.asleep:
            self.say(f"{self.n} is asleep. Wake them first with z.")
            return
        if self.busy():
            return
        self.stop_anim()
        self.mode = "fish"

    def feed(self, i):
        self.mode = "main"
        c = self.cat
        name = FISH[i][0]
        now = time.time()
        if i == 3 and now < c.golden_ready_at:
            self.say(f"No golden koi in the pond yet. Next one in {fmt_duration(c.golden_ready_at - now)}.")
            return
        if c.fullness >= 95:
            self.say(f"{self.n} sniffs the {name.lower()} and turns away. Too full!")
            return
        if i == 3:
            c.golden_ready_at = now + GOLDEN_COOLDOWN
        self.anim = dict(kind="feed", start=now, fish=i)
        self.say(f"You toss {self.n} a {name.lower()}!")

    def finish_feed(self, i):
        c = self.cat
        name, _, food, joy, hp = FISH[i]
        overfed = c.fullness > 80
        c.fullness += food
        c.happiness += joy
        c.health += hp
        c.fish_eaten += 1
        if overfed:
            c.health -= 6
            c.happiness -= 4
            self.say(f"{self.n} eats it anyway and gets a tummy ache. Too much fish!")
        elif i == 3:
            self.say(f"{self.n} devours the golden koi and glows with joy! ✨")
        else:
            self.say(f"{self.n} gobbles up the {name.lower()}. Nom nom nom!")
        c.clamp()
        self.sound.play("happy")

    def start_song(self, spontaneous=False):
        c = self.cat
        if c.asleep:
            self.say(f"{self.n} mumbles a lullaby in their sleep. Wake them to hear a song.")
            return
        if self.busy():
            return
        if self.anim and self.anim["kind"] in ("song", "warmup"):
            self.stop_anim()
            self.say(f"{self.n} stops singing mid-note and glares at you.")
            return
        if c.fullness < 15:
            self.say(f"{self.n} is too hungry to sing. Feed them fish!")
            self.sound.play("hungry")
            return
        if c.energy < 10:
            self.say(f"{self.n} is too tired to sing. Let them sleep.")
            self.sound.play("yawn")
            return
        choices = [i for i in range(len(SONGS)) if i != self.last_song]
        idx = random.choice(choices)
        self.last_song = idx
        sad = c.happiness < 35
        key = song_key(idx, sad)
        if self.sound.enabled and not self.sound.ready(key):
            self.anim = dict(kind="warmup", start=time.time(), idx=idx, sad=sad, key=key)
            self.say(f"{self.n} clears their throat... ahem... mrrrm...")
        else:
            self.begin_song(idx, sad)

    def begin_song(self, idx, sad):
        tempo, _ = song_params(sad)
        song = SONGS[idx]
        self.anim = dict(kind="song", start=time.time(), idx=idx, sad=sad,
                         ends=line_end_times(song, tempo))
        self.sound.play(song_key(idx, sad))
        version = " (a melancholy version)" if sad else ""
        self.say(f"♪ {self.n} sings \"{song['title']}\"{version} ♪")

    def finish_song(self, a):
        c = self.cat
        c.songs_sung += 1
        c.energy -= 8
        if a["sad"]:
            c.happiness += 20
            self.say(f"{self.n} feels better after singing the blues.")
        else:
            c.happiness += 15
            self.say(f"{self.n} takes a bow. Bravo!")
        c.clamp()

    def pet(self):
        c = self.cat
        now = time.time()
        while self.pets and now - self.pets[0] > 6:
            self.pets.popleft()
        self.pets.append(now)
        if c.asleep:
            c.happiness += 3
            self.say(f"{self.n} purrs in their sleep.")
            self.sound.play("purr")
        elif len(self.pets) >= 5:
            self.pets.clear()
            c.happiness -= 5
            self.angry_until = now + 1.5
            self.say(f"{self.n} has had ENOUGH and swats your hand! Hsss!")
            self.sound.play("hiss")
        else:
            c.happiness += 7
            self.say(random.choice([
                f"You scratch {self.n} behind the ears. Purrrr...",
                f"{self.n} leans into your hand and purrs.",
                f"{self.n} headbutts you affectionately.",
            ]))
            if not (self.anim and self.anim["kind"] == "song"):
                self.sound.play("purr")
            for _ in range(3):
                self.particles.append(dict(
                    x=random.uniform(2, 14), y=0, vx=random.uniform(-1, 1), vy=-1.2,
                    ch="♥", die=now + 1.8, color="heart"))
        c.clamp()

    def play_yarn(self):
        c = self.cat
        if c.asleep:
            self.say(f"{self.n} is asleep. The yarn will have to wait.")
            return
        if self.busy():
            return
        if c.energy < 15:
            self.say(f"{self.n} watches the yarn roll by. Too tired to chase it.")
            return
        self.stop_anim()
        self.anim = dict(kind="yarn", start=time.time())
        self.say(f"You roll a ball of yarn. {self.n} pounces!")

    def toggle_sleep(self):
        c = self.cat
        if c.asleep:
            c.asleep = False
            if c.energy < 40:
                c.happiness -= 5
                self.say(f"You wake {self.n} up. They are grumpy about it.")
                self.sound.play("hiss")
            else:
                self.say(f"{self.n} wakes up and stretches.")
                self.sound.play("meow")
        else:
            if c.energy > 80:
                self.say(f"{self.n} isn't tired. They want to PLAY.")
                return
            self.stop_anim()
            c.asleep = True
            self.say(f"{self.n} curls up into a fluffy ball and dozes off.")
            self.sound.play("yawn")
        c.clamp()

    def toggle_mute(self):
        if not self.sound.player:
            self.say("No audio player (pw-play, paplay, aplay) found. Sound is off.")
            return
        self.sound.enabled = not self.sound.enabled
        if not self.sound.enabled:
            self.sound.stop()
        self.say("Sound on." if self.sound.enabled else "Sound muted.")

    def handle_key(self, key):
        """Returns 'quit', 'new' or None."""
        try:
            ch = chr(key).lower()
        except (ValueError, OverflowError):
            ch = ""
        if ch == "q":
            return "quit"
        if self.cat.gone:
            return "new" if ch == "n" else None
        if self.mode == "fish":
            if ch in "1234" and ch:
                self.feed(int(ch) - 1)
            else:
                self.mode = "main"
            return None
        actions = {
            "f": self.open_fish_menu, "s": self.start_song, "p": self.pet,
            "y": self.play_yarn, "z": self.toggle_sleep, "m": self.toggle_mute,
        }
        if ch in actions:
            actions[ch]()
        return None

    # ---- presentation helpers -------------------------------------------

    def mood(self):
        c = self.cat
        if c.gone:
            return "Gone"
        if c.asleep:
            return "Sleeping"
        if c.health < 30:
            return "Sick"
        if c.fullness < 25:
            return "Hungry"
        if c.energy < 20:
            return "Sleepy"
        if c.happiness < 30:
            return "Sad"
        if self.anim and self.anim["kind"] == "song":
            return "Singing"
        if c.happiness > 75:
            return "Delighted"
        return "Content"

    def face(self, now):
        """(left eye, right eye, mouth)"""
        c = self.cat
        a = self.anim
        flip = int(now * 4) % 2
        if now < self.angry_until:
            return (">", "<", "A")
        if a and a["kind"] == "feed":
            if now - a["start"] < 1.0:
                return ("O", "O", "o")
            return ("^", "^", "O" if flip else "-")
        if a and a["kind"] == "song":
            eye = "T" if a["sad"] else "^"
            return (eye, eye, "O" if flip else "o")
        if a and a["kind"] == "yarn":
            return ("@", "@", "w")
        if c.asleep:
            return ("-", "-", ".")
        if now < self.blink_until:
            return ("-", "-", self.face_idle()[2])
        return self.face_idle()

    def face_idle(self):
        c = self.cat
        if c.health < 30:
            return ("x", "x", "~")
        if c.fullness < 25:
            return ("O", "O", "o")
        if c.energy < 20:
            return ("=", "=", ".")
        if c.happiness < 30:
            return ("T", "T", "~")
        if c.happiness > 70:
            return ("^", "^", "w")
        return ("o", "o", ".")


# --------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------

def cat_lines(le, re, mouth, tail_frame):
    lines = [
        "    /\\_____/\\",
        f"   /  {le}   {re}  \\",
        f"  ( ==  {mouth}  == )",
        "   )         (",
        "  (           )",
        " ( (  )   (  ) )",
        "(__(__)___(__)__)",
    ]
    if tail_frame:
        lines[3] += "       )"
        lines[4] += "      /"
    else:
        lines[3] += "      )"
        lines[4] += "     /"
    lines[5] += "   _/"
    return lines


C_GOOD, C_MID, C_BAD, C_TITLE, C_NOTE, C_FISH, C_CAT, C_HEART = range(1, 9)


def init_colors():
    if not curses.has_colors():
        return
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        bg = curses.COLOR_BLACK
    pairs = {
        C_GOOD: curses.COLOR_GREEN, C_MID: curses.COLOR_YELLOW, C_BAD: curses.COLOR_RED,
        C_TITLE: curses.COLOR_CYAN, C_NOTE: curses.COLOR_MAGENTA, C_FISH: curses.COLOR_BLUE,
        C_CAT: curses.COLOR_YELLOW, C_HEART: curses.COLOR_RED,
    }
    for pid, fg in pairs.items():
        curses.init_pair(pid, fg, bg)


def cp(pid):
    return curses.color_pair(pid) if curses.has_colors() else 0


def put(scr, y, x, s, attr=0):
    h, w = scr.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    if x < 0:
        s = s[-x:]
        x = 0
    s = s[: max(0, w - x - (1 if y == h - 1 else 0))]
    if not s:
        return
    try:
        scr.addstr(y, x, s, attr)
    except curses.error:
        pass


def draw_bar(scr, y, x, label, val, width=20):
    filled = int(round(val / 100 * width))
    color = cp(C_GOOD) if val >= 60 else cp(C_MID) if val >= 30 else cp(C_BAD)
    put(scr, y, x, f"{label:<10}[")
    put(scr, y, x + 11, "█" * filled, color)
    put(scr, y, x + 11 + filled, "░" * (width - filled), curses.A_DIM)
    put(scr, y, x + 11 + width, f"] {val:3.0f}")


def wrap(text, width):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        if cur and len(cur) + 1 + len(wd) > width:
            lines.append(cur)
            cur = wd
        else:
            cur = f"{cur} {wd}" if cur else wd
    if cur:
        lines.append(cur)
    return lines


def draw(scr, game, now):
    scr.erase()
    h, w = scr.getmaxyx()
    if w < MIN_W or h < MIN_H:
        put(scr, 0, 0, f"Make the terminal at least {MIN_W}x{MIN_H} (now {w}x{h}).")
        put(scr, 1, 0, "Press q to quit.")
        scr.refresh()
        return

    c = game.cat
    title = "=^.^=  C A T   S I M U L A T O R  =^.^="
    put(scr, 0, (w - len(title)) // 2, title, cp(C_TITLE) | curses.A_BOLD)

    cx, cy = 6, 5
    px = 46  # right panel

    if c.gone:
        msg = [
            f"{c.name} has run away.",
            "",
            "They left a note: \"gone to find someone with more fish. -" + c.name[:1] + "\"",
            "",
            f"Lived with you for {fmt_duration(c.last_update - c.born)}, "
            f"ate {c.fish_eaten} fish and sang {c.songs_sung} songs.",
            "",
            "[n] adopt a new cat    [q] quit",
        ]
        for i, line in enumerate(msg):
            put(scr, 6 + i, (w - len(line)) // 2, line, curses.A_BOLD if i == 0 else 0)
        scr.refresh()
        return

    # --- the cat ---
    le, re, mouth = game.face(now)
    a = game.anim
    yarn_offset = 0
    if a and a["kind"] == "yarn":
        yarn_offset = int(round(math.sin((now - a["start"]) * 6) * 2))
    tail = int(now * (4 if c.happiness > 60 else 1.5)) % 2
    cat_attr = cp(C_CAT) | (curses.A_DIM if c.asleep else curses.A_BOLD)
    for i, line in enumerate(cat_lines(le, re, mouth, tail)):
        put(scr, cy + i, cx + yarn_offset, line, cat_attr)
    put(scr, cy + 7, 1, "▔" * 40, curses.A_DIM)

    # fish flying in / being eaten
    if a and a["kind"] == "feed":
        t = now - a["start"]
        art = FISH[a["fish"]][1]
        attr = cp(C_MID) | curses.A_BOLD if a["fish"] == 3 else cp(C_FISH) | curses.A_BOLD
        if t < 1.0:
            fx = int(cx + 34 - (34 - 16) * t)
            put(scr, cy + 2, fx, art, attr)
        else:
            put(scr, cy - 1, cx + 16, "nom nom" if int(now * 3) % 2 else "NOM NOM", curses.A_BOLD)
    if a and a["kind"] == "yarn":
        t = now - a["start"]
        yx = cx + 20 + int(math.sin(t * 3) * 10)
        yy = cy + 6 - abs(int(math.sin(t * 7) * 2))
        put(scr, yy, yx, "@", cp(C_BAD) | curses.A_BOLD)

    for p in game.particles:
        color = {"note": cp(C_NOTE) | curses.A_BOLD, "heart": cp(C_HEART) | curses.A_BOLD,
                 "dim": curses.A_DIM}[p["color"]]
        put(scr, int(cy + p["y"]) - 1, int(cx + p["x"]), p["ch"], color)

    # --- stats panel ---
    put(scr, 2, px, c.name, curses.A_BOLD | cp(C_TITLE))
    put(scr, 2, px + len(c.name) + 2, f"age {fmt_duration(now - c.born)}", curses.A_DIM)
    put(scr, 3, px, f"Mood: {game.mood()}")
    draw_bar(scr, 5, px, "Fullness", c.fullness)
    draw_bar(scr, 6, px, "Happiness", c.happiness)
    draw_bar(scr, 7, px, "Energy", c.energy)
    draw_bar(scr, 8, px, "Health", c.health)
    put(scr, 10, px, f"Fish eaten: {c.fish_eaten}   Songs sung: {c.songs_sung}")
    if game.sound.player:
        snd = f"Sound: {'on' if game.sound.enabled else 'muted'} ({game.sound.player})"
    else:
        snd = "Sound: unavailable"
    put(scr, 11, px, snd, curses.A_DIM)

    # --- context panel (fish menu or lyrics) ---
    if game.mode == "fish":
        put(scr, 13, px, "Pick a fish:", curses.A_BOLD)
        for i, (name, art, food, joy, hp) in enumerate(FISH):
            extra = f" +{hp} hp" if hp else ""
            line = f"{i + 1}) {name:<11}{art:<11}+{food} food +{joy} joy{extra}"
            attr = 0
            if i == 3 and now < c.golden_ready_at:
                line = f"4) Golden Koi  (back in {fmt_duration(c.golden_ready_at - now)})"
                attr = curses.A_DIM
            put(scr, 14 + i, px, line[: w - px - 1], attr)
    elif a and a["kind"] in ("song", "warmup"):
        song = SONGS[a["idx"]]
        put(scr, 13, px, f"♪ {song['title']}" + (" (blues)" if a["sad"] else ""),
            cp(C_NOTE) | curses.A_BOLD)
        if a["kind"] == "song":
            t = now - a["start"]
            cur = next((i for i, e in enumerate(a["ends"]) if t < e), len(a["ends"]))
            for i, (lyric, _) in enumerate(song["lines"]):
                if i < cur:
                    put(scr, 14 + i, px, f"  {lyric}", curses.A_DIM)
                elif i == cur:
                    put(scr, 14 + i, px, f"▶ {lyric}", curses.A_BOLD)
                else:
                    put(scr, 14 + i, px, f"  {lyric}", curses.A_DIM)
            frac = min(1.0, t / a["ends"][-1])
            put(scr, 18, px, "─" * int(frac * 30), cp(C_NOTE))
        else:
            put(scr, 14, px, "  (warming up the vocal cords...)", curses.A_DIM)

    # --- message log ---
    log_top = cy + 9
    log_bottom = h - 3
    width = min(w - 4, px - 4) if game.mode == "fish" or (a and a["kind"] in ("song", "warmup")) else w - 4
    rows = []
    for msg in game.log:
        rows += wrap(msg, width)
    rows = rows[-(log_bottom - log_top + 1):]
    for i, row in enumerate(rows):
        attr = curses.A_BOLD if i == len(rows) - 1 else curses.A_DIM
        put(scr, log_top + i, 2, row, attr)

    # --- help ---
    if game.mode == "fish":
        help_ = " 1-4 choose a fish   any other key: cancel "
    else:
        help_ = " [f]eed fish  [s]ing  [p]et  [y]arn  [z] sleep/wake  [m]ute  [q]uit "
    put(scr, h - 1, max(0, (w - len(help_)) // 2), help_, curses.A_REVERSE)
    scr.refresh()


def ask_name(scr):
    scr.nodelay(False)
    curses.echo()
    try:
        curses.curs_set(1)
    except curses.error:
        pass
    scr.erase()
    h, w = scr.getmaxyx()
    art = cat_lines("o", "o", "w", 0)
    for i, line in enumerate(art):
        put(scr, 2 + i, 4, line, cp(C_CAT) | curses.A_BOLD)
    put(scr, 11, 4, "A stray kitten has wandered in, looking for fish!", curses.A_BOLD)
    put(scr, 13, 4, "What will you name it? (Enter for a random name) ")
    scr.refresh()
    try:
        raw = scr.getstr(13, 54, 20)
        name = raw.decode("utf-8", "ignore").strip()
    except curses.error:
        name = ""
    curses.noecho()
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    scr.nodelay(True)
    return name or random.choice(DEFAULT_NAMES)


def run(scr):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    init_colors()
    scr.keypad(True)
    sound = Sound()

    cat = load_cat()
    if cat is None:
        cat = Cat(ask_name(scr))
        game = Game(cat, sound)
        game.say(f"Welcome home, {cat.name}! Keep them fed, happy and rested.")
        game.say("Tip: cats love fish and singing. Try f and s.")
        sound.play("meow")
    else:
        game = Game(cat, sound)
        game.catch_up()
        if not cat.gone:
            sound.play("meow")
    save_cat(cat)

    scr.nodelay(True)
    last = time.time()
    try:
        while True:
            now = time.time()
            dt = min(now - last, 1.0)
            last = now
            game.update(now, dt)
            draw(scr, game, now)
            key = scr.getch()
            while key != -1:
                result = game.handle_key(key)
                if result == "quit":
                    return
                if result == "new":
                    cat = Cat(ask_name(scr))
                    game = Game(cat, sound)
                    game.say(f"Welcome home, {cat.name}! Try to do better this time.")
                    sound.play("meow")
                    save_cat(cat)
                    last = time.time()
                key = scr.getch()
            curses.napms(50)
    finally:
        save_cat(game.cat)
        sound.stop()


def main():
    locale.setlocale(locale.LC_ALL, "")
    os.environ.setdefault("ESCDELAY", "25")
    try:
        curses.wrapper(run)
    except KeyboardInterrupt:
        pass
    cat = load_cat()
    if cat and not cat.gone:
        print(f"{cat.name} will be waiting for you. (Saved to {SAVE_PATH.name})")


if __name__ == "__main__":
    main()
