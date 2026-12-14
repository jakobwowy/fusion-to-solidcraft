# SPDX-License-Identifier: Apache-2.0
"""Planes given as an origin and a normal (the normal need not be a unit vector)."""

from f2s.geometry.vec import dot, norm, sub


def parallel(a, b, tol=1e-6):
    """True when the two directions are parallel or antiparallel (False for a zero vector)."""
    la, lb = norm(a), norm(b)
    if not la or not lb:
        return False
    return abs(abs(dot(a, b)) / (la * lb) - 1.0) <= tol


def offset_along(point, origin, normal):
    """Signed distance of a point from the plane through origin, measured along normal."""
    return dot(sub(point, origin), normal) / norm(normal)
