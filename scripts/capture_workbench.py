"""Reproduce M5 screenshots on Linux/X11 with original fixed fixture output.

Run from checkout with a real X11 display or xvfb-run -a. Requires Tk and
Pillow with X11 capture support. No model, network, corpus approval or training is involved.
"""
import json
from pathlib import Path
from PIL import ImageGrab
import time
import tkinter as tk

from gobshite.desktop import Desktop
from gobshite.style import Style
from gobshite.workbench import Session

SOURCE = 'The plan is complicated and will not solve the problem.\n\nWe should spend more time discussing a simpler alternative.'
OUTPUTS = [
    "Mate, this plan's a massive bloody faff, like trying to untangle your headphones with a fish finger. It ain't sorting the problem.\n\nWe should have a proper chat about something simpler before we crack on.",
    "This plan's as fiddly as a shopping trolley with five wonky wheels, mate, and it won't fix the problem.\n\nLet's spend a bit longer talking through an easier way."
]
VERSE = '[Verse]\nWe waited for the light\nAnd worked into the night\n\n[Chorus]\nThe engines lost their spark\nWe stumbled in the dark'
VERSE_OUT = '[Verse]\nWe hung about for light\nAnd grafted through the night\n\n[Chorus]\nThe gubbins lost their spark\nWe bumbled in the dark'


class Fixture:
    def __init__(self, *_args, **_kwargs): self.i = 0
    def generate(self, messages):
        source = json.loads(messages[-1]['content'])['source']
        if source == VERSE: return VERSE_OUT
        if source != SOURCE: raise ValueError('Only screenshot fixture inputs supported')
        result = OUTPUTS[self.i % 2]; self.i += 1; return result


def wait(root, app):
    deadline = time.monotonic() + 10
    while app.busy and time.monotonic() < deadline:
        root.update(); time.sleep(.03)
    if app.busy or not app.result: raise RuntimeError('Fixture generation did not finish')
    root.update(); time.sleep(.3); root.update()


def capture(root, app, name, page):
    app.notebook.select(page); root.update(); time.sleep(.25); root.update()
    out = Path('docs/screenshots') / name
    x, y = root.winfo_rootx(), root.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(out)


if __name__ == '__main__':
    root = tk.Tk()
    app = Desktop(root, session=Session(factory=Fixture, dictionary={
        word: {'syllables': 1, 'rhyme': rhyme, 'stress': '1'} for word, rhyme in
        [('light','aɪt'), ('night','aɪt'), ('spark','ɑːk'), ('dark','ɑːk')]
    }), fixture=True)
    app.set_style(Style(dialect='brighton-town-boy', stupidity=85, vulgarity=80))
    app.count.set('2'); app.source.insert('1.0', SOURCE); app.generate(); wait(root, app)
    capture(root, app, 'workbench.png', 0)
    capture(root, app, 'workbench-model.png', 1)
    app.source.delete('1.0', 'end'); app.source.insert('1.0', VERSE)
    app.lyrics.set(True); app.count.set('1'); app.generate(); wait(root, app)
    capture(root, app, 'workbench-lyrics.png', 2)
    root.destroy()
