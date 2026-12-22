"""Joint voice-link / octave optimization with vertical and motif constraints.

Bounded overlapping CP-SAT windows are a deterministic approximation, not a
claim of global optimality. Link decisions remain variables inside the solver.
No note deletion or guessed melody labels exist in this module.
"""
from __future__ import annotations

from collections import OrderedDict, defaultdict
from dataclasses import dataclass, replace
import functools
import math
import time
import hashlib
import marshal
import json
from pathlib import Path
import threading

import numpy as np

from .arrange import group_notes
from .i18n import tr
from .music_model import ModelUnavailable, encode_notes, get_features
from .voice_edges import candidate_pairs, geometric_features, geometric_probabilities, predict_edges
from .cache import CACHE_ROOT, save_cache
from .jobs import checkpoint

_optimization_lock=threading.RLock()


def cached_optimize(structure,preferred,offset,bounds):
    """Cache only musical placement; changing speed/hold still reschedules input."""
    digest=hashlib.sha256(marshal.dumps(__loader__.get_code(__name__)))   # this module's code; also in a frozen build
    digest.update(json.dumps([offset,bounds,[(n.id,n.pitch,n.start,n.end,n.beat,n.beat_strength,preferred[n.id])
        for n in structure.notes],structure.motifs],separators=(',',':')).encode())
    digest.update(structure.pairs.tobytes());digest.update(structure.scores.tobytes())
    digest.update(structure.boundaries.tobytes())
    key=digest.hexdigest();folder=CACHE_ROOT/'joint_plans'
    target=folder/(key+'.json')
    with _optimization_lock:
        checkpoint(tr('progress.registers'))
        if target.exists():
            try:
                data=json.loads(target.read_text(encoding='utf8'))
                mapping={int(k):v for k,v in data['mapping'].items()}
                if len(mapping)==len(structure.notes) and all(n.id in mapping and type(mapping[n.id]) is int and bounds[0]<=mapping[n.id]<=bounds[1]
                    and (mapping[n.id]-n.pitch)%12==0 for n in structure.notes):
                    return mapping,{**data['info'],'plan_cache_hit':True}
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
        mapping,info=optimize(structure,preferred,offset,bounds)
        checkpoint()
        save_cache(target,lambda stream:json.dump({'mapping':mapping,'info':info},stream))
        return mapping,{**info,'plan_cache_hit':False}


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
            encoded,h,info=get_features(song,ns)
            index={n.id:n for n in ns};ns=[index[int(i)] for i in encoded.ids]
            pairs,p,head_info=predict_edges(ns,h)
            geometry=geometric_probabilities(geometric_features(ns,pairs))
            # Held-out calibration is on Bach, not this user's MIDI domain.
            # Blend with local timing/pitch evidence instead of trusting it fully.
            reliability=np.where(encoded.clipped,.0,.65)
            mixing=np.minimum(reliability[pairs[:,0]],reliability[pairs[:,1]])
            scores=p*mixing+geometry*(1-mixing)
            metadata.update(info);metadata.update(head_info)
            metadata.update(model_used=True,model_weight=.65,clipped_analysis_notes=int(encoded.clipped.sum()),
                score_interpretation='soft link scores; not calibrated probabilities on user repertoire')
        except (ModelUnavailable,ImportError,OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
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


def _vertical_cost(a,b,ka,kb):
    return _vertical(b.pitch-a.pitch,kb-ka)


@functools.cache
def _vertical(before,octaves):
    """Cost of the interval `before` (semitones, upper minus lower) once the upper note
    moves `octaves` more than the lower one."""
    after=before+12*octaves
    if before==0:return abs(after)*4
    return abs(after-before)*.12+(before*after<0)*9+(after==0)*90+(abs(before)>=12 and abs(after)<5)*5


class _Model:
    """Writes the CP-SAT model straight into its CpModelProto: the same model the cp_model
    API writes (each expression flattened with its variables in index order), without the
    API's per-call cost. Variables are indices into the solution."""

    def __init__(self):
        from ortools.sat.python import cp_model
        self.model=cp_model.CpModel();self.proto=self.model.proto
        self.hint_vars=[];self.hint_values=[]

    def var(self,lo,hi,name,hint):
        index=len(self.proto.variables)
        self.proto.variables.add(domain=(lo,hi),name=name)
        self.hint_vars.append(index);self.hint_values.append(int(hint))
        return index

    def table(self,variables,values):
        table=self.proto.constraints.add().table
        for v in variables:table.exprs.add(vars=(v,),coeffs=(1,))
        table.values.extend(values)

    def linear(self,terms,lo,hi):
        """lo <= sum(coeff*var) <= hi; terms {var: coeff}."""
        order=sorted(terms)
        linear=self.proto.constraints.add().linear
        linear.vars.extend(order);linear.coeffs.extend(terms[v] for v in order);linear.domain.extend((lo,hi))

    def abs_equality(self,target,terms,offset):
        """target == |sum(coeff*var) + offset|."""
        order=sorted(terms);coeffs=[terms[v] for v in order]
        lin_max=self.proto.constraints.add().lin_max
        lin_max.exprs.add(vars=order,coeffs=coeffs,offset=offset)
        lin_max.exprs.add(vars=order,coeffs=[-c for c in coeffs],offset=-offset)
        lin_max.target.vars.append(target);lin_max.target.coeffs.append(1)

    def finish(self,objective):
        """Minimise sum(coeff*var) over objective {var: coeff}; writes the hints."""
        order=sorted(v for v,c in objective.items() if c)
        proto=self.proto.objective
        proto.vars.extend(order);proto.coeffs.extend(objective[v] for v in order);proto.scaling_factor=1.
        self.proto.solution_hint.vars.extend(self.hint_vars);self.proto.solution_hint.values.extend(self.hint_values)
        return self.model


def best_links(count,edges):
    """Highest-gain set of links (a,b) with each a and each b used at most once; edges
    [(a,b,gain)] over 0..count-1, only positive gains count. Min-cost flow on integers."""
    from ortools.graph.python import min_cost_flow
    flow=min_cost_flow.SimpleMinCostFlow();sink=2*count+1;arcs=[]
    for a in range(count):
        flow.add_arc_with_capacity_and_unit_cost(0,1+a,1,0)
        flow.add_arc_with_capacity_and_unit_cost(1+count+a,sink,1,0)
    for a,b,gain in edges:
        if gain>0:arcs.append((a,b,flow.add_arc_with_capacity_and_unit_cost(1+a,1+count+b,1,-round(gain*1e6))))
    flow.add_arc_with_capacity_and_unit_cost(0,sink,count,0)     # links are optional
    flow.set_node_supply(0,count);flow.set_node_supply(sink,-count)
    if flow.solve()!=flow.OPTIMAL:raise RuntimeError('link matching failed')
    return {(a,b) for a,b,arc in arcs if flow.flow(arc)}


def optimize(structure,preferred,offset,bounds,window_notes=144,overlap_notes=48,passes=2):
    from ortools.sat.python import cp_model
    ns=structure.notes
    if not ns:return {},dict(windows=0,solver_statuses={})
    started=time.perf_counter()
    domains=[list(range(math.ceil((bounds[0]-n.pitch)/12),math.floor((bounds[1]-n.pitch)/12)+1)) for n in ns]
    current=[min(ds,key=lambda k:abs(n.pitch+12*k-preferred[n.id])) for n,ds in zip(ns,domains)]
    for group in structure.groups:
        unisons={}
        for i in group:
            current[i]=unisons.setdefault(ns[i].pitch,current[i])
    # Build windows on complete onset groups; overlap sees the same surrounding voices.
    windows=[];first=0
    while first<len(structure.groups):
        end=first;count=0
        while end<len(structure.groups) and (count<window_notes or end==first):
            count+=len(structure.groups[end]);end+=1
        windows.append((first,end))
        if end==len(structure.groups):break
        next_start=end;seen=0
        while next_start>first+1 and seen<overlap_notes:
            next_start-=1;seen+=len(structure.groups[next_start])
        first=next_start
    scale=100;statuses=defaultdict(int);chosen_links=set();objective_changes=[]
    pitch=[n.pitch for n in ns];boundary=[float(b) for b in structure.boundaries]
    # Each candidate link once: (a, b, score, used inside a window, used across a window's edge).
    candidates=[(int(a),int(b),float(score),bool(score>=.08),bool(score>=.7)) for (a,b),score in zip(structure.pairs,structure.scores)]
    touching=defaultdict(list)
    for e,(a,b,*_) in enumerate(candidates):touching[a].append(e);touching[b].append(e)

    def edge_cost(a,b,ka,kb,score):
        original=pitch[b]-pitch[a];after=original+12*(kb-ka)
        smooth=(abs(after-original)*.65+(ka!=kb)*4+(original*after<0)*9)*(1-.7*boundary[b])
        return smooth-math.log(max(.02,score))*3
    # Costs and solver tables of a link or note do not depend on the window or sweep:
    # worked out once per piece.
    memo={}
    def once(key,make):
        if key not in memo:memo[key]=make()
        return memo[key]
    def edge_table(a,b,score):
        """{(ka, kb): edge_cost} for every octave pair of one link."""
        return once(('cost',a,b,score),lambda:{(ka,kb):edge_cost(a,b,ka,kb,score) for ka in domains[a] for kb in domains[b]})
    def link_rows(a,b,score):
        table=edge_table(a,b,score)
        return once(('link',a,b,score),lambda:[v for ka in domains[a] for kb in domains[b]
                                               for v in (ka,kb,0,0,ka,kb,1,round(scale*table[ka,kb]))])
    def unary_rows(i):
        return once(('unary',i),lambda:[v for k in domains[i] for v in (k,round(scale*(abs(pitch[i]+12*k-(pitch[i]+offset))*.13)))])
    def vertical_rows(a,b):
        return once(('vertical',a,b),lambda:[v for ka in domains[a] for kb in domains[b]
                                             for v in (ka,kb,round(scale*_vertical(pitch[b]-pitch[a],kb-ka)))])

    for sweep in range(passes):
        order=windows if sweep%2==0 else list(reversed(windows))
        for window_number,(gstart,gend) in enumerate(order,1):
            checkpoint(tr('progress.joint',done=sweep*len(windows)+window_number,total=passes*len(windows)))
            indices=[i for g in structure.groups[gstart:gend] for i in g];inside=set(indices)
            local_index={i:j for j,i in enumerate(indices)}
            local_edges=[];boundary_edges=[]
            for e in sorted({e for i in indices for e in touching[i]}):
                a,b,score,local,across=candidates[e]
                if a in inside and b in inside:
                    if local:local_edges.append((a,b,score))
                elif across:boundary_edges.append((a,b,score))
            gains=[(local_index[a],local_index[b],14*(1-.75*boundary[b]),-math.log(max(.02,score))*3,a,b,edge_table(a,b,score))
                   for a,b,score in local_edges]
            # By link, as a lookup by (a, b) would give it: the last of any repeated link.
            costs={(a,b):table for *_,a,b,table in gains}
            def matching(values,ignore_octaves=False):
                edges=([(la,lb,base-octaveless) for la,lb,base,octaveless,*_ in gains] if ignore_octaves else
                       [(la,lb,base-table[values[a],values[b]]) for la,lb,base,_,a,b,table in gains])
                return {(indices[r],indices[c]) for r,c in best_links(len(indices),edges)}
            # A complete feasible warm start; these links remain solver variables.
            warm_links=matching(current)
            # Coarse coordinated proposals move entire possible voice paths. CP-SAT
            # then refines both links and pitches, rather than spending its budget
            # discovering a many-note octave move one Boolean variable at a time.
            vertical=[];unisons=[]
            for group in structure.groups[gstart:gend]:
                same=defaultdict(list)
                for i in group:same[pitch[i]].append(i)
                unisons.extend(g for g in same.values() if len(g)>1)
                for ai,a in enumerate(group):
                    for bi,b in enumerate(group[ai+1:],start=ai+1):
                        if len(group)>16 and bi>ai+2 and pitch[a]%12!=pitch[b]%12:continue
                        if pitch[a]!=pitch[b]:vertical.append((a,b))
            intervals=[(a,b,pitch[b]-pitch[a]) for a,b in vertical]
            incident=defaultdict(list)
            for a,b in vertical:incident[a].append(b);incident[b].append(a)
            motifs=[(a,b) for a,b in structure.motifs if a in inside or b in inside]
            motif_incident=defaultdict(list)
            for a,b in motifs:
                if a in inside:motif_incident[a].append(b)
                if b in inside:motif_incident[b].append(a)
            # Sums below keep their order (sets built as before): the energy compares floats.
            destinations={b for _,b,_ in local_edges}
            new_cost={b:14*(1-.75*boundary[b]) for b in destinations}
            def energy(values,links):
                assigned={b for _,b in links}
                return (sum(abs(12*values[i]-offset)*.13 for i in indices)
                    +sum(_vertical(interval,values[b]-values[a]) for a,b,interval in intervals)
                    +sum(costs[a,b][values[a],values[b]] for a,b in links)
                    +sum(new_cost[b] for b in destinations-assigned)
                    +sum(3*abs(values[a]-values[b]) for a,b in motifs)
                    +sum(.8*p*abs(values[a]-values[b]) for a,b,p in boundary_edges))
            initial_energy=energy(current,warm_links)
            best_energy=initial_energy
            for proposal_round in range(3):
                links=matching(current,ignore_octaves=proposal_round==0)
                next_node=dict(links);has_previous={b for _,b in links};paths=[]
                for first_node in indices:
                    if first_node in has_previous:continue
                    path=[first_node]
                    while path[-1] in next_node:path.append(next_node[path[-1]])
                    paths.append(path)
                for path in paths:
                    checkpoint()
                    if len(path)<2:continue
                    layers=[]
                    for step,i in enumerate(path):
                        layer={}
                        if step:table=costs[path[step-1],i]
                        for k in domains[i]:
                            unary=abs(12*k-offset)*.13
                            for other in incident[i]:
                                if pitch[i]<pitch[other]:unary+=_vertical(pitch[other]-pitch[i],current[other]-k)
                                else:unary+=_vertical(pitch[i]-pitch[other],k-current[other])
                            unary+=sum(3*abs(k-current[o]) for o in motif_incident[i])
                            if step:
                                value,prev=min((cost+table[pk,k],pk) for pk,(cost,_) in layers[-1].items())
                                layer[k]=(unary+value,prev)
                            else:layer[k]=(unary,None)
                        layers.append(layer)
                    candidate=current.copy();k=min(layers[-1],key=lambda k:layers[-1][k][0])
                    for step in range(len(path)-1,-1,-1):candidate[path[step]]=k;k=layers[step][k][1]
                    for group in unisons:
                        changed=[i for i in group if candidate[i]!=current[i]]
                        if changed:
                            for i in group:candidate[i]=candidate[changed[0]]
                    candidate_links=matching(candidate);value=energy(candidate,candidate_links)
                    if value<best_energy-1e-6:
                        current=candidate;warm_links=candidate_links;best_energy=value
            warm_incoming={b for _,b in warm_links}
            model=_Model();ks={};objective={}
            for i in indices:
                ks[i]=model.var(domains[i][0],domains[i][-1],f'k{i}',current[i])
                c=model.var(0,10000,f'u{i}',round(scale*abs(12*current[i]-offset)*.13))
                model.table((ks[i],c),unary_rows(i));objective[c]=1
            incoming=defaultdict(list);outgoing=defaultdict(list);link_vars=[]
            for a,b,score in local_edges:
                chosen=(a,b) in warm_links
                y=model.var(0,1,f'link{a}_{b}',chosen)
                incoming[b].append(y);outgoing[a].append(y)
                c=model.var(0,100000,f'edge{a}_{b}',round(scale*edge_table(a,b,score)[current[a],current[b]]) if chosen else 0)
                model.table((ks[a],ks[b],y,c),link_rows(a,b,score));objective[c]=1
                link_vars.append((a,b,y))
            for b,ys in incoming.items():
                new=model.var(0,1,f'new{b}',b not in warm_incoming)
                model.linear(dict.fromkeys(ys+[new],1),1,1)
                objective[new]=round(scale*14*(1-.75*boundary[b]))
            for ys in outgoing.values():model.linear(dict.fromkeys(ys,1),-2**63,1)
            for group in structure.groups[gstart:gend]:
                for ai,a in enumerate(group):
                    for bi,b in enumerate(group[ai+1:],start=ai+1):
                        # Huge orchestral onsets: adjacent register and same-PC pairs.
                        if len(group)>16 and bi>ai+2 and pitch[a]%12!=pitch[b]%12:continue
                        if pitch[a]==pitch[b]:
                            model.linear({ks[a]:1,ks[b]:-1},0,0);continue
                        c=model.var(0,100000,f'v{a}_{b}',round(scale*_vertical(pitch[b]-pitch[a],current[b]-current[a])))
                        model.table((ks[a],ks[b],c),vertical_rows(a,b));objective[c]=1
            def difference(a,b):
                """The octave of a minus that of b: a variable inside the window, fixed outside."""
                terms={};constant=0
                if a in inside:terms[ks[a]]=1
                else:constant+=current[a]
                if b in inside:terms[ks[b]]=-1
                else:constant-=current[b]
                return terms,constant
            # Soft anchors communicate repeated-theme choices across windows/sweeps.
            for a,b in motifs:
                distance=model.var(0,20,f'motif{a}_{b}',abs(current[a]-current[b]))
                model.abs_equality(distance,*difference(a,b));objective[distance]=300
            # Across-window continuity is soft; it cannot force an impossible pitch.
            for a,b,score in boundary_edges:
                distance=model.var(0,20,f'boundary{a}_{b}',abs(current[a]-current[b]))
                model.abs_equality(distance,*difference(a,b));objective[distance]=round(80*score)
            solver=cp_model.CpSolver();solver.parameters.num_search_workers=1
            solver.parameters.random_seed=8721;solver.parameters.max_deterministic_time=.08
            solver.parameters.cp_model_presolve=False
            solver.parameters.max_time_in_seconds=60.
            status=solver.solve(model.finish(objective));name=solver.status_name(status);statuses[name]+=1
            checkpoint()
            if status in (cp_model.OPTIMAL,cp_model.FEASIBLE):
                solution=list(solver.response_proto.solution)
                for i in indices:current[i]=solution[ks[i]]
                chosen_links.difference_update({(a,b) for a,b in chosen_links if a in inside and b in inside})
                chosen_links.update((a,b) for a,b,y in link_vars if solution[y])
                objective_changes.append(initial_energy-float(solver.objective_value)/scale)
    mapping={n.id:n.pitch+12*k for n,k in zip(ns,current)}
    # Overlapping windows may choose different successors for the same note.
    # Reconcile the reported graph to disjoint paths using final-pitch costs.
    scores={(int(a),int(b)):float(p) for (a,b),p in zip(structure.pairs,structure.scores)}
    def link_value(edge):
        a,b=edge;before=ns[b].pitch-ns[a].pitch;after=before+12*(current[b]-current[a])
        smooth=(abs(after-before)*.65+(current[a]!=current[b])*4+(before*after<0)*9)*(1-.7*float(structure.boundaries[b]))
        return 14*(1-.75*float(structure.boundaries[b]))-smooth+math.log(max(.02,scores[a,b]))*3
    consistent=set();used_from=set();used_to=set()
    for a,b in sorted(chosen_links,key=lambda edge:(-link_value(edge),edge)):
        if a not in used_from and b not in used_to:
            consistent.add((a,b));used_from.add(a);used_to.add(b)
    reconciled=len(chosen_links)-len(consistent)
    return mapping,dict(windows=len(windows)*passes,solver_statuses=dict(statuses),
        selected_links=[(ns[a].id,ns[b].id) for a,b in sorted(consistent)],
        reconciled_overlap_links=reconciled,
        window_objective_improvement=sum(objective_changes),
        joint_seconds=time.perf_counter()-started,motif_octave_disagreements=sum(current[a]!=current[b] for a,b in structure.motifs),
        approximation='two overlapping forward/backward CP-SAT sweeps; not global optimality')
