# SPDX-License-Identifier: Apache-2.0
"""Fusion feature type -> handler."""

from f2s.translate.bodies import (
    emit_combine,
    emit_copy_body,
    emit_cut_paste,
    emit_mirror,
    emit_move,
    emit_remove,
    emit_scale,
    emit_split,
)
from f2s.translate.edges import (
    emit_chamfer,
    emit_delete_faces,
    emit_draft,
    emit_fillet,
    emit_offset_faces,
    emit_shell,
)
from f2s.translate.extrude import emit_extrude
from f2s.translate.holes import emit_hole
from f2s.translate.joint import JOINT_KINDS, emit_joint, emit_snapshot
from f2s.translate.loft import emit_loft
from f2s.translate.patterns import emit_circ_pattern, emit_rect_pattern
from f2s.translate.primitives import emit_box, emit_cylinder, emit_sphere
from f2s.translate.revolve import emit_revolve
from f2s.translate.sketch import emit_sketch
from f2s.translate.splitface import emit_split_face
from f2s.translate.structure import emit_carried, emit_occurrence, emit_state_step, emit_untyped
from f2s.translate.sweep import emit_pipe, emit_sweep
from f2s.translate.thread import emit_thread

HANDLERS = {
    "Sketch": emit_sketch,
    "ExtrudeFeature": emit_extrude,
    "FilletFeature": emit_fillet,
    "ChamferFeature": emit_chamfer,
    "ShellFeature": emit_shell,
    "DraftFeature": emit_draft,
    "RevolveFeature": emit_revolve,
    "LoftFeature": emit_loft,
    "SweepFeature": emit_sweep,
    "PipeFeature": emit_pipe,
    "ThreadFeature": emit_thread,
    "OffsetFacesFeature": emit_offset_faces,
    "DeleteFaceFeature": emit_delete_faces,
    "BoxFeature": emit_box,
    "CylinderFeature": emit_cylinder,
    "MoveFeature": emit_move,
    "CombineFeature": emit_combine,
    "HoleFeature": emit_hole,
    "RemoveFeature": emit_remove,
    "ScaleFeature": emit_scale,
    "MirrorFeature": emit_mirror,
    "SplitBodyFeature": emit_split,
    "SplitFaceFeature": emit_split_face,
    "CopyPasteBody": emit_copy_body,
    "CutPasteBody": emit_cut_paste,
    "RectangularPatternFeature": emit_rect_pattern,
    "CircularPatternFeature": emit_circ_pattern,
    "SphereFeature": emit_sphere,
    "Feature": emit_untyped,
    "Occurrence": emit_occurrence,
    **dict.fromkeys(JOINT_KINDS, emit_joint),
    "BaseFeature": emit_state_step,
    "DeriveFeature": emit_state_step,
    "ConstructionPlane": emit_carried,
    "ConstructionAxis": emit_carried,
    "ConstructionPoint": emit_carried,
    # a reference image has no geometry; a saved position moves placements like a joint
    "Canvas": emit_carried,
    "Snapshot": emit_snapshot,
    # a named point for joints; the joints themselves replay the recorded placements
    "JointOrigin": emit_carried,
}
