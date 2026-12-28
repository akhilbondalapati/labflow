"""Independent, named random streams."""

import zlib

import numpy as np


def stream(seed: int, *name: object) -> np.random.Generator:
    """A generator that depends only on the seed and its name.

    Each part of the simulation has its own stream, so changing one leaves the others alone.
    Turning anomalies off, for example, keeps exactly the same ordinary workload, which
    makes a before-and-after comparison possible. crc32 is used because Python's hash() of a
    string changes between processes.
    """
    key = zlib.crc32("/".join(map(str, name)).encode())
    return np.random.default_rng(np.random.SeedSequence([seed, key]))
