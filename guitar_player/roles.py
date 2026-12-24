"""Voice roles for 吉他化: melody / secondary melody (bridge) / accompaniment per note.

A small head over frozen M2BERT features, trained on POP909's MELODY / BRIDGE /
PIANO tracks (tools/train_role_head.py). Without the model, a rule gives the
same output: the top note of the highest track's onset groups is melody.
"""
from __future__ import annotations

from functools import lru_cache
import json
import math

import numpy as np

from .music_model import MODEL_DIR, onnx_session

ROLES = ('melody', 'bridge', 'accompaniment')
GROUP_TOLERANCE = .03       # s: notes starting this close form one onset group
GEOMETRY = 14


def onset_groups(notes):
    """Indices of notes (sorted by start) grouped by near-equal start."""
    order = sorted(range(len(notes)), key=lambda i: (notes[i].start, -notes[i].pitch))
    groups, current = [], []
    for i in order:
        if current and notes[i].start-notes[current[0]].start > GROUP_TOLERANCE:
            groups.append(current)
            current = []
        current.append(i)
    if current:
        groups.append(current)
    return groups


def geometric_features(notes):
    """Per-note context that does not depend on tracks, velocities or names."""
    n = len(notes)
    out = np.zeros((n, GEOMETRY), np.float32)
    starts = np.array([x.start for x in notes])
    pitches = np.array([x.pitch for x in notes], np.float32)
    tpb = next((x.tick/x.beat for x in notes if x.beat > 0 and x.tick > 0), 480.)
    for group in onset_groups(notes):
        ranked = sorted(group, key=lambda i: -notes[i].pitch)
        size = len(group)
        mean = sum(notes[i].pitch for i in group)/size
        for rank, i in enumerate(ranked):
            x = notes[i]
            beats = max(.01, (x.end_tick-x.tick)/tpb)
            out[i, :8] = [(x.pitch-60)/24, rank/max(1, size-1), (size-1-rank)/max(1, size-1), min(size, 8)/8,
                          float(rank == 0), float(rank == size-1), math.log2(min(8, beats))/3, (x.pitch-mean)/12]
            out[i, 8] = (x.beat % 1)
            out[i, 9] = float(x.beat % 1 < .02)
    # Local context: the note against everything that starts within .6 s of it.
    order = np.argsort(starts, kind='stable')
    sorted_starts, by_start = starts[order], pitches[order].tolist()
    middle, top, count = np.zeros(n, np.float32), np.zeros(n, np.float32), np.zeros(n)
    for i, (a, b) in enumerate(zip(np.searchsorted(sorted_starts, starts-.6), np.searchsorted(sorted_starts, starts+.6))):
        near = sorted(by_start[a:b])
        middle[i], top[i], count[i] = (near[(b-a-1)//2]+near[(b-a)//2])/2, near[-1], b-a
    out[:, 10], out[:, 11], out[:, 12] = (pitches-middle)/12, (pitches-top)/12, pitches >= top
    out[:, 13] = np.minimum(count, 24)/24
    return out


@lru_cache(maxsize=None)
def role_session():
    """The head, with the temperature its scores were calibrated with."""
    return (onnx_session(MODEL_DIR/'voice_roles.onnx'),
            json.loads((MODEL_DIR/'voice_roles.json').read_text(encoding='utf8'))['temperature'])


def predict_roles(notes, features):
    """[len(notes), 3] probabilities (ROLES order); notes in onset order, row-aligned with features."""
    session, temperature = role_session()
    logits = session.run(None, {'features': features[None], 'geometry': geometric_features(notes)[None]})[0][0]/temperature
    e = np.exp(logits-logits.max(axis=-1, keepdims=True))
    return e/e.sum(axis=-1, keepdims=True)


def rule_roles(notes, preferred=None):
    """Without the model (or with a melody track chosen in the settings): in each onset group
    the top note of that track (default: the highest-sounding one) is melody."""
    by_source = {}
    for x in notes:
        by_source.setdefault(x.source, []).append(x.pitch)
    upper = preferred if preferred in by_source else max(by_source, key=lambda s: np.mean(by_source[s]))
    out = np.tile(np.array([0., 0., 1.], np.float32), (len(notes), 1))
    for group in onset_groups(notes):
        top = [i for i in group if notes[i].source == upper] or group
        best = max(top, key=lambda i: notes[i].pitch)
        out[best] = [1., 0., 0.]
    return out
