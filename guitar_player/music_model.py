"""The music model: M2BERT's encoder, shortened (models/m2bert/MODEL_CARD.md), run by ONNX Runtime.

It reads a score through a quantized view of its notes (encode_notes) and gives every note
features that hold its context, NOT calibrated voice probabilities; those come from the two
small networks trained on them (voice_edges.py, roles.py). reading.py puts them together.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import functools
import hashlib
import io
import math
import os
from pathlib import Path
import pickle
import threading

import numpy as np

from .i18n import tr
from .jobs import checkpoint

MODEL_DIR = Path(__file__).resolve().parents[1]/'models'/'m2bert'
MODEL_FILES = ('CP.pkl', 'encoder.onnx', 'voice_edges.onnx', 'voice_edges.json', 'voice_roles.onnx', 'voice_roles.json')
_loading = threading.Lock()
_encoder = None


class ModelUnavailable(RuntimeError):
    pass


@functools.cache
def model_digest():
    """Stands for the model files: with other ones every score is read again."""
    digest = hashlib.sha256()
    for name in MODEL_FILES:
        try:
            digest.update((MODEL_DIR/name).read_bytes())
        except OSError as exc:
            raise ModelUnavailable(tr('error.model.missing', file=name)) from exc
    return digest.hexdigest()


class _DataOnlyUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        raise ValueError(f'{module}.{name} in the vocabulary')


@functools.cache
def vocabulary():
    # The official dictionary contains only nested dicts, strings and integers.
    return _DataOnlyUnpickler(io.BytesIO((MODEL_DIR/'CP.pkl').read_bytes())).load()[0]


@dataclass
class EncodedNotes:
    ids: np.ndarray
    tokens: np.ndarray
    bars: np.ndarray
    positions: np.ndarray
    clipped: np.ndarray


def encode_notes(song, notes, vocab=None):
    """Quantize a *view* of every note; never delete, merge or mutate originals.

    Positions use the nearest of the official 16 onset bins, durations the
    nearest 1/8-quarter bin. Each meter region starts a new bar at its change.
    A partial final bar is retained once (upstream can duplicate it at changes).
    """
    vocab = vocabulary() if vocab is None else vocab
    ordered = sorted(notes, key=lambda n:(n.tick,n.pitch,n.id))
    meters = {0:(4,4)}
    meters.update({int(t):(int(a),int(b)) for t,a,b in song.meters})
    ticks = sorted(meters)
    widths = [song.ticks_per_beat*4*meters[t][0]/meters[t][1] for t in ticks]
    starts = [0]
    for i in range(1,len(ticks)):
        starts.append(starts[-1]+math.ceil((ticks[i]-ticks[i-1])/widths[i-1]))
    ids=[]; tokens=[]; bars=[]; positions=[]; durations=[]; clipped=[]
    previous_bar=None
    for n in ordered:
        checkpoint()
        region=bisect_right(ticks,n.tick)-1
        width=widths[region]
        local=(n.tick-ticks[region])/width
        bar=starts[region]+math.floor(local+1e-10)
        phase=max(0.,local-math.floor(local+1e-10))
        pitch=min(107,max(22,n.pitch));durations.append(max(1,n.end_tick-n.tick)*4/width)
        tokens.append([vocab['Bar']['Bar New' if bar!=previous_bar else 'Bar Continue'],0,vocab['Pitch'][f'Pitch {pitch}'],0])
        ids.append(n.id);bars.append(bar);positions.append(phase)
        clipped.append(pitch!=n.pitch);previous_bar=bar
    # argmin gives the lower index on an exact tie, as upstream does.
    nearest=lambda bins,values:np.abs(bins-np.asarray(values,np.float64).reshape(-1,1)).argmin(1)
    for token,pos,dur in zip(tokens,nearest(np.arange(16)/16,positions),nearest(np.arange(1,65)/8,durations)):
        token[1]=vocab['Position'][f'Position {pos+1}/16'];token[3]=vocab['Duration'][f'Duration {dur}']
    return EncodedNotes(np.asarray(ids,dtype=np.int64),
        np.asarray(tokens,dtype=np.int64).reshape(-1,4),np.asarray(bars,dtype=np.int64),
        np.asarray(positions,dtype=np.float32),np.asarray(clipped,dtype=bool))


def window_starts(count, length=1024, overlap=256):
    if not 0<=overlap<length:raise ValueError('invalid overlap')
    starts=[];start=0
    while start<count:
        starts.append(start)
        if start+length>=count:break
        start+=length-overlap
    return starts


def onnx_session(path):
    """ONNX Runtime on the CPU. The number of threads does not change the output: the same input
    gives the same bytes on every run, which the caches rely on."""
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(8, os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')      # idle threads leave the processor to the game
    # The 4-bit weights become floats when they are loaded. ONNX Runtime's integer kernels would
    # give slightly different features on different processors.
    options.add_session_config_entry('session.disable_quant_qdq', '1')
    return ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])


def encoder():
    """The encoder, loaded once. A request cancelled meanwhile leaves it for the next one."""
    global _encoder
    checkpoint(tr('progress.model'))
    with _loading:
        if _encoder is None:
            model_digest()               # every file is there
            try:
                _encoder = onnx_session(MODEL_DIR/'encoder.onnx')
            except Exception as exc:     # ONNX Runtime does not run on this computer
                raise ModelUnavailable(str(exc)) from exc
    checkpoint()
    return _encoder


def preload():
    """Load the encoder ahead of the first song (from a background thread). A failure is
    reported when a song is arranged."""
    try:
        encoder()
    except ModelUnavailable:
        pass


def extract(run, encoded, length=1024, overlap=256):
    """Features of every note, [notes, 768]: run(ids) on overlapping windows, each window's edges
    weighted down."""
    count = len(encoded.ids)
    total, weight = np.zeros((count, 768), np.float32), np.zeros(count, np.float32)
    starts = window_starts(count, length, overlap)
    for number, start in enumerate(starts, 1):
        checkpoint(tr('progress.context', done=number, total=len(starts)))
        end = min(count, start+length)
        result = run(encoded.tokens[start:end][None])
        # Downweight each window's less-contextual edges; keep every note.
        j = np.arange(end-start)
        w = np.minimum(np.minimum(j+1, end-start-j), max(1, overlap//2)).astype(np.float32)
        total[start:end] += result*w[:, None]
        weight[start:end] += w
    checkpoint()
    return total/weight[:, None] if count else total


def features(song, notes):
    """(encoded notes, [notes, 768] features in their order)."""
    encoded, session = encode_notes(song, notes), encoder()
    return encoded, extract(lambda ids: session.run(None, {'ids': ids})[0][0], encoded)
