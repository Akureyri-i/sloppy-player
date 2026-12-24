"""Content-first octave placement and input scheduling, without melody guessing.

Structural lines are local continuity links, not labelled musical parts. Every
note participates; only explicit extraction modes classify melody or bass.
"""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from statistics import median

import numpy as np

from . import native
from .i18n import tr
from .jobs import checkpoint

from .model import GAME_SOUND_LENGTH, Arrangement, Config, Fingering, Strike, VoiceNote
from .arrange import best_offset, fold_voice, group_notes, octave_candidates


def selected_notes(song, config):
    known = {s.id for s in song.sources}
    if config.sources is not None and not set(config.sources) <= known:
        raise ValueError(tr('error.track_missing'))
    notes = [n for n in song.notes if (config.include_drums or n.channel != 9)
             and (config.sources is None or n.source in config.sources)]
    # The melody track hint only matters to 吉他化.
    if config.mode == 'guitar' and config.melody_source is not None and config.melody_source not in {n.source for n in notes}:
        raise ValueError(tr('error.melody_track'))
    return notes


def continuity_lines(notes):
    """Link nearby notes within each source; never select or discard a part."""
    sources = defaultdict(list)
    for n in notes:
        sources[n.source].append(n)
    result = []
    for ns in sources.values():
        lines = []
        active = []
        for group in group_notes(ns):
            checkpoint()
            now = group[0].start
            active = [i for i in active
                      if now-lines[i][-1].start <= 2.5 and now-lines[i][-1].end <= .5]
            # Greedy local matching is only a continuity hint. Incorrect links
            # can alter octave preference, but cannot cause a note to disappear.
            edges = sorted((abs(n.pitch-lines[i][-1].pitch), i, j)
                           for i in active for j, n in enumerate(group))
            used_lines, used_notes = set(), set()
            for distance, i, j in edges:
                if i not in used_lines and j not in used_notes and distance <= 19:
                    lines[i].append(group[j]); used_lines.add(i); used_notes.add(j)
            for j,n in enumerate(group):
                if j not in used_notes:
                    active.append(len(lines));lines.append([n])
        result.extend(lines)
    return result


def chord_placement(group, preferred, offset, bounds):
    """Preserve octave doubling and vertical order when independently folded
    lines collide. Beam search is bounded; its output never removes notes."""
    ordered = sorted(group, key=lambda n: (n.pitch, n.id))
    values = [preferred[n.id] for n in ordered]
    distinct = [v for i,v in enumerate(values) if i == 0 or ordered[i].pitch != ordered[i-1].pitch]
    if len(set(distinct)) == len(distinct) and values == sorted(values):
        return {n.id: preferred[n.id] for n in group}
    states = [(0., (), 0)]
    for i,n in enumerate(ordered):
        candidates = octave_candidates(n.pitch+offset, bounds=bounds)
        expanded = []
        for score, pitches, mask in states:
            for p in candidates:
                cost = abs(p-preferred[n.id])*.6
                if pitches:
                    original = n.pitch-ordered[i-1].pitch
                    interval = p-pitches[-1]
                    cost += abs(original-interval)*.12 + (interval < 0)*9
                duplicate = bool(mask & (1 << (p-bounds[0])))
                # Original unisons may stay unisons; octave doubles should not.
                if duplicate and (not i or n.pitch != ordered[i-1].pitch):
                    cost += 24
                expanded.append((score+cost, pitches+(p,), mask | (1 << (p-bounds[0]))))
        states = sorted(expanded, key=lambda s:s[0])[:24]
    pitches = states[0][1]
    return {n.id:p for n,p in zip(ordered,pitches)}


def map_complete(notes, lines, offset, bounds):
    preferred = {}
    for line in lines:
        checkpoint()
        target = min(bounds[1], max(bounds[0], median(n.pitch for n in line)+offset))
        preferred.update(fold_voice(line, 'complete', offset, target, bounds=bounds))
    output = {}
    for group in group_notes(notes):
        checkpoint()
        output.update(chord_placement(group, preferred, offset, bounds))
    return output


def simplify_group(voices, config):
    """User-requested thinning only; preserve the onset and spread of registers."""
    count = len(voices)
    limit = max(1, round(count*(1-.75*config.simplify)))
    if config.max_voices is not None:
        limit = min(limit, config.max_voices)
    if limit >= count:
        return voices
    ordered = sorted(voices,key=lambda v:(v.note.pitch,v.note.id))
    # No assumed lead: evenly sample registers, including both boundaries.
    positions = [count//2] if limit == 1 else [round(i*(count-1)/(limit-1)) for i in range(limit)]
    return [ordered[i] for i in positions]


# Games where a string sounds one note at a time (Snow Day): cutting a note that still rings
# costs its weight per second it loses, up to 2 s; moving the fret position costs MOVE per fret.
# On three library pieces MOVE .1 cut no more notes than ignoring the moves (.3 cut 33 instead
# of 7 notes of one), for about half a fret more per note than .3.
CUT, MOVE = 20., .1


def schedule(groups, config, dropped, fingering=None):
    """The strikes that play these groups of voices: a string and a moment for every note, up to
    max_delay late, each string busy for hold + gap after a press (kernel.cpp). A string takes
    several notes one after another, so this limits the input, not how many notes sound.
    Where not every note finds a free string the heaviest do; the others go to dropped.
    fingering: {note id: (string, fret)} a note must keep."""
    checkpoint()
    voices = [v for group in groups for v in group]
    strings, times = np.zeros(len(voices), np.int32), np.zeros(len(voices))
    game, tuning, fixed = config.game_profile, config.tuning, fingering or {}
    native.schedule(len(groups), native.starts(groups), native.reals([v.note.start for v in voices]), native.reals([v.note.end for v in voices]),
                    native.ints([v.pitch for v in voices]), native.reals([v.weight for v in voices]),
                    native.ints([fixed.get(v.note.id, (-1,))[0] for v in voices]), native.ints(tuning), game.frets, config.speed,
                    config.hold+config.gap, config.max_delay, config.repeat_interval, game.one_note_per_string,
                    game.sound_length or 0., CUT, MOVE, strings, times)
    places = zip(strings.tolist(), times.tolist())
    strikes = []
    for group in groups:
        packets = defaultdict(list)
        for v, (string, t) in zip(group, places):
            if string < 0:
                dropped[v.note.id] = 'input_capacity'
                continue
            fret = v.pitch-tuning[string]
            # Keep intended time per note accurate even in near-simultaneous groups.
            packets[(t, v.note.start/config.speed, fret)].append(Fingering(v, string, fret))
        strikes.extend(Strike(t, intended, tuple(fs), config.hold) for (t, intended, _), fs in packets.items())
    return sorted(strikes, key=lambda s: (s.time, s.intended, s.notes[0].voice.note.id))


# Re-pressing a pitch from its previous press + its sound length + 0 to + 50 ms can leave
# it silent in the game (measured; -20 and +65 ms were safe). The guard keeps 10 ms more
# on both sides for the game's timing jitter.
END_GUARD = (.030, .075)


def avoid_end_retrigger(strikes, config):
    """Move each note whose press would land where the previous note of its pitch ends
    by itself to the nearer safe edge; there the game would silence the pitch until it
    rests a full sound length (DECISIONS: 同音卡死). Only that note moves, as a strike of
    its own; one that cannot move without crowding its string stays (unavoidable)."""
    width = config.hold+config.gap
    notes = sorted(((s.time, k, s, f) for s in strikes for k, f in enumerate(s.notes)),
                   key=lambda n: (n[0], n[2].intended, n[1]))
    times = [t for t, *_ in notes]
    on_string = defaultdict(list)
    for i, (_, _, _, f) in enumerate(notes):
        on_string[f.string].append(i)
    by_pitch = defaultdict(list)
    for i, (_, _, _, f) in enumerate(notes):
        by_pitch[f.voice.pitch].append(i)
    moved, unavoidable, last = {}, 0, {}
    for i, (t, _, strike, f) in enumerate(notes):
        pitch, length = f.voice.pitch, GAME_SOUND_LENGTH.get(f.voice.pitch)
        previous = last.get(pitch)
        last[pitch] = i
        if previous is None or length is None:
            continue
        early, late = times[previous]+length-END_GUARD[0], times[previous]+length+END_GUARD[1]
        if not early < t < late:
            continue
        later = [times[j] for j in by_pitch[pitch] if j > i]
        room = max(width, config.repeat_interval)
        for target in sorted((early, late), key=lambda x: abs(x-t)):
            crowded = any(abs(times[j]-target) < width-1e-9 for j in on_string[f.string] if j != i)
            if not crowded and (not later or later[0]-target >= room-1e-9):
                times[i], moved[i] = target, target-t
                break
        else:
            unavoidable += 1
    if not moved:
        return strikes, dict(moved=0, max_shift_ms=0., unavoidable=unavoidable)
    kept = defaultdict(list)
    out = []
    for i, (_, k, strike, f) in enumerate(notes):
        if i in moved:
            out.append(replace(strike, time=times[i], notes=(f,)))
        else:
            kept[id(strike)].append((k, f))
    for strike in strikes:
        fs = kept.get(id(strike))
        if fs:
            out.append(strike if len(fs) == len(strike.notes) else replace(strike, notes=tuple(f for _, f in sorted(fs, key=lambda x: x[0]))))
    out.sort(key=lambda s: (s.time, s.intended, s.notes[0].voice.note.id))
    return out, dict(moved=len(moved), max_shift_ms=max(abs(v) for v in moved.values())*1000,
                     unavoidable=unavoidable)


ROLL = .028      # s from one string to the next in a rolled chord (琶音)


def roll_chords(strikes, rolled, config):
    """Each chord the score marks as rolled, its notes one after another from the lowest
    (or from the highest) instead of together, all before the next strike. rolled:
    {note id: 1 up, -1 down}."""
    chords, out = defaultdict(list), []
    for s in strikes:
        moving = tuple(f for f in s.notes if f.voice.note.id in rolled)
        for f in moving:
            chords[f.voice.note.tick].append((s, f))
        if len(moving) < len(s.notes):
            out.append(replace(s, notes=tuple(f for f in s.notes if f not in moving)) if moving else s)
    for chord in chords.values():
        chord.sort(key=lambda c: c[1].voice.pitch*rolled[c[1].voice.note.id])
        base, last = min(s.time for s, _ in chord), max(s.time for s, _ in chord)
        following = min((s.time for s in strikes if s.time > last), default=float('inf'))
        step = min(ROLL, max(0., following-base-config.hold-config.gap)/max(1, len(chord)-1))
        for k, (s, f) in enumerate(chord):
            time = max(s.time, base+k*step)
            out.append(replace(s, time=time, notes=(f,), roll=time-s.time))
    return sorted(out, key=lambda s: (s.time, s.intended, s.notes[0].voice.note.id))


def play_x_notes(arrangement):
    """The X's of the score (Song.x_notes) on the game's slap key, one press a moment. The
    key silences every string, so a moment where a note should still sound is left out;
    a game without the key plays none. Counted in stats['x_notes']."""
    song, config, game = arrangement.song, arrangement.config, arrangement.config.game_profile
    moments = sorted({n.start/config.speed for n in song.x_notes
                      if config.sources is None or n.source in config.sources})
    if not moments:
        return arrangement
    slaps = []
    if game.slap_key:
        until, strikes, k = {}, arrangement.strikes, 0
        for t in moments:
            while k < len(strikes) and strikes[k].time < t-1e-6:
                for f in strikes[k].notes:
                    until[f.string] = min(f.voice.note.end/config.speed, strikes[k].time+game.sound_length)
                k += 1
            if all(end <= t+.05 for end in until.values()):
                slaps.append(t)
    return replace(arrangement, slaps=slaps,
                   stats=dict(arrangement.stats, x_notes=dict(moments=len(moments), played=len(slaps))))


def tab_fingering(song, config):
    """The guitar tab's own strings and frets for Snow Day's 原样演奏: ({note id: (string,
    fret)}, the frets its open strings sound at). None when more than one track plays, or
    when over a tenth of its moments is not for one hand (two notes on one string, a shape
    too wide: a guitar only used for its sound): then the program chooses the strings."""
    from .snowsong import strain
    notes = selected_notes(song, config)
    if config.game != 'snow_day' or not song.tab or len({n.source for n in notes}) != 1:
        return None
    moments = defaultdict(set)                # two voices may share a note
    for n in notes:
        if n.id in song.tab:
            moments[n.tick].add(song.tab[n.id])
    if not moments:
        return None
    opens = song.tab_open[notes[0].source]
    odd = sum(len(dict(places)) < len(places) or strain([dict(places).get(s, -1) for s in range(6)], opens) > 0
              for places in moments.values())
    return (song.tab, opens) if odd <= .1*len(moments) else None


def cut_notes(strikes, config):
    """Notes stopped more than 50 ms before they end in the score, because a later note
    took their string (games where a string sounds one note at a time)."""
    until = {}           # string -> when its current note would stop by itself
    count = 0
    for strike in strikes:
        for f in strike.notes:
            count += strike.time < until.get(f.string, 0.)-.05
            until[f.string] = min(f.voice.note.end/config.speed, strike.time+config.game_profile.sound_length)
    return count


def structural_stats(notes, lines, strikes, config):
    played = {f.voice.note.id:(s,f) for s in strikes for f in s.notes}
    errors=[];reversals=links=0
    for line in lines:
        for a,b in zip(line,line[1:]):
            if a.id not in played or b.id not in played:continue
            before=b.pitch-a.pitch
            after=played[b.id][1].voice.pitch-played[a.id][1].voice.pitch
            errors.append(abs(before-after)); reversals+=before*after<0;links+=1
    inversions=pairs=collapsed=0
    onset_kept=0; groups=group_notes(notes,config.chord_window)
    max_spread=0.; over_six=0
    for group in groups:
        kept=[n for n in group if n.id in played]
        onset_kept+=bool(kept)
        over_six+=len(kept)>6
        times=[played[n.id][0].time for n in kept]
        max_spread=max(max_spread,max(times,default=0)-min(times,default=0))
        for i,a in enumerate(kept):
            for b in kept[i+1:]:
                before=b.pitch-a.pitch
                if not before:continue
                after=played[b.id][1].voice.pitch-played[a.id][1].voice.pitch
                pairs+=1;inversions+=before*after<0
                collapsed+=abs(before)>=12 and abs(after)<5
    sources={sid:dict(selected=sum(n.source==sid for n in notes),
                     played=sum(f.voice.note.source==sid for _,f in played.values()))
             for sid in {n.source for n in notes}}
    return dict(continuity_interval_error=sum(errors)/max(1,len(errors)),
                continuity_reversals=reversals,continuity_links=links,
                register_inversion_rate=inversions/max(1,pairs),
                register_crowding_rate=collapsed/max(1,pairs),
                onset_retention=onset_kept/max(1,len(groups)),
                source_retention=sources,
                mean_source_retention=sum(v['played']/v['selected'] for v in sources.values())/max(1,len(sources)),
                rolled_groups_over_six=over_six,max_chord_spread_ms=max_spread*1000)


def voice_note(note,pitch,role):
    return VoiceNote(note,pitch,role,{'melody':3.,'bass':2.,'bridge':1.5,'content':1.}[role])


def arrange_once(song, config, base=None, prepared=None, fingering=None, layouts=None, pitches=None, swaps=None):
    """fingering: {note id: (string, fret)} to keep (原样演奏 of an ml3czus sheet or a tab); the
    pitch then follows the string's tuning. layouts: {offset: map_complete result} shared
    by the candidates of one recommendation, which all fold the same notes. pitches: {note id:
    pitch} for notes to play otherwise than the mode would; in 吉他化 all the notes it plays.
    swaps: a dict 吉他化 fills with what else the notes of an onset (a frozenset of ids) could
    be: [(steps it may cost, [VoiceNote])]."""
    notes,lines,structure = prepared if prepared is not None else (None,None,None)
    if notes is None:
        notes=selected_notes(song,config);lines=continuity_lines(notes)
    warnings=list(song.warnings)
    dropped={}
    melody=[];bass=[];melody_source=bass_source=None
    offset = config.octave*12 if config.octave is not None else (
        base if base is not None else best_offset(notes,bounds=config.bounds))
    roles={}
    joint_info={}
    guitar_info=None
    if config.mode in ('raw','full'):
        if config.mode=='raw':
            mapping = {n.id:n.pitch for n in notes if config.bounds[0]<=n.pitch<=config.bounds[1]}
        else:
            layouts={} if layouts is None else layouts
            if offset not in layouts:layouts[offset]=map_complete(notes,lines,offset,config.bounds)
            mapping = dict(layouts[offset])
        for n in notes:
            if fingering and n.id in fingering:
                string,fret=fingering[n.id]
                mapping[n.id]=config.tuning[string]+fret
        if config.mode=='full' and config.arranger!='legacy':
            from .joint import analyze_structure,optimize
            if structure is None:structure=analyze_structure(song,notes,config.arranger)
            mapping,optimization=optimize(structure,mapping,offset,config.bounds)
            joint_info={**structure.metadata,**optimization}
            if joint_info.get('fallback_reason'):
                warnings.append(tr('warning.model_fallback',reason=joint_info['fallback_reason']))
        if pitches is not None:mapping.update(pitches)
    else:
        from .guitarize import guitarize
        mapping,roles,guitar_dropped,guitar_info=guitarize(song,notes,config,offset,pitches,swaps)
        if swaps is not None:
            by_id={n.id:n for n in notes}
            for ids,others in swaps.items():
                swaps[ids]=[(loss/NOTE_WORTH,[voice_note(by_id[i],p,roles[i]) for i,p in chosen.items()]) for loss,chosen in others]
        dropped.update(guitar_dropped)
        melody=[n for n in notes if roles.get(n.id)=='melody']
        bass=[n for n in notes if roles.get(n.id)=='bass']
        melody_source=config.melody_source
        if guitar_info.get('role_backend')=='rule':
            warnings.append(tr('warning.no_role_model'))
    groups=[]
    for group in group_notes(notes,config.chord_window):
        unique={}
        for n in sorted(group,key=lambda n:(-n.velocity,n.id)):
            if n.id not in mapping:
                dropped.setdefault(n.id,'range')
                continue
            p=mapping[n.id]
            if p in unique:
                dropped[n.id]='unison'
                continue
            unique[p]=voice_note(n,p,roles.get(n.id,'content'))
        voices=list(unique.values())
        # 吉他化 already thinned the texture by the 简化 setting.
        kept=voices if config.mode=='guitar' else simplify_group(voices,config)
        kept_ids={v.note.id for v in kept}
        for v in voices:
            if v.note.id not in kept_ids:dropped[v.note.id]='user_simplification'
        if kept:groups.append(kept)
    strikes=schedule(groups,config,dropped,fingering)
    if song.rolled:strikes=roll_chords(strikes,song.rolled,config)
    guard=config.end_guard and config.game_profile.end_guard
    end_guard=dict(enabled=guard,moved=0,max_shift_ms=0.,unavoidable=0)
    if guard:
        strikes,result=avoid_end_retrigger(strikes,config)
        end_guard.update(result)
    played={f.voice.note.id:(s,f) for s in strikes for f in s.notes}
    delays=sorted(s.time-s.roll-f.voice.note.start/config.speed for s in strikes for f in s.notes)
    shifts=Counter(f.voice.pitch-f.voice.note.pitch for s in strikes for f in s.notes)
    mid={n.id for n in melody};bid={n.id for n in bass}
    stats=dict(file_notes=len(song.notes),selected_notes=len(notes),filtered_notes=len(song.notes)-len(notes),
               played_notes=len(played),retention=len(played)/max(1,len(notes)),
               global_octave=0 if config.mode=='raw' else offset//12,
               shifts_semitones=dict(sorted(shifts.items())),drop_reasons=dict(Counter(dropped.values())),
               mean_delay_ms=sum(delays)/max(1,len(delays))*1000,
               p95_delay_ms=delays[min(len(delays)-1,int(len(delays)*.95))]*1000 if delays else 0,
               max_delay_ms=max(delays,default=0)*1000,
               melody_notes=len(mid),melody_played=len(mid & played.keys()),
               melody_retention=len(mid & played.keys())/max(1,len(mid)),
               bass_notes=len(bid),bass_played=len(bid & played.keys()),
               melody_source=melody_source,bass_source=bass_source,
               source_duration=song.duration,output_duration=max(song.duration/config.speed,max((s.time+s.hold for s in strikes),default=0)),
               tuning_offset=config.tuning_offset,playable_range=list(config.bounds),
               uses_voice_extraction=config.mode=='guitar')
    stats.update(structural_stats(notes,lines,strikes,config))
    stats['joint']=joint_info
    stats['end_guard']=end_guard
    if config.game_profile.one_note_per_string:
        stats['cut_notes']=cut_notes(strikes,config)
    if guitar_info is not None:
        stats['guitarize']=guitar_info
    if not notes:warnings.append(tr('warning.no_notes'))
    if stats['drop_reasons'].get('input_capacity'):
        warnings.append(tr('warning.input_capacity'))
    return Arrangement(song,config,strikes,notes,mid,bid,dropped,warnings,stats)


def prepare(song,config):
    """Run the speed-independent analysis of the score, which is kept in memory: arranging
    afterwards with any speed, simplification or key timing reuses it. Does nothing when
    nothing would be analysed."""
    notes=selected_notes(song,config)
    if config.mode=='guitar' and notes:
        from .guitarize import analysis
        analysis(song,notes,config.melody_source)
        return
    if config.arranger=='legacy' or config.mode not in ('auto','full') or not notes:return
    if config.mode=='auto' and config.octave in (None,0) and all(config.bounds[0]<=n.pitch<=config.bounds[1] for n in notes):return
    from .joint import analyze_structure
    analyze_structure(song,notes,config.arranger)


# 曲谱模式 (snowsong): how much a layout's score may be below the best one's when its song takes
# fewer steps and cuts fewer notes, and what a step is worth in the units of 还原's octave costs
# (joint) and of 吉他化's note values.
CLOSE, OCTAVE_WORTH, NOTE_WORTH = 1., 5., 1.


def easier(best, offers, again, score=lambda stats:0.):
    """best, or the same arrangement with some notes swapped for others where that makes its
    song easier. offers(voices): the other notes a moment could have, [(steps it may cost,
    [VoiceNote])]; again({note id: pitch}): the arrangement of these notes. Never plays fewer
    notes, never scores more than CLOSE less."""
    from .snowsong import easier_notes,planned
    pitches=easier_notes(best,offers)
    if pitches is None:return best
    other=again(pitches)
    better=(other.stats['played_notes']>=best.stats['played_notes'] and score(other.stats)>=score(best.stats)-CLOSE
            and planned(other).effort()<planned(best).effort())
    return other if better else best


def octave_offers(structure, arrangement, config):
    """For 还原: a note between the outer ones of its chord may move by octaves."""
    from .joint import octave_costs
    costs=octave_costs(structure,{f.voice.note.id:f.voice.pitch for s in arrangement.strikes for f in s.notes},
                       arrangement.stats['global_octave']*12,config.bounds)

    def offers(voices):
        taken=sorted(v.pitch for v in voices);found=[]
        for k,v in enumerate(voices):
            here=costs[v.note.id]
            found+=[(max(0.,here[p]-here[v.pitch])/OCTAVE_WORTH,[*voices[:k],replace(v,pitch=p),*voices[k+1:]])
                    for p in here if taken[0]<v.pitch<taken[-1] and taken[0]<p<taken[-1] and p not in taken and abs(p-v.pitch)<=24]
        return sorted(found,key=lambda x:x[0])[:6]
    return offers


def recommend_guitar(song,config):
    """吉他化: a few whole-piece octave placements, scored on what makes it a guitar
    skeleton (melody register, chord coverage, texture), not on note retention."""
    checkpoint(tr('progress.compare_guitar'))
    notes=selected_notes(song,config)
    config=replace(config,mode='guitar')
    if not notes:
        return arrange_once(song,config)
    from .guitarize import MELODY_TARGET,analysis,candidate_score
    # Centred on the octave that puts the melody's median nearest MELODY_TARGET (what human
    # guitar arrangers do); the melody line does not depend on the octave and is cached.
    melody=analysis(song,notes,config.melody_source)[3]
    center=(12*round((MELODY_TARGET-median(notes[i].pitch for i in melody))/12) if melody
            else best_offset(notes,bounds=config.bounds))
    offsets=[config.octave*12] if config.octave is not None else sorted({max(-60,center-12),center,min(60,center+12)})
    swaps={f'guitar:{o//12:+d}':{} for o in offsets}
    options={k:arrange_once(song,config,o,swaps=found if config.plays_song else None) for o,(k,found) in zip(offsets,swaps.items())}
    scores={k:round(candidate_score(a.stats['guitarize']),4) for k,a in options.items()}
    chosen=max(scores,key=lambda k:(scores[k],-abs(options[k].stats['global_octave'])))
    best=options[chosen]
    if config.plays_song:
        best=easier(best,lambda voices:swaps[chosen].get(frozenset(v.note.id for v in voices),()),
                    lambda pitches:arrange_once(song,config,best.stats['global_octave']*12,pitches=pitches))
    best.stats['recommendation']=dict(chosen='guitar',candidate=chosen,layout_backend=best.stats['guitarize']['role_backend'],
        reason=tr('reason.guitar'),scores=scores,excluded={},
        candidates={k:a.stats['guitarize'] for k,a in options.items()})
    return best


def layout_score(s):
    """How well a whole-piece layout keeps the score, from its stats: higher is better."""
    alteration=sum(abs(k)/12*v for k,v in s['shifts_semitones'].items())/max(1,s['played_notes'])
    return round(s['retention']*100+s['onset_retention']*15+s['mean_source_retention']*15
                 -min(20,s['continuity_interval_error']*1.5)
                 -s['register_inversion_rate']*12-s['register_crowding_rate']*5
                 -s['mean_delay_ms']*.08-s['p95_delay_ms']*.03-alteration*.3,4)


def recommend(song,config):
    checkpoint(tr('progress.compare'))
    notes=selected_notes(song,config)
    if notes and config.octave in (None,0) and all(config.bounds[0]<=n.pitch<=config.bounds[1] for n in notes):
        # Already playable as written: nothing to arrange, so skip the model and
        # the candidate comparison and play the original pitches.
        best=arrange_once(song,replace(config,mode='raw'),prepared=(notes,continuity_lines(notes),None))
        best.stats['recommendation']=dict(chosen='raw',candidate='raw',layout_backend='raw',in_range=True,
            reason=tr('reason.in_range'),scores={},excluded={},candidates={})
        best.config=config
        return best
    structure=None
    if config.arranger!='legacy':
        from .joint import analyze_structure
        structure=analyze_structure(song,notes,config.arranger)
    prepared=(notes,continuity_lines(notes),structure)
    center=config.octave*12 if config.octave is not None else best_offset(notes,bounds=config.bounds)
    full,plain=replace(config,mode='full'),replace(config,mode='full',arranger='legacy')
    layouts={};tries={}                 # candidate: (config, offset)
    if config.octave in (None,0):tries['raw']=(replace(config,mode='raw'),center)
    # The learned proposal must compete with the plain whole-piece layouts: the optimizer's best
    # window solution need not beat them.
    if config.arranger!='legacy':tries[f'full:{center//12:+d}']=(full,center)
    for offset in [center] if config.octave is not None else sorted({center,max(-60,center-12),min(60,center+12)}):
        tries[f"{'full' if config.arranger=='legacy' else 'baseline'}:{offset//12:+d}"]=(plain,offset)
    def attempt(key,pitches=None):
        checkpoint(tr('progress.compare'))
        settings,offset=tries[key]
        return arrange_once(song,settings,offset,prepared,layouts=layouts,pitches=pitches)
    options={key:attempt(key) for key in tries}
    scores={key:layout_score(a.stats) for key,a in options.items()}
    # Do not trade a significant fraction of original notes for an attractive
    # interval score. This compares original content, never inferred melody.
    best_coverage=max(a.stats['retention'] for a in options.values())
    eligible=[k for k,a in options.items() if a.stats['retention']>=best_coverage-.005]
    chosen=max(eligible,key=lambda k:(scores[k],k=='raw',-abs(options[k].stats['global_octave'])))
    if config.plays_song:
        from .snowsong import planned
        # Only layouts at the same octave: a whole piece an octave away sounds less like the score,
        # which the layout's score hardly shows, and that is not worth a few steps.
        octave=options[chosen].stats['global_octave']
        close=[k for k in eligible if scores[k]>=scores[chosen]-CLOSE and options[k].stats['global_octave']==octave]
        most=max(options[k].stats['played_notes'] for k in close)
        with ThreadPoolExecutor() as pool:songs=dict(zip(close,pool.map(planned,(options[k] for k in close))))      # at once: the kernel runs without the GIL
        chosen=min(close,key=lambda k:(songs[k].effort(most-options[k].stats['played_notes']),-scores[k]))
    best=options[chosen]
    if config.plays_song and structure is not None:
        best=easier(best,octave_offers(structure,best,config),lambda pitches:attempt(chosen,pitches),layout_score)
    if structure is not None:
        best.stats['analysis']=structure.metadata
        warning=tr('warning.model_fallback',reason=structure.metadata.get('fallback_reason'))
        if structure.metadata.get('fallback_reason') and warning not in best.warnings:
            best.warnings.append(warning)
    best.stats['recommendation']=dict(chosen=best.config.mode,candidate=chosen,
        layout_backend='legacy' if chosen.startswith('baseline:') else ('raw' if chosen=='raw' else config.arranger),
        reason=tr('reason.auto'),
        scores=scores,excluded={k:tr('reason.excluded') for k in options if k not in eligible},
        candidates={k:{name:a.stats[name] for name in ('retention','onset_retention','mean_source_retention',
            'continuity_interval_error','register_inversion_rate','mean_delay_ms','global_octave')}
            for k,a in options.items()})
    best.config=config
    return best
