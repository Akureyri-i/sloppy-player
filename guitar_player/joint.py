"""Joint voice-link / octave optimization with vertical and motif constraints.

The search itself is in kernel.cpp (place_octaves): overlapping windows of neighbouring
onsets, in each of which whole voices move to other octaves as long as the window as a
whole costs less, the links between notes chosen anew each time. A piece of up to 40 notes
is searched as a whole as well. A good local solution, not a claim of global optimality.
No note deletion or guessed melody labels exist here.
"""
from __future__ import annotations

from collections import OrderedDict, defaultdict
import ctypes
from dataclasses import dataclass, replace
import math
import time
import threading

import numpy as np

from . import native
from .arrange import group_notes
from .i18n import tr
from .music_model import ModelUnavailable
from .native import ints, reals, starts
from .reading import read_score
from .voice_edges import candidate_pairs, geometric_features, geometric_probabilities
from .jobs import checkpoint


@dataclass
class Structure:
    notes: list
    groups: list[list[int]]
    pairs: np.ndarray
    scores: np.ndarray
    boundaries: np.ndarray
    motifs: list[tuple[int,int]]
    metadata: dict


def repeated_motifs(notes,groups):
    """Align repeated four-onset patterns, including uniformly transposed ones.

    Use original pitch intervals and score rhythm, not the already folded result.
    Constant ostinato chords are excluded; links are soft, never forced equality.
    """
    seen={};links=set()
    for start in range(max(0,len(groups)-3)):
        checkpoint()
        selected=groups[start:start+4]
        first=notes[selected[0][0]]
        if notes[selected[-1][0]].beat-first.beat<.5:continue
        pitches={notes[i].pitch for group in selected for i in group}
        if len(pitches)<3:continue
        signature=tuple((round((notes[group[0]].beat-first.beat)*8),
            tuple(notes[i].pitch-first.pitch for i in group)) for group in selected)
        if signature in seen:
            old=seen[signature]
            if old+4<=start:
                for a,b in zip(groups[old:old+4],selected):
                    links.update(zip(a,b))
        else:seen[signature]=start
    return sorted(links)


_structures=OrderedDict()
_structures_lock=threading.Lock()


def analyze_structure(song,notes,backend='model'):
    """Speed-independent analysis, kept in memory for the last few songs.

    Changing speed, simplification or key timing reuses it; only a different
    song, track selection or engine computes it again.
    """
    key=(id(song),tuple(sorted(n.id for n in notes)),backend)
    with _structures_lock:
        entry=_structures.get(key)
        if entry is not None and entry[0] is song:
            _structures.move_to_end(key)
            structure=entry[1]
            return replace(structure,metadata={**structure.metadata,'structure_reused':True})
    structure=_analyze_structure(song,notes,backend)
    with _structures_lock:
        # Holding the song object keeps id(song) from being reused while cached.
        _structures[key]=(song,structure)
        while len(_structures)>4:_structures.popitem(last=False)
    return structure


def _analyze_structure(song,notes,backend='model'):
    checkpoint(tr('progress.structure'))
    started=time.perf_counter();metadata={'requested_backend':backend}
    ns=sorted(notes,key=lambda n:(n.start,n.pitch,n.id))
    if backend=='model' and ns:
        try:
            reading=read_score(song,ns)
            index={n.id:n for n in ns};ns=[index[i] for i in reading.ids.tolist()];pairs=reading.pairs
            geometry=geometric_probabilities(geometric_features(ns,pairs))
            # Held-out calibration is on Bach, not this user's MIDI domain.
            # Blend with local timing/pitch evidence instead of trusting it fully.
            reliability=np.where(reading.clipped,.0,.65)
            mixing=np.minimum(reliability[pairs[:,0]],reliability[pairs[:,1]])
            scores=reading.links*mixing+geometry*(1-mixing)
            metadata.update(model_used=True,backend='m2bert',model_weight=.65,clipped_analysis_notes=int(reading.clipped.sum()),
                score_interpretation='soft link scores; not calibrated probabilities on user repertoire')
        except ModelUnavailable as exc:
            metadata.update(model_used=False,fallback_reason=str(exc),backend='joint')
            pairs=candidate_pairs(ns);scores=geometric_probabilities(geometric_features(ns,pairs))
    else:
        pairs=candidate_pairs(ns);scores=geometric_probabilities(geometric_features(ns,pairs))
        metadata.update(model_used=False,backend='joint')
    original_edges=len(pairs)
    incoming=defaultdict(list);outgoing=defaultdict(list)
    for index,((a,b),score) in enumerate(zip(pairs,scores)):
        incoming[int(b)].append((float(score),index));outgoing[int(a)].append((float(score),index))
    # Retain competing hypotheses on both sides; avoid a Cartesian explosion.
    keep=sorted({i for groups_ in (incoming,outgoing) for choices in groups_.values()
                 for _,i in sorted(choices,reverse=True)[:3]})
    pairs=pairs[keep];scores=scores[keep]
    by_id={n.id:i for i,n in enumerate(ns)}
    groups=[[by_id[n.id] for n in group] for group in group_notes(ns)]
    boundaries=np.zeros(len(ns),np.float32)
    for gi,group in enumerate(groups):
        if not gi:boundaries[group]=1.;continue
        previous=groups[gi-1];a=ns[previous[-1]];b=ns[group[0]]
        rest=b.start-max(ns[i].end for i in previous)
        gap=b.beat-a.beat
        boundary=min(.85,max(0,rest)*1.5+max(0,gap-1)*.15)
        if b.beat_strength>=.9 and gap>=.5:boundary=max(boundary,.2)
        boundaries[group]=boundary
    motifs=repeated_motifs(ns,groups)
    metadata.update(candidate_links=len(pairs),unpruned_candidate_links=original_edges,motif_links=len(motifs),analysis_seconds=time.perf_counter()-started,
                    boundary_method='score rests, onset spacing and metrical accents',motif_method='original four-onset interval/rhythm patterns')
    return Structure(ns,groups,pairs,scores,boundaries,motifs,metadata)


def _octaves(notes,bounds):
    """The lowest and the highest octave each note may move to."""
    return ([math.ceil((bounds[0]-n.pitch)/12) for n in notes],[math.floor((bounds[1]-n.pitch)/12) for n in notes])


def _kernel_piece(structure,low,high,offset):
    """The piece as kernel.cpp takes it."""
    ns=structure.notes;pairs=structure.pairs.reshape(-1,2);motifs=np.reshape(structure.motifs,(-1,2))
    return (len(ns),ints([n.pitch for n in ns]),ints(low),ints(high),reals(structure.boundaries),
        len(structure.groups),starts(structure.groups),ints([i for group in structure.groups for i in group]),
        len(pairs),ints(pairs[:,0]),ints(pairs[:,1]),reals(structure.scores),len(motifs),ints(motifs[:,0]),ints(motifs[:,1]),offset)


def octave_costs(structure,played,offset,bounds):
    """{note id: {pitch: cost}}: what each note costs in every octave it may take, all others as
    played ({note id: pitch}), in the optimizer's own units."""
    ns=structure.notes;low,high=_octaves(ns,bounds);width=max(b-a for a,b in zip(low,high))+1
    now=[min(max((played.get(n.id,n.pitch+offset)-n.pitch)//12,a),b) for n,a,b in zip(ns,low,high)]
    costs=np.zeros((len(ns),width))
    native.octave_costs(*_kernel_piece(structure,low,high,offset),ints(now),width,costs.reshape(-1))
    return {n.id:{n.pitch+12*k:c for k,c in zip(range(a,b+1),row)} for n,a,b,row in zip(ns,low,high,costs.tolist())}


def optimize(structure,preferred,offset,bounds,window_notes=144,overlap_notes=48,passes=4):
    """{note id: pitch} within bounds, whole octaves from the score, starting from the
    preferred pitches; and what the search found out, with the links it chose."""
    checkpoint(tr('progress.registers'))
    ns=structure.notes
    if not ns:return {},{}
    started=time.perf_counter();low,high=_octaves(ns,bounds)
    current=[min(range(a,b+1),key=lambda k:abs(n.pitch+12*k-preferred[n.id])) for n,a,b in zip(ns,low,high)]
    for group in structure.groups:
        unisons={}
        for i in group:
            current[i]=unisons.setdefault(ns[i].pitch,current[i])
    octaves=ints(current).copy();chosen=np.zeros(max(1,len(structure.pairs)),np.int32);gained=ctypes.c_double()
    count=native.place_octaves(*_kernel_piece(structure,low,high,offset),window_notes,overlap_notes,passes,octaves,chosen,ctypes.byref(gained))
    checkpoint()
    current=octaves.tolist()
    mapping={n.id:n.pitch+12*k for n,k in zip(ns,current)}
    # Overlapping windows may choose different successors for the same note.
    # Reconcile the reported graph to disjoint paths using final-pitch costs.
    scores={(int(a),int(b)):float(p) for (a,b),p in zip(structure.pairs[chosen[:count]],structure.scores[chosen[:count]])}
    def link_value(edge):
        a,b=edge;before=ns[b].pitch-ns[a].pitch;after=before+12*(current[b]-current[a])
        smooth=(abs(after-before)*.65+(current[a]!=current[b])*4+(before*after<0)*9)*(1-.7*float(structure.boundaries[b]))
        return 14*(1-.75*float(structure.boundaries[b]))-smooth+math.log(max(.02,scores[a,b]))*3
    consistent=set();used_from=set();used_to=set()
    for a,b in sorted(scores,key=lambda edge:(-link_value(edge),edge)):
        if a not in used_from and b not in used_to:
            consistent.add((a,b));used_from.add(a);used_to.add(b)
    return mapping,dict(selected_links=[(ns[a].id,ns[b].id) for a,b in sorted(consistent)],
        reconciled_overlap_links=len(scores)-len(consistent),
        window_objective_improvement=gained.value,
        joint_seconds=time.perf_counter()-started,motif_octave_disagreements=sum(current[a]!=current[b] for a,b in structure.motifs),
        approximation=f'{passes} overlapping sweeps, forward and backward; not global optimality')
