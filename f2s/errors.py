# SPDX-License-Identifier: Apache-2.0
"""The exception a handler raises when a step cannot be rebuilt faithfully."""


class Skip(Exception):
    """This step cannot be rebuilt faithfully; say why rather than emit something wrong."""
