"""Candidate voice links and a supervised head over frozen M2BERT features (trained by
tools/train_voice_edges.py)."""
from __future__ import annotations

from functools import lru_cache
import json
import math

import numpy as np

from .i18n import tr
from .music_model import MODEL_DIR, onnx_session
from .jobs import checkpoint


def candidate_pairs(notes, max_groups=6, max_beats=4., max_candidates=24):
    """Indices into onset-sorted notes; source/track labels never gate edges."""
    pairs=[]
    for i,a in enumerate(notes):
        checkpoint()
        candidates=[];groups=0;last=None
        for j in range(i+1,len(notes)):
            b=notes[j];gap=b.beat-a.beat
            if gap>max_beats+1e-8:break
            if b.start-a.start<=.002:continue
            if last is None or abs(b.start-last)>.002:
                groups+=1;last=b.start
            if groups>max_groups:break
            if abs(b.pitch-a.pitch)<=24:
                candidates.append((gap*.4+abs(b.pitch-a.pitch)/12,j))
        pairs.extend((i,j) for _,j in sorted(candidates)[:max_candidates])
    return np.asarray(pairs,dtype=np.int64).reshape(-1,2)


def geometric_features(notes,pairs):
    if not len(pairs):return np.zeros((0,16),np.float32)
    tpb=next((n.tick/n.beat for n in notes if n.beat>0 and n.tick>0),480.)
    beat=np.array([n.beat for n in notes],np.float64);pitch=np.array([n.pitch for n in notes])
    # Durations in quarter beats, preserving tempo-independent score context.
    length=np.array([max(.01,(n.end_tick-n.tick)/tpb) for n in notes])
    circle=np.array([(math.sin(p*math.tau/12),math.cos(p*math.tau/12)) for p in range(128)])[pitch]
    a,b=pairs[:,0],pairs[:,1];db=beat[b]-beat[a];delta=pitch[b]-pitch[a]
    return np.column_stack([delta/12,np.abs(delta)/12,db/4,
        np.minimum(4,length[a])/4,np.minimum(4,length[b])/4,np.clip(db-length[a],-4,4)/4,delta==0,
        (pitch[a]-60)/24,(pitch[b]-60)/24,circle[a],circle[b],
        np.abs(db-np.round(db))<.02,beat[b]%1<.02,np.minimum(8,b-a)/8]).astype(np.float32)


def geometric_probabilities(features):
    if not len(features):return np.zeros(0,np.float32)
    # Explicit heuristic baseline; these are scores, not empirically calibrated probabilities.
    logits=2.2-2*features[:,1]-2*features[:,2]-3*np.abs(features[:,5])+.4*features[:,6]
    return 1/(1+np.exp(-logits))


@lru_cache(maxsize=None)
def edge_session():
    """The head, with the temperature its scores were calibrated with."""
    return (onnx_session(MODEL_DIR/'voice_edges.onnx'),
            json.loads((MODEL_DIR/'voice_edges.json').read_text(encoding='utf8'))['temperature'])


def predict_edges(notes,features):
    """The candidate links between notes, and how likely each joins two notes of one voice."""
    checkpoint(tr('progress.edges'))
    pairs=candidate_pairs(notes);geometry=geometric_features(notes,pairs)
    session,temperature=edge_session()
    logits=[session.run(None,{'left':features[p[:,0]],'right':features[p[:,1]],'geometry':g})[0]
            for p,g in ((pairs[k:k+4096],geometry[k:k+4096]) for k in range(0,len(pairs),4096))]
    return pairs,1/(1+np.exp(-np.concatenate(logits or [np.zeros(0,np.float32)])/temperature))
