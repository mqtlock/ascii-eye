"""Everything you are likely to want to change. Restart the wallpaper afterwards."""
EYE_WIDTH = 0.70            # corner-to-corner width of the eye, as a fraction of the screen width
CELL_W, CELL_H = 5, 9       # character cell in points; smaller = more detail, more CPU
GREY_LEVELS = 8             # brightness steps available to each character
FOLLOW_SPEED = 18.0         # higher = the gaze catches the cursor sooner (18 is about 0.1 s behind)
BLINK_EVERY = (3.0, 8.0)    # random gap between blinks, in seconds
DOUBLE_BLINK_CHANCE = 0.15
IDLE_AFTER = 5.0            # seconds without mouse movement before it starts glancing around
FPS = 30
