"""Quick self-check:  .venv/bin/python check.py"""
import random

import numpy as np

from eye import BALL_R, IRIS_R, LID_MAX, MAX_PITCH, MAX_YAW, Eye
from motion import Gaze, Mood


def main():
    eye = Eye(1512, 982)
    random.seed(4)
    mood, gaze = Mood(0), Gaze((756, 491), (1512, 982), eye.unit)
    shown = np.full(len(eye.at), -99, np.float32)
    blinks, was, t = 0, False, 0.0
    while t < 120:
        t += 1 / 30
        cursor = (random.uniform(-3000, 3000), random.uniform(-3000, 3000)) if t < 60 and random.random() < .1 else mood.cursor
        mood.update(t, cursor or (0, 0))
        s = gaze.step(mood, t, 1 / 30)
        assert abs(s["gx"]) <= 1.01 and abs(s["gy"]) <= 1.01 and 0 <= s["lid"] <= LID_MAX and .3 < s["pupil"] < .6, s
        blinks, was = blinks + (mood.blinking and not was), mood.blinking
        codes = eye.cells(**s, shown=shown)
    assert 120 / 9 < blinks < 120 / 3, blinks

    # after all that movement, the pupil is still solid black
    for gx in np.linspace(-.8, .8, 17):
        for gy in np.linspace(-.8, .8, 9):
            for pupil in (.34, .45, .58):
                yaw, pitch = gx * MAX_YAW, gy * MAX_PITCH
                axis = np.array([np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch)])
                off = np.linalg.norm(eye.p.T - BALL_R * axis, axis=1)
                codes = eye.cells(gx, gy, 1, pupil, shown=shown)[eye.at]
                middle = (off < pupil * IRIS_R * .93) & (eye.hair[85] == 0) & (eye.skin[85] < 3)   # 85 = lid at rest; skip cells the lid covers
                assert middle.sum() > 50 and not eye.glyphs.tiles[codes[middle]].any(), (gx, gy, pupil)
    assert len(set(eye.glyphs.chars)) == 95
    print(f"ok: {blinks} blinks in 120 s, gaze stays in range, pupil is black")


if __name__ == "__main__":      # the renderer starts worker processes, which import this file
    main()
