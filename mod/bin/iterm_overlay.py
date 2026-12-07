#!/usr/bin/env python3
"""Draw real images over the cell previews of inline-images, in iTerm2.

Claude Code owns the screen, so a mod cannot print an image itself. In iTerm2
the mod draws its cell preview with a hidden marker at the start of every row
(see `render.py cells --marker`): the box's id and the row's number. This
daemon watches one iTerm2 session through the iTerm2 Python API and draws the
real image over each box it finds, with the iTerm2 inline images protocol, as
if the program had printed it there.

Claude Code repaints only the cells that it thinks have changed. Two rules
keep the screen right:

1. Every marker cell differs from the one in the same column on any other row
   of the box. When a box moves, all its marker cells change, Claude Code paints
   them, and the box is found and drawn in its new place. Box cells never equal
   text or blank cells, so no piece of an old image stays outside a box.
2. When Claude Code paints part of a drawn image again, matching glyphs can
   identify rows of the box even when their markers are only partly restored.
   Only clean runs are repaired; rows still covered by a menu are left alone.

A box is drawn only where it stands still for one look, and only the rows of it
that are on the screen, so a draw never scrolls the screen. Before any draw the
screen is read again, and the box must still be where it was.

    iterm_overlay.py --session <ITERM_SESSION_ID>

It prints one JSON line when it is ready, or one with the reason it cannot run,
and then runs until its parent exits. It needs `python3 -m pip install iterm2`
and iTerm2 > Settings > General > Magic > Enable Python API. With
INLINE_IMAGES_DEBUG=<file> it writes what it does to that file.
"""

import argparse
import asyncio
import base64
import io
import json
import os
import re
import sys
import time
from collections import OrderedDict, defaultdict

# render.py sits beside this file; it knows where the cache is. It needs no
# Pillow to be imported.
HERE = os.path.dirname(os.path.abspath(__file__))

if HERE not in sys.path:
    sys.path.insert(0, HERE)

import render  # noqa: E402

SIGNATURE = "⣿"
MARKER_CELLS = 5
BLANK = 0x2800
CHUNK = 65536  # base64 characters in one FilePart
MAX_INJECT_BYTES = 256 * 1024  # bound each complete image transfer, not just each FilePart
SETTLE_SECONDS = 0.03  # let a frame that is being written finish first
QUIET_SECONDS = 0.3  # draw when the screen has not changed for this long
BUSY_STEADY_SECONDS = 2.0  # or, while it keeps changing (a turn runs), when a box stood still this long
HEARTBEAT_SECONDS = 0.5  # look anyway, in case a change was not reported
LOOK_INTERVAL = 0.1  # at most ten looks a second: a burst of changes is one look
LOOK_SECONDS = 10  # a look that takes longer is stuck: give up on it
MISSING_SECONDS = 5  # a marker with no record is not looked for again until then
MAX_RECORDS = 64  # records kept in memory, the least recently used dropped first
MAX_PICTURES = 4  # decoded box PNGs kept to cut rows from
MAX_CROP_BYTES = 64 * 1024 * 1024  # PNGs of cut rows kept

BRAILLE = re.compile("[⠀-⣿]")


def emit(message):
    print(json.dumps(message), flush=True)


DEBUG_LOG = os.environ.get("INLINE_IMAGES_DEBUG")


def debug(text):
    """One line in the file that INLINE_IMAGES_DEBUG names, when it names one."""
    if DEBUG_LOG:
        with open(DEBUG_LOG, "a") as handle:
            handle.write("%.3f %s\n" % (time.time(), text))


try:
    from PIL import Image
except ImportError:  # without Pillow, only a box that is all on the screen is drawn
    Image = None


def overlay_dir():
    """Where render.py writes its records: the same function finds the cache."""
    return os.path.join(render.cache_dir(), "overlays")


class Overlays:
    """The images the mod registered, by marker, read when first seen.

    Everything here is bounded: records, decoded pictures and cut rows are each
    dropped least recently used first, so a long session does not grow.
    """

    def __init__(self):
        self.loaded = OrderedDict()  # marker -> (columns, rows, PNG bytes)
        self.glyphs = {}
        self.missing = {}  # marker -> when it had no record
        self.pictures = OrderedDict()  # marker -> the decoded PNG
        self.crops = OrderedDict()  # (marker, first, last) -> PNG bytes
        self.crop_bytes = 0

    def glyph(self, marker, row, column):
        """The glyph that render.py drew at one cell of a box, or None."""
        found = self.loaded.get(marker)

        if found is None:
            return None

        columns = found[0]
        glyphs = self.glyphs.get(marker, "")
        at = row * columns + column

        return glyphs[at] if 0 <= column < columns and 0 <= at < len(glyphs) else None

    def get(self, marker):
        found = self.loaded.get(marker)

        if found is not None:
            self.loaded.move_to_end(marker)
            return found

        now = time.monotonic()

        # Braille text can look like a marker by chance: do not read the disk at every look for it.
        if now - self.missing.get(marker, -MISSING_SECONDS) < MISSING_SECONDS:
            return None

        try:
            with open(os.path.join(overlay_dir(), marker + ".json")) as handle:
                record = json.load(handle)

            with open(record["png"], "rb") as handle:
                data = handle.read()

            found = (int(record["columns"]), int(record["rows"]), data)
            glyphs = str(record.get("glyphs", ""))
        except (OSError, ValueError, KeyError, TypeError, render.UnsafeCache) as problem:
            debug("no record for %s: %s" % (marker, problem))

            if len(self.missing) > 4096:
                self.missing.clear()

            self.missing[marker] = now
            return None  # not registered (yet): look again later

        self.missing.pop(marker, None)
        self.loaded[marker] = found
        self.glyphs[marker] = glyphs

        while len(self.loaded) > MAX_RECORDS:
            self.forget(next(iter(self.loaded)))

        return found

    def forget(self, marker):
        self.loaded.pop(marker, None)
        self.glyphs.pop(marker, None)
        self.pictures.pop(marker, None)

        for key in [key for key in self.crops if key[0] == marker]:
            self.crop_bytes -= len(self.crops.pop(key))

    def picture(self, marker):
        """The box PNG decoded, once for all the cuts of it."""
        found = self.pictures.get(marker)

        if found is not None:
            self.pictures.move_to_end(marker)
            return found

        found = Image.open(io.BytesIO(self.loaded[marker][2]))
        found.load()
        self.pictures[marker] = found

        while len(self.pictures) > MAX_PICTURES:
            self.pictures.popitem(last=False)

        return found

    def rows(self, marker, first, last):
        """The PNG of rows `first` to `last` of the box, or None when it cannot be cut."""
        columns, rows, data = self.loaded[marker]

        if first == 0 and last == rows - 1:
            return data

        key = (marker, first, last)
        found = self.crops.get(key)

        if found is not None:
            self.crops.move_to_end(key)
            return found

        if Image is None:
            return None

        picture = self.picture(marker)
        top = round(picture.height * first / rows)
        bottom = round(picture.height * (last + 1) / rows)
        out = io.BytesIO()

        if getattr(picture, "n_frames", 1) > 1:
            # An animation (render.py wrote a GIF): every frame cut, so it plays on.
            frames = []
            durations = []

            for index in range(picture.n_frames):
                picture.seek(index)
                frames.append(picture.convert("RGBA").crop((0, top, picture.width, bottom)))
                durations.append(picture.info.get("duration", 100))

            picture.seek(0)
            frames[0].save(
                out, "GIF", save_all=True, append_images=frames[1:], duration=durations, loop=picture.info.get("loop", 0), disposal=2
            )
        else:
            # Level 1: the PNG goes straight to iTerm2 on this machine, so speed beats size.
            picture.crop((0, top, picture.width, bottom)).save(out, "PNG", compress_level=1)

        found = out.getvalue()
        self.crops[key] = found
        self.crop_bytes += len(found)

        while self.crop_bytes > MAX_CROP_BYTES and len(self.crops) > 1:
            _, old = self.crops.popitem(last=False)
            self.crop_bytes -= len(old)

        return found


# ---------------------------------------------------------------------------
# Reading the screen. `line` is the API's LineContents, or anything with
# `string`, `string_at(x)` and `style_at(x)`.


def cell(line, column):
    """The text of one cell; empty past the end of the line, which the API trims."""
    try:
        return line.string_at(column)
    except IndexError:
        return ""


def style(line, column):
    try:
        return line.style_at(column)
    except IndexError:
        return None


def image_kind(line, column):
    found = style(line, column)
    kind = found.image if found is not None else None
    return kind.name if kind is not None and kind.name != "NONE" else None


def is_image(line, column):
    return image_kind(line, column) == "ITERM2"


class Snapshot:
    """One read of the screen, each row's cells read at most once.

    The API builds a new LineContents, parsing all its style runs, at every
    call of `line`, and a look asks for the same rows many times: for markers,
    for damage, for clean runs. Here a row is read once, into a list of
    (text, image protocol or None) for each cell.
    """

    def __init__(self, contents):
        self.contents = contents
        self.number_of_lines = contents.number_of_lines
        self.number_of_lines_above_screen = getattr(contents, "number_of_lines_above_screen", 0)
        self.lines = {}
        self.rows = {}

    def line(self, row):
        found = self.lines.get(row)

        if found is None:
            found = self.lines[row] = self.contents.line(row)

        return found

    def text(self, row):
        return self.line(row).string

    def cells(self, row, width):
        """(text, image protocol or None) for the first `width` cells, at least."""
        found = self.rows.get(row)

        if found is None or len(found) < width:
            line = self.line(row)
            found = found or []
            found.extend((cell(line, column), image_kind(line, column)) for column in range(len(found), width))
            self.rows[row] = found

        return found


def snapshot(contents):
    return contents if isinstance(contents, Snapshot) else Snapshot(contents)


def read_marker(glyphs):
    """The (marker, row) that five glyphs carry, or None: render.py's marker_glyphs, undone."""
    if len(glyphs) != MARKER_CELLS or any(len(glyph) != 1 or not BLANK <= ord(glyph) <= BLANK + 0xFF for glyph in glyphs):
        return None

    check, *shuffled, row = (ord(glyph) - BLANK for glyph in glyphs)
    marker = bytes((value - row * 37 - index * 11) & 0xFF for index, value in enumerate(shuffled, start=1))

    if (marker[0] + marker[1] + marker[2] + row * 37 + 0x5A) & 0xFF != check:
        return None

    return marker.hex(), row


def is_braille(text):
    return len(text) == 1 and BLANK <= ord(text) <= BLANK + 0xFF


def markers_in(contents, width):
    """Each row marker on the screen: (screen row, column, marker, row of the box)."""
    screen = snapshot(contents)

    for row in range(screen.number_of_lines):
        # Most rows have no braille at all: one search of the row's text skips them.
        if not BRAILLE.search(screen.text(row)):
            continue

        texts = [text if image is None else "" for text, image in screen.cells(row, width)]

        for column in range(max(0, width - MARKER_CELLS + 1)):
            if not is_braille(texts[column]):
                continue

            found = read_marker(texts[column : column + MARKER_CELLS])

            if found is not None:
                yield (row, column) + found


def spans(found):
    """Group row markers into boxes: (marker, column, screen row of box row 0, first row, last row).

    The rows run from the first marker seen to the last: rows between them that
    show no marker still belong to the box (Claude Code may have left a marker
    cell under an image because it did not change).
    """
    boxes = defaultdict(list)

    for screen_row, column, marker, box_row in found:
        boxes[(marker, column, screen_row - box_row)].append(box_row)

    for (marker, column, top), box_rows in sorted(boxes.items()):
        yield marker, column, top, min(box_rows), max(box_rows)


# ---------------------------------------------------------------------------
# Writing to the screen.


def sequence(row, column, columns, rows, data):
    """Save the cursor, draw the image at a cell, and restore the cursor.

    The image goes in chunks (MultipartFile, as imgcat 3 sends it): iTerm2 prints
    one File= sequence of about a megabyte as text. The whole transfer is one
    inject, so no output of Claude Code can land between its chunks.
    """
    payload = base64.b64encode(data).decode("ascii")
    arguments = "inline=1;size=%d;width=%d;height=%d;preserveAspectRatio=0;doNotMoveCursor=1" % (
        len(data),
        columns,
        rows,
    )
    parts = "".join("\x1b]1337;FilePart=%s\x07" % payload[at : at + CHUNK] for at in range(0, len(payload), CHUNK))

    return (
        "\x1b7\x1b[%d;%dH\x1b]1337;MultipartFile=%s\x07%s\x1b]1337;FileEnd\x07\x1b8"
        % (row + 1, column + 1, arguments, parts)
    ).encode()


BLANKS = (" ", "⠀", "", "\x00")


def row_state(cells, marker, index, column, columns, overlays, tracked):
    """Only a tracked row may use image cells as evidence: the API gives no image ID."""
    images = foreign = 0
    telling = False

    for offset in range(columns):
        text, image = cells[column + offset]

        if image == "ITERM2" and tracked:
            images += 1
            continue

        expected = overlays.glyph(marker, index, offset)

        if not image and expected is not None and (text == expected or (text in BLANKS and expected in BLANKS)):
            telling = telling or text not in BLANKS
        else:
            foreign += 1

    if images == columns:
        return "intact"
    if telling and not foreign:
        return "painted"
    # Matching blanks cannot prove that the box is still here, nor that it is gone.
    if images or telling or not foreign:
        return "covered"
    return "gone"


def damage(placement, contents, overlays):
    """A clean painted row can be repaired even if other rows are still covered."""
    screen = snapshot(contents)
    top, column, columns = placement["top"], placement["column"], placement["columns"]
    states = {
        row_state(
            screen.cells(row, column + columns), placement["marker"], placement["first"] + row - top,
            column, columns, overlays, tracked=True,
        )
        for row in range(max(0, top), min(screen.number_of_lines, top + placement["rows"]))
    }

    if "painted" in states:
        return "painted"
    if states == {"intact"}:
        return "intact"
    if states & {"intact", "covered"}:
        return "covered"
    return "gone"


def signature(placement, contents):
    """What `damage` reads for a placement: when it has not changed, neither has the answer."""
    screen = snapshot(contents)
    end = placement["column"] + placement["columns"]
    rows = range(max(0, placement["top"]), min(screen.number_of_lines, placement["top"] + placement["rows"]))

    return (placement["top"],) + tuple(tuple(screen.cells(row, end)[placement["column"] : end]) for row in rows)


def clean_runs(marker, top, column, first, last, contents, overlays, *, tracked=False, skip=()):
    """Runs of rows with repaint evidence and no foreign cells.

    Do not re-inject already intact rows or draw over rows covered by a menu.
    A new box may use only its exact glyphs, not an unidentified image cell.
    """
    screen = snapshot(contents)
    columns = overlays.loaded[marker][0]
    runs = []
    start = None

    for index in range(first, last + 1):
        cells = screen.cells(top + index, column + columns)
        painted = (
            top + index not in skip
            and row_state(cells, marker, index, column, columns, overlays, tracked) == "painted"
        )

        if painted and start is None:
            start = index
        elif not painted and start is not None:
            runs.append((start, index - 1))
            start = None

    if start is not None:
        runs.append((start, last))

    return runs


# ---------------------------------------------------------------------------


class Watcher:
    """What one look at the screen does. `session` is the API's Session, or a fake.

    `wake(delay)` asks for another look after `delay` seconds.
    """

    def __init__(self, session, overlays, wake):
        self.session = session
        self.overlays = overlays
        self.wake = wake
        self.placements = []  # what this daemon drew and has not seen broken
        self.seen = {}  # box -> when it was first seen where it is
        self.scrolled = None  # lines above the screen at the last look
        self.width = None
        self.drawn_this_look = []  # an inject may not show up in the next read yet
        # When the screen last changed. Claude Code writes each frame as a
        # synchronized update, and what the API reports can lag a frame that is
        # arriving: a draw made then lands where the box was, not where it is.
        # So a box is drawn when the screen is quiet, or has long stood still.
        self.changed_at = 0.0

    def screen_changed(self):
        self.changed_at = time.monotonic()

    def wait_needed(self, now, since):
        """How long to wait before a draw is safe, or 0 when it is safe now."""
        quiet = QUIET_SECONDS - (now - self.changed_at)
        steady = BUSY_STEADY_SECONDS - (now - since)

        return 0 if quiet <= 0 or steady <= 0 else min(quiet, steady)

    async def read(self):
        return Snapshot(await self.session.async_get_screen_contents())

    def drop(self, placement):
        if placement in self.placements:
            self.placements.remove(placement)

    async def look(self):
        screen = await self.read()
        above = screen.number_of_lines_above_screen
        width = self.session.grid_size.width

        # Ordinary output scroll carries images up. A width reflow or a counter
        # reset cannot be mapped this way: rediscover the box from its glyphs.
        if self.scrolled is not None:
            if width != self.width or above < self.scrolled:
                self.placements.clear()
                self.seen.clear()
            elif above != self.scrolled:
                for placement in self.placements:
                    placement["top"] -= above - self.scrolled

        self.scrolled, self.width = above, width
        self.drawn_this_look.clear()
        boxes = list(spans(markers_in(screen, width)))

        # 1. The images already drawn: still whole, painted over in place, covered, or gone.
        # One box that fails (a record half gone, a PNG that will not cut) must not stop the others.
        for placement in list(self.placements):
            try:
                await self.check(placement, screen, boxes, above)
            except Exception as problem:
                debug("error checking %s: %s: %s" % (placement["marker"], type(problem).__name__, problem))

        # 2. Boxes on the screen that show their markers: draw the image.
        now = time.monotonic()

        for box in boxes:
            try:
                await self.show(box, screen, above, width, now)
            except Exception as problem:
                debug("error drawing %s: %s: %s" % (box[0], type(problem).__name__, problem))

        for box in list(self.seen):
            if box not in boxes:
                del self.seen[box]

    async def check(self, placement, screen, boxes, above):
        top = placement["top"] - placement["first"]  # the screen row of the box's row 0
        # A marker names image content, not an instance. Another copy elsewhere
        # does not invalidate this one; inspect the cells at this placement.
        if placement["top"] + placement["rows"] <= 0 or placement["top"] >= screen.number_of_lines:
            self.drop(placement)  # off the mutable screen
            return

        if self.overlays.get(placement["marker"]) is None:
            self.drop(placement)  # its record is gone: nothing to compare the screen with
            return

        mark = signature(placement, screen)

        if mark == placement.get("signature"):
            placement.pop("pending", None)
            return  # its cells are as they were at the last look in which no repair was needed

        state = damage(placement, screen, self.overlays)

        if state in ("intact", "covered"):
            placement.pop("pending", None)
            placement["signature"] = mark
            return

        debug("%s %s at screen row %d" % (state, placement["marker"], placement["top"]))

        if state == "gone":
            self.drop(placement)
            return

        # Like new boxes, stable repairs must be able to draw during a busy turn.
        now = time.monotonic()
        pending = placement.get("pending")
        if pending is None or pending[0] != mark:
            pending = placement["pending"] = (mark, now)

        wait = self.wait_needed(now, pending[1])

        if wait > 0:
            self.wake(wait + 0.01)
            return

        first = max(placement["first"], -top)
        last = min(placement["first"] + placement["rows"] - 1, screen.number_of_lines - 1 - top)
        await self.draw(placement["marker"], top, placement["column"], first, last, screen, tracked=True)

    async def show(self, box, screen, above, width, now):
        marker, column, top, first, last = box
        found = self.overlays.get(marker)

        if found is None:
            return

        columns, rows, _ = found
        if first >= rows or column + columns > width:
            return

        since = self.seen.setdefault(box, now)
        wait = self.wait_needed(now, since)
        # A box at the top of the writable screen may lose its first rows to
        # scrollback before the normal quiet interval expires. Prefer an early
        # attempt after two observations; draw_rows still verifies every cell
        # against a fresh snapshot immediately before injection.
        if top <= 2 and wait > 0:
            wait = min(wait, max(0, SETTLE_SECONDS - (now - since)))
        if wait > 0:
            self.wake(wait + 0.01)
            return

        if top < 0:
            debug("box %s: %d leading rows already outside writable screen" % (marker, min(rows, -top)))

        # Markers locate the box, but exact glyphs determine which rows are safe.
        # Inspect the entire visible box, not just the span between full markers.
        first = max(0, -top)
        last = min(rows - 1, screen.number_of_lines - 1 - top)
        await self.draw(marker, top, column, first, last, screen)

    async def draw(self, marker, top, column, first, last, screen, *, tracked=False):
        columns = self.overlays.loaded[marker][0]
        # A signaled repaint can still show up in step 2's snapshot after
        # step 1 has already repaired it; exclude those rows, not the full run.
        skip = {
            row
            for lo, hi, left, right in self.drawn_this_look
            if left < column + columns and column < right
            for row in range(lo, hi)
        }
        runs = clean_runs(marker, top, column, first, last, screen, self.overlays, tracked=tracked, skip=skip)
        for first_row, last_row in runs:
            if not await self.draw_rows(marker, top, column, first_row, last_row, screen):
                break  # a scroll or repaint invalidated these candidates

    async def draw_rows(self, marker, top, column, first, last, screen):
        columns, rows, _ = self.overlays.loaded[marker]
        start, end = top + first, top + last + 1
        data = self.overlays.rows(marker, first, last)

        if data is None:
            return True

        encoded = self.encode(start, column, columns, end - start, data)
        if len(encoded) > MAX_INJECT_BYTES and first < last:
            middle = (first + last) // 2
            if not await self.draw_rows(marker, top, column, first, middle, screen):
                return False
            return await self.draw_rows(marker, top, column, middle + 1, last, screen)

        placement = {"marker": marker, "first": first, "top": start, "column": column,
                     "rows": end - start, "columns": columns}
        # Cropping can be slow. Revalidate each run independently after
        # cropping it; injecting the preceding run may have taken time too.
        fresh = await self.read()
        if (fresh.number_of_lines_above_screen != screen.number_of_lines_above_screen
                or fresh.number_of_lines != screen.number_of_lines
                or self.session.grid_size.width != self.width
                or column + columns > self.width
                or signature(placement, fresh) != signature(placement, screen)):
            self.wake(0)
            return False

        debug("draw %s rows %d-%d of %d at screen row %d, %d bytes" % (marker, first, last, rows, start, len(data)))
        await self.session.async_inject(encoded)
        self.drawn_this_look.append((start, end, column, column + columns))

        # Only replace bookkeeping for the successful rows of this instance.
        # Siblings may be intact or covered by a menu, and must remain tracked.
        for old in list(self.placements):
            if old["marker"] != marker or old["column"] != column or old["top"] - old["first"] != top:
                continue

            old_first, old_end = old["first"], old["first"] + old["rows"]
            if old_end <= first or last < old_first:
                continue

            self.drop(old)
            for lo, hi in ((old_first, first), (last + 1, old_end)):
                if lo < hi:
                    self.placements.append({"marker": marker, "first": lo, "top": top + lo,
                                            "column": column, "rows": hi - lo, "columns": columns})

        self.placements.append(placement)
        return True

    def encode(self, row, column, columns, rows, data):
        """The bytes that draw one image: a terminal other than iTerm2 may need others."""
        return sequence(row, column, columns, rows, data)


async def watch(connection, session_id, parent):
    import iterm2

    app = await iterm2.async_get_app(connection)
    session = app.get_session_by_id(session_id)

    if session is None:
        emit({"ok": False, "error": "iTerm2 has no session %s" % session_id})
        return

    changed = asyncio.Event()
    loop = asyncio.get_running_loop()

    def wake(delay=0):
        if delay > 0:
            loop.call_later(delay, changed.set)
        else:
            changed.set()

    watcher = Watcher(session, Overlays(), wake)

    async def stream():
        async with session.get_screen_streamer(want_contents=False) as streamer:
            while True:
                await streamer.async_get()
                watcher.screen_changed()
                changed.set()

    async def heartbeat():
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            changed.set()

    async def orphaned():
        # The mod's session is gone: so is the reason to run.
        while os.getppid() == parent:
            await asyncio.sleep(2)

    emit({"ok": True, "ready": True})
    tasks = [asyncio.ensure_future(job()) for job in (stream, heartbeat)]
    ending = asyncio.ensure_future(orphaned())
    changed.set()
    last_look = 0.0

    while not ending.done() and not tasks[0].done():
        waiting = asyncio.ensure_future(changed.wait())
        await asyncio.wait([waiting, ending, tasks[0]], return_when=asyncio.FIRST_COMPLETED)

        if not changed.is_set():
            waiting.cancel()
            continue

        # At most ten looks a second: the changes that come meanwhile are one look.
        pause = last_look + LOOK_INTERVAL - time.monotonic()

        if pause > 0:
            await asyncio.sleep(pause)

        changed.clear()
        await asyncio.sleep(SETTLE_SECONDS)
        last_look = time.monotonic()

        try:
            await asyncio.wait_for(watcher.look(), LOOK_SECONDS)
        except asyncio.TimeoutError:
            debug("a look took more than %d s: given up" % LOOK_SECONDS)
        except Exception as problem:  # one bad frame must not end the overlay
            debug("error %s: %s" % (type(problem).__name__, problem))

    for task in tasks:
        task.cancel()

    # The screen stream failed (iTerm2 quit, the API was turned off): say why,
    # for the mod's message, rather than end with no reason.
    if tasks[0].done() and not tasks[0].cancelled() and tasks[0].exception() is not None:
        problem = tasks[0].exception()
        emit({"ok": False, "error": "the iTerm2 screen stream stopped: %s: %s" % (type(problem).__name__, problem)})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--session", required=True, help="ITERM_SESSION_ID, or the id after its colon")
    arguments = parser.parse_args()
    session_id = arguments.session.split(":")[-1]

    # The parent, read before the connection: if it is gone already (the
    # process is init's), nothing would ever end this daemon.
    parent = os.getppid()

    if parent == 1:
        emit({"ok": False, "error": "the process that started the overlay has exited"})
        sys.exit(1)

    try:
        import iterm2
    except ImportError:
        # Name the Python: an upgrade (Homebrew moving python3 to a new minor
        # version) leaves the module behind in the old one.
        emit(
            {
                "ok": False,
                "error": "the iterm2 Python module is not installed for Python %d.%d (%s): run `%s -m pip install iterm2`"
                % (sys.version_info[0], sys.version_info[1], sys.executable, sys.executable),
            }
        )
        sys.exit(2)

    try:
        iterm2.run_until_complete(lambda connection: watch(connection, session_id, parent), retry=False)
    except Exception as problem:
        emit(
            {
                "ok": False,
                "error": "cannot reach the iTerm2 Python API (Settings > General > Magic > Enable Python API): %s"
                % problem,
            }
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
