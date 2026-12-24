"""The arranger's inner loops in C++: kernel.cpp, built into kernel.dll by tools/build_kernel.py."""
import ctypes
from pathlib import Path

import numpy as np

_library = ctypes.CDLL(str(Path(__file__).with_name('kernel.dll')))
_library.kernel_source.restype = ctypes.c_char_p
SOURCE = _library.kernel_source().decode()      # SHA-256 of the kernel.cpp it was built from

_int, _real, _long = ctypes.c_int, ctypes.c_double, ctypes.c_int64
_ints = np.ctypeslib.ndpointer(np.int32, flags='C_CONTIGUOUS')
_reals = np.ctypeslib.ndpointer(np.float64, flags='C_CONTIGUOUS')
place_octaves, octave_costs, schedule, plan_steps = _library.place_octaves, _library.octave_costs, _library.schedule, _library.plan_steps
place_octaves.restype, octave_costs.restype, schedule.restype, plan_steps.restype = _int, None, None, _long
_piece = [_int, _ints, _ints, _ints, _reals, _int, _ints, _ints, _int, _ints, _ints, _reals, _int, _ints, _ints, _int]
place_octaves.argtypes = [*_piece, _int, _int, _int, _ints, _ints, ctypes.POINTER(_real)]
octave_costs.argtypes = [*_piece, _ints, _int, _reals]
schedule.argtypes = [_int, _ints, _reals, _reals, _ints, _reals, _ints, _ints, _int, _real, _real, _real, _real,
                     _int, _real, _real, _real, _ints, _reals]
plan_steps.argtypes = [_int, _reals, _ints, _ints, _ints, _ints, _reals, _reals, _ints, _ints, _ints, _int, ctypes.c_void_p,
                       _ints, _int, _real, _int, _int, _ints, _ints, _ints]


def ints(values):
    return np.ascontiguousarray(values, np.int32)


def reals(values):
    return np.ascontiguousarray(values, np.float64)


def starts(groups):
    """Where each group begins in all of them put together, and where the last one ends."""
    return ints(np.cumsum([0]+[len(g) for g in groups]))
