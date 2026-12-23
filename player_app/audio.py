"""Audio engine (pygame.mixer) with queue, shuffle and repeat."""
import os
import random

from PyQt5.QtCore import QObject, QTimer, pyqtSignal as Signal


class Player(QObject):
    track_changed = Signal(object)     # dict of the current track (or {})
    state_changed = Signal(bool)      # playing?
    position = Signal(int, int)       # current ms, total ms
    queue_changed = Signal()
    error = Signal(str)

    def __init__(self, volume=70):
        super().__init__()
        self.queue = []         # tracks
        self.order = []        # indices into self.queue, in playback order
        self.pos = -1          # position within self.order
        self.shuffle = False
        self.repeat = 0       # 0 = off, 1 = all, 2 = one
        self.playing = False
        self.paused = False
        self.current = {}
        self._off = 0          # offset (ms) after seeking
        self._pygame = None
        self._volume = volume
        self._ok = False
        self._failures = 0
        self._init_mixer()
        # the timer only runs while playing (saves CPU on an old computer)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        self.state_changed.connect(self._adjust_timer)

    def _adjust_timer(self, playing):
        if playing and not self.timer.isActive():
            self.timer.start()
        elif not playing and self.timer.isActive():
            self.timer.stop()
            self.position.emit(self.position_ms(), self.duration_ms())

    def _init_mixer(self):
        try:
            import pygame
            pygame.mixer.init()
            self._pygame = pygame
            self._ok = True
            self.set_volume(self._volume)
        except Exception as e:
            self._ok = False
            self._init_error = str(e)

    @property
    def music(self):
        return self._pygame.mixer.music if self._ok else None

    # ------------------------------------------------------------ queue
    def _reorder(self, keep_current=True):
        n = len(self.queue)
        current_idx = self.order[self.pos] if (keep_current and 0 <= self.pos < len(self.order)) else None
        order = list(range(n))
        if self.shuffle:
            random.shuffle(order)
            if current_idx is not None and current_idx in order:
                order.remove(current_idx)
                order.insert(0, current_idx)
        self.order = order
        self.pos = order.index(current_idx) if current_idx is not None and current_idx in order else (0 if order else -1)

    def play_list(self, tracks, home=0):
        if not tracks:
            return
        self.queue = list(tracks)
        n = len(self.queue)
        order = list(range(n))
        if self.shuffle:
            random.shuffle(order)
            if home in order:
                order.remove(home)
            order.insert(0, home)
            self.order, self.pos = order, 0
        else:
            self.order, self.pos = order, home
        self.queue_changed.emit()
        self._play_pos()

    def play_next(self, track):
        if not self.queue:
            self.play_list([track])
            return
        self.queue.append(track)
        new_item = len(self.queue) - 1
        self.order.insert(self.pos + 1, new_item)
        self.queue_changed.emit()

    def add_to_queue(self, track):
        if not self.queue:
            self.play_list([track])
            return
        self.queue.append(track)
        self.order.append(len(self.queue) - 1)
        self.queue_changed.emit()

    def skip_to(self, pos):
        if 0 <= pos < len(self.order):
            self.pos = pos
            self._play_pos()

    def restore(self, tracks, pos, ms):
        """Loads the previous queue and leaves the current track PAUSED at the saved position."""
        if not self._ok or not tracks or not (0 <= pos < len(tracks)):
            return False
        f = tracks[pos]
        if not os.path.exists(f["path"]):
            return False
        self.queue = list(tracks)
        self.order = list(range(len(tracks)))
        self.pos = pos
        try:
            self.music.load(f["path"])
            ms = max(0, min(int(ms), max(0, int((f.get("dur") or 0) * 1000) - 1000)))
            try:
                self.music.play(start=ms / 1000.0)
                self._off = ms
            except Exception:
                self.music.play()
                ms = self._off = 0
            self.music.pause()
        except Exception:
            return False
        self.current = f
        self.playing, self.paused = False, True
        self._failures = 0
        self.queue_changed.emit()
        self.track_changed.emit(f)
        self.state_changed.emit(False)
        self.position.emit(ms, self.duration_ms())
        return True

    def move_item(self, from_idx, to_idx):
        """Moves a queue item (positions within the playback order). The playing track keeps playing."""
        n = len(self.order)
        if not (0 <= from_idx < n and 0 <= to_idx < n) or from_idx == to_idx:
            return
        current = self.order[self.pos] if 0 <= self.pos < n else None
        self.order.insert(to_idx, self.order.pop(from_idx))
        if current is not None:
            self.pos = self.order.index(current)

    def tracks_in_order(self):
        return [self.queue[i] for i in self.order]

    # ------------------------------------------------------------ control
    def _play_pos(self):
        if not self._ok:
            self.error.emit("No audio output: %s" % getattr(self, "_init_error", ""))
            return
        if not (0 <= self.pos < len(self.order)):
            return
        f = self.queue[self.order[self.pos]]
        if not os.path.exists(f["path"]):
            self.error.emit("File not found: %s" % f["path"])
            self._fail_and_skip()
            return
        try:
            self.music.load(f["path"])
            self.music.play()
        except Exception as e:
            self.error.emit("Could not play '%s': %s" % (f.get("title", ""), e))
            self._fail_and_skip()
            return
        self._failures = 0
        self._off = 0
        self.current = f
        self.playing, self.paused = True, False
        self.track_changed.emit(f)
        self.state_changed.emit(True)
        self.queue_changed.emit()

    def _fail_and_skip(self):
        self._failures += 1
        if self._failures >= max(1, len(self.queue)):
            self._failures = 0
            self.playing = self.paused = False
            self.state_changed.emit(False)
            return
        self._advance(auto=True)

    def toggle(self):
        if not self._ok or not self.current:
            return
        if self.paused:
            self.music.unpause()
            self.paused = False
            self.playing = True
        elif self.playing:
            self.music.pause()
            self.paused = True
            self.playing = False
        else:  # finished: start over
            self._play_pos()
            return
        self.state_changed.emit(self.playing)

    def stop(self):
        if self._ok:
            self.music.stop()
        self.playing = self.paused = False
        self.state_changed.emit(False)

    def _advance(self, auto=False):
        if not self.order:
            return
        if auto and self.repeat == 2:
            self._play_pos()
            return
        if self.pos + 1 < len(self.order):
            self.pos += 1
            self._play_pos()
            return
        # end of queue
        if self.repeat == 1 or not auto:
            if self.shuffle:
                self._reorder(keep_current=False)
            self.pos = 0
            self._play_pos()
        else:
            self.playing = self.paused = False
            self.state_changed.emit(False)

    def next_track(self):
        self._advance(auto=False)

    def previous(self):
        if not self.order:
            return
        if self.position_ms() > 3000 or self.pos <= 0:
            if self.pos <= 0 and self.repeat == 1 and self.position_ms() <= 3000:
                self.pos = len(self.order) - 1
            self._play_pos()
        else:
            self.pos -= 1
            self._play_pos()

    def set_shuffle(self, v):
        self.shuffle = bool(v)
        if self.queue:
            self._reorder(keep_current=True)
            self.queue_changed.emit()

    def set_repeat(self, v):
        self.repeat = v % 3

    def set_volume(self, v):
        self._volume = max(0, min(100, int(v)))
        if self._ok:
            self.music.set_volume(self._volume / 100.0)

    # ------------------------------------------------------------ position
    def position_ms(self):
        if not self._ok or not self.current:
            return 0
        return max(0, self._off + max(0, self.music.get_pos()))

    def duration_ms(self):
        return int((self.current.get("dur") or 0) * 1000)

    def seek(self, ms):
        if not self._ok or not self.current:
            return
        ms = max(0, min(ms, max(0, self.duration_ms() - 300)))
        try:
            gp = self.music.get_pos()
            self.music.set_pos(ms / 1000.0)
            self._off = ms - max(0, gp)
            self.position.emit(self.position_ms(), self.duration_ms())
        except Exception:
            # some formats do not allow seeking: restart and try again
            try:
                self.music.play(start=ms / 1000.0)
                self._off = ms - max(0, self.music.get_pos())
            except Exception as e:
                self.error.emit("Could not seek: %s" % e)

    def _tick(self):
        if not self._ok or not self.current:
            return
        if self.playing and not self.paused and not self.music.get_busy():
            self.playing = False
            self.state_changed.emit(False)
            self._advance(auto=True)
            return
        self.position.emit(self.position_ms(), self.duration_ms())
