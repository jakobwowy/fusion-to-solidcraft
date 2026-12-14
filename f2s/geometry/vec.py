# SPDX-License-Identifier: Apache-2.0
"""Small vector helpers. Plain lists of three floats, no classes."""

import math

AXES = ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0])


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def norm(v):
    return math.sqrt(dot(v, v))


def sub(a, b):
    return [x - y for x, y in zip(a, b)]
