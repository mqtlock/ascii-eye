"""What the eye does over time: following, glancing, blinking, breathing. No macOS code here."""
import math
import random

from eye import LID_MAX, lid_for
from settings import BLINK_EVERY, DOUBLE_BLINK_CHANCE, FOLLOW_SPEED, IDLE_AFTER

CLOSE, HOLD, OPEN = 0.09, 0.04, 0.24        # seconds
REST_PUPIL, NEAR_PUPIL = 0.36, 0.56


class Mood:
    """Shared by every monitor's eye, so they blink and glance together."""

    def __init__(self, now):
        self.cursor, self.moved = None, now
        self.glance, self.next_glance = None, 0
        self.blink_at = now + random.uniform(*BLINK_EVERY)
        self.again = False
        self.blink, self.blinking = 0.0, False

    def update(self, now, cursor):
        if cursor != self.cursor:
            self.cursor, self.moved, self.glance = cursor, now, None
        elif now - self.moved > IDLE_AFTER and now > self.next_glance:
            self.glance = (0, 0) if random.random() < .25 else (random.gauss(0, .38), random.gauss(0, .30))
            self.next_glance = now + random.uniform(.8, 4)

        if now >= self.blink_at and not self.blinking:      # start from this frame, however late it is
            self.blinking, self.blink_at = True, now
        t = now - self.blink_at
        if t < 0:
            self.blink = 0.0
        elif t < CLOSE:
            self.blink = math.sin(t / CLOSE * math.pi / 2)
        elif t < CLOSE + HOLD:
            self.blink = 1.0
        elif t < CLOSE + HOLD + OPEN:
            self.blink = .5 + .5 * math.cos((t - CLOSE - HOLD) / OPEN * math.pi)
        else:
            self.blink, self.blinking = 0.0, False
            self.again = not self.again and random.random() < DOUBLE_BLINK_CHANCE
            self.blink_at = now + (.08 if self.again else random.uniform(*BLINK_EVERY))


class Spring:
    """Critically damped: fast, never overshoots, same feel at any frame rate."""

    def __init__(self, x):
        self.x, self.v = x, 0.0

    def step(self, target, speed, dt):
        d, k = self.x - target, math.exp(-speed * dt)
        a = self.v + speed * d
        self.x, self.v = target + (d + a * dt) * k, (self.v - speed * a * dt) * k
        return self.x


class Gaze:
    """One eye. centre, size: the monitor in global points; unit: half the eye width in points."""

    def __init__(self, centre, size, unit):
        self.centre, self.size, self.unit = centre, size, unit
        self.x, self.y, self.pupil = Spring(0.0), Spring(0.0), Spring(REST_PUPIL)

    def step(self, mood, now, dt):
        dx, dy = mood.cursor[0] - self.centre[0], mood.cursor[1] - self.centre[1]
        tx, ty = dx / (.30 * self.size[0]), dy / (.30 * self.size[1])
        speed = FOLLOW_SPEED
        if mood.glance:
            (tx, ty), speed = mood.glance, FOLLOW_SPEED * 1.8
        x = self.x.step(tx / math.hypot(1, tx), speed, dt)              # soft limit at -1..1
        y = self.y.step(ty / math.hypot(1, ty), speed, dt)
        near = math.exp(-(math.hypot(dx, dy) / self.unit / .8) ** 2) * (0 if mood.glance else 1)
        breath = .010 * math.sin(now * 1.1) + .006 * math.sin(now * 2.7 + 1)
        pupil = self.pupil.step(REST_PUPIL + (NEAR_PUPIL - REST_PUPIL) * near, 5, dt) + breath
        # rounded to about a quarter of a character, so a still eye costs nothing
        return dict(gx=round(x / .004) * .004, gy=round(y / .008) * .008, pupil=round(pupil / .010) * .010,
                    lid=round(lid_for(y) * (1 - mood.blink) / LID_MAX * 95) / 95 * LID_MAX)
