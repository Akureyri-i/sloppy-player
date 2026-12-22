"""Toolkit-free note data for the score views: MIDI-derived, not audio.

VisualScore keeps notes sorted by start with a max-end interval tree, so a
time window (including long notes that began earlier) is found quickly.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
import math

from .model import TUNING


@dataclass(frozen=True)
class VisualNote:
    start: float
    end: float
    pitch: int
    velocity: int
    lane: int = 0
    fret: int | None = None
    cut: float | None = None     # Snowday: where a note cut short by its string would have ended


@dataclass(frozen=True)
class VisualCross:
    """An X of a guitar tab: a muted string struck as a rhythm."""
    start: float
    pitch: int
    string: int
    played: bool = True


def open_string(song, x):
    """The string an X (Song.x_notes) is on: the tab's, else the nearest open string."""
    return song.tab[x.id][0] if x.id in song.tab else min(range(6), key=lambda s: abs(TUNING[s]-x.pitch))


def crosses(song, speed, sources=None, slaps=None):
    """The X's of the song's tracks. slaps: the times the game plays (Arrangement.slaps);
    None: all of them, as in the score itself."""
    played = None if slaps is None else set(slaps)
    out = []
    for n in song.x_notes:
        if sources is None or n.source in sources:
            out.append(VisualCross(n.start/speed, n.pitch, open_string(song, n), played is None or n.start/speed in played))
    return sorted(out, key=lambda c: (c.start, c.pitch))


class VisualScore:
    def __init__(self, notes=(), duration=0., crosses=()):
        self.crosses = list(crosses)
        self.notes = sorted(notes, key=lambda n:n.start)
        self.duration = max(float(duration), max((n.end for n in self.notes),default=0.))
        self.starts = [n.start for n in self.notes]
        self.low = min((n.pitch for n in self.notes),default=41)
        self.high = max((n.pitch for n in self.notes),default=84)
        # Max-end interval tree: long sustained notes must not be missed by seek.
        self._size = 1 << max(0,(len(self.notes)-1).bit_length())
        self._ends = [0.] * (2*self._size)
        for i,n in enumerate(self.notes):self._ends[self._size+i]=n.end
        for i in range(self._size-1,0,-1):self._ends[i]=max(self._ends[2*i],self._ends[2*i+1])

    @classmethod
    def from_song(cls, song, speed=1., selected=None, sources=None):
        lanes={s.id:i for i,s in enumerate(song.sources)}
        return cls((VisualNote(n.start/speed,n.end/speed,n.pitch,n.velocity,lanes.get(n.source,0))
                    for n in (song.notes if selected is None else selected)),song.duration/speed,
                   crosses(song,speed,sources))

    @classmethod
    def from_arrangement(cls, arrangement):
        x=crosses(arrangement.song,arrangement.config.speed,arrangement.config.sources,arrangement.slaps)
        if arrangement.config.game_profile.one_note_per_string:
            return cls._one_note_per_string(arrangement,x)
        # Match reference_events: same string/pitch retriggers cut the old envelope.
        result=[];next_pitch={}
        duration=arrangement.duration
        for strike in reversed(arrangement.strikes):
            for finger in reversed(strike.notes):
                key=(finger.string,finger.voice.pitch)
                end=min(duration,strike.time+min(finger.voice.note.duration/arrangement.config.speed,3.))
                end=min(end,next_pitch.get(key,end))
                result.append(VisualNote(strike.time,max(end,strike.time+.001),finger.voice.pitch,
                                         finger.voice.note.velocity,finger.string,finger.fret))
                next_pitch[key]=strike.time
        return cls(result,duration,x)

    @classmethod
    def _one_note_per_string(cls, arrangement, x):
        """Snowday: a note sounds until its own end or the sample's, unless the next
        note on its string stops it first (counted as in engine.cut_notes)."""
        config, duration = arrangement.config, arrangement.duration
        length = config.game_profile.sound_length
        result, following = [], {}
        for strike in reversed(arrangement.strikes):
            for finger in reversed(strike.notes):
                note = finger.voice.note
                wanted = min(duration, note.end/config.speed, strike.time+length)
                end = min(wanted, following.get(finger.string, wanted))
                result.append(VisualNote(strike.time, max(end, strike.time+.001), finger.voice.pitch, note.velocity,
                                         finger.string, finger.fret, wanted if end < wanted-.05 else None))
                following[finger.string] = strike.time
        return cls(result, duration, x)

    def between(self, left, right):
        """Notes overlapping [left,right), including notes starting before left."""
        limit=bisect_left(self.starts,right)
        result=[]
        def visit(node,lo,hi):
            if lo>=limit or self._ends[node]<=left:return
            if hi-lo==1:
                if lo<len(self.notes):result.append(self.notes[lo])
                return
            mid=(lo+hi)//2
            visit(2*node,lo,mid);visit(2*node+1,mid,hi)
        if limit:visit(1,0,self._size)
        return result

    def spectrum(self, position):
        energy=[0.] * 128
        for n in self.between(position,position+1e-8):
            if n.start<=position<n.end:energy[n.pitch]+=n.velocity*n.velocity
        return [math.sqrt(v) for v in energy]

    def envelope(self, bins):
        result=[0]*bins
        if self.duration<=0:return result
        for n in self.notes:
            i=min(bins-1,max(0,int(n.start/self.duration*bins)))
            result[i]=max(result[i],n.velocity)
        return result


def fret_positions(arrangement):
    """Snowday: [(time, fret)] each time the strings move to another fret, from fret 0
    (where the player puts them before the first note). A chord on several frets moves
    within one instant; only where it ends is kept."""
    moves = [(0., 0)]
    if arrangement is None:
        return moves
    for strike in arrangement.strikes:
        for finger in strike.notes:
            if len(moves) > 1 and moves[-1][0] == strike.time:
                moves[-1] = (strike.time, finger.fret)
                if moves[-1][1] == moves[-2][1]:
                    moves.pop()
            elif finger.fret != moves[-1][1]:
                moves.append((strike.time, finger.fret))
    return moves


def song_steps(arrangement):
    """Snowday 曲谱模式, in playing order: [(time, fingering low E first, its name, which step
    of the piece's own song)]; None when the arrangement is not played as one (snowsong)."""
    plan = getattr(arrangement, 'song_plan', None)
    if plan is None or not plan.fits:
        return None
    steps = []
    for strike in arrangement.strikes:
        step = strike.notes[0].step
        if not steps or steps[-1][3] != step:
            shape = plan.sequence[step]
            steps.append((strike.time, plan.fingerings[shape], plan.names[shape], step))
    return steps
