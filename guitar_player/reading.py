"""What the music model makes of a score: how likely two notes belong to one voice, and which notes
are melody. Kept on disk, so that it reads every score only once."""
from dataclasses import dataclass
import hashlib
import json
from zipfile import BadZipFile

import numpy as np

from .cache import CACHE_ROOT, save_cache
from .i18n import tr
from .jobs import checkpoint
from .music_model import features, model_digest
from .roles import predict_roles
from .voice_edges import predict_edges


@dataclass(frozen=True)
class Reading:
    ids: np.ndarray          # the notes in the model's order; the rest refers to them by position
    clipped: np.ndarray      # notes beyond the pitches the model knows
    pairs: np.ndarray        # [links, 2]: notes that may follow each other in one voice
    links: np.ndarray        # [links]: how likely they do
    roles: np.ndarray        # [notes, 3]: probabilities of roles.ROLES


def read_score(song, notes):
    """The Reading of these notes. Raises music_model.ModelUnavailable without a model that runs."""
    checkpoint(tr('progress.cache'))
    score = [model_digest(), song.meters, song.ticks_per_beat,
             sorted((n.id, n.tick, n.end_tick, n.pitch, n.beat, n.start) for n in notes)]
    path = CACHE_ROOT/'readings'/(hashlib.sha256(json.dumps(score).encode()).hexdigest()+'.npz')
    try:
        with np.load(path) as data:
            return Reading(**data)
    except (OSError, ValueError, EOFError, TypeError, BadZipFile):       # not there, or half written
        pass
    encoded, h = features(song, notes)
    by_id = {n.id: n for n in notes}
    ordered = [by_id[i] for i in encoded.ids.tolist()]
    reading = Reading(encoded.ids, encoded.clipped, *predict_edges(ordered, h), predict_roles(ordered, h))
    save_cache(path, lambda stream: np.savez(stream, **vars(reading)), binary=True)
    return reading
