# Changes against upstream

Based on [acbrazzl/fusion-to-solidcraft](https://github.com/acbrazzl/fusion-to-solidcraft), commit `a8e94dedf3`
(2026-11-11), Apache-2.0, Copyright 2026 Total Overwatch Productions LLC (see `LICENSE` and `NOTICE`). Upstream's
`.github/` (CI) is left out. Everything below was changed or added in this repository, November 2026, while moving a
real hub of 215 designs. Code comments marked `Crosslink <date>` belong to these changes.

## New tools

- **`fusion/InventoryHub`**: lists every design of the hub and sorts it into a bucket (`parametric`, `mesh-base`,
  `geometry-only`, `not-a-design`, `unreadable`) with the reason, flags (assembly, big, no real Fusion work) and
  what happens to it next. Writes `inventory.json`, `inventory.csv`, `inventory-summary.txt` and
  `lists/<bucket>.txt`. A design read at the same version is not opened again.
- **`fusion/common/f2s_buckets.py`**: the bucket rule in one place, plain Python, shared by InventoryHub and
  ExtractTimeline so the inventory's promise and the extractor's decision cannot drift apart.
  `fusion/common/test_buckets.py` checks it, also against timelines already extracted.
- **`fusion/CrosslinkNightRun`** (add-in) and **`fusion/nightloop.py`**: unattended extraction. The add-in runs
  ExtractTimeline when a request file appears; the loop outside Fusion asks for rounds, watches Fusion's memory and
  restarts Fusion between rounds until nothing is left to extract, then translates, plans the next pass and
  fetches the states the translator asked for, until nothing new is needed (`--extract-only` to stop after the
  extraction). It counts the work left from the inventory and the wanted list (`--select list` for a pass of
  step 5, `--mem-cap` for smaller machines).
- **`next_pass.py`**: after a translator run, writes the list of frozen states the next extraction should fetch.
- **`compare_runs.py`**: compares two translator runs design by design.
- **`install.py`**: copies the Fusion scripts (and optionally the add-in) into Fusion's API folder on macOS and
  Windows.

## ExportAllDesigns

- Added the missing `get()` helper: upstream calls it in `measure()` without defining it, so the manifest recorded
  0 bodies and 0 volume for every design.
- Documents that were open before the run are never closed; everything the script opened is closed without saving
  (Fusion flags some old designs as modified on open, and leaving those open filled the session).
- A repeatable backup: later runs export only new designs and new versions (decided from the hub listing, without
  opening), keep older exports in `_previous/` (`KEEP_PREVIOUS`), move the files of moved or renamed designs before
  exporting anything, keep the files of deleted designs (`gone_from_hub`), write under a temporary name, keep the
  last good export when one fails (`last_error`), keep stable `(2)` names for duplicates, and append to
  `backup-log.txt`.
- Every hub listing call is retried with exponential backoff (7 tries, about 30 s); one that keeps failing stops
  the run with the folder named instead of a traceback, and a design or project is never skipped silently (it would
  be marked `gone_from_hub`).

## ExtractTimeline (the JSON `SCHEMA`, 16 upstream, 30 now)

Reading more of each design:
- Splines carry `nurbs` (control points, degree, knots, weights) and `samples`; sketch texts carry words, font,
  height and outline curves.
- Every feature gets `x`: its readable properties as data (parameters with expressions, points, vectors, matrices,
  the bodies, faces, edges, planes and axes it refers to), the bodies and faces it made, and for features that
  consume their inputs (Combine, Split, Remove, Shell, Draft, Hole) the inputs read with the model rolled back to
  just before the step. A feature that is the input of another (what a pattern repeats) is recorded by name.
- Every step gets `bodies_after`: each body with name, extent, volume, centre of mass and a pick point;
  `parent_component`; times per step.
- Timeline groups are expanded before reading (a whole history inside one collapsed group used to come out as a
  single step).
- Extrude profiles that cannot be read in the finished model (Press Pull) are read with the model rolled back.

Geometry from Fusion where a step cannot be rebuilt:
- After a base or derive feature, and for every step the rebuild asks for (`STATE_WANTED`), the bodies the step
  made or changed are exported as `<design>.base<step>.step` (a frozen state). Bodies Fusion leaves out of the export
  are copied and written through a scratch document. Light bulbs are switched for the export and put back; nothing
  is saved.
- Mesh bodies are written as STL when they appear; `<design>.basefinal.step` holds the finished design with every
  body, hidden ones included (a plain STEP export only writes visible bodies).
- Mesh bases (schema 26): a design that starts from a converted mesh and is modelled after it is read from the step
  after its last mesh step; that state is its starting body.

Big hubs and big assemblies:
- Collections over `ITEM_CAP` are not read item by item (Fusion rebuilds a face list on every `.item(i)`, which made
  one design take 20 minutes at 100 % CPU).
- Designs with mesh features are not rolled back; per-step measuring has a time budget per design.
- Body lists up to 6,000 bodies; bodies of linked designs are read once per placement and stored once per design
  (`linked_sets`), and a linked design is hidden as a whole for state exports.
- States are fetched in portions (`STATE_CHUNK`) and the run stops cleanly when Fusion's memory passes `MEM_CAP_GB`,
  so the night loop can restart Fusion.
- `status.txt` names the design being read.

Which designs are read:
- Designs come from InventoryHub's `inventory.json` and are opened by ID, without walking the hub (falls back to the
  walk without an inventory).
- A design already read is skipped. It is read again only when Fusion saved a new version of it, when a newer schema
  changes something for it (`still_current`), or when the rebuild asks for a state its file does not hold yet
  (`states_missing`). A design read again keeps the frozen states it had.
- Records where the timeline marker stood when the design was saved (`marker_position`, `timeline_count`).
- `suppressed` comes from the timeline item (`TimelineObject.isSuppressed`), for every step (16 Dec). The feature's
  own `isSuppressed` said False for many suppressed steps and sketches have none: TopControlBox recorded 7 of its
  21 suppressed steps, so a move, two combines and an extrude Fusion leaves out were built, and the final bodies
  did not match. A Fusion-side scan of all designs found 6 more with steps recorded as not suppressed. Extracts made
  before need a fresh read (move the `.timeline.json` aside, the version is unchanged).

## timeline_to_solidcraft.py (the translator)

- Builds each step in an open SolidCraft session (`solidcraft-cli mcp --headless`) and compares the rebuilt bodies
  with Fusion's after every step (lockstep); a step the engine refuses is taken out so the rest still builds.
- Profile picks: the right sketch point for sketches off the XY plane, and profiles matched to SolidCraft's own
  regions by area and centroid.
- Many more features: Box, Cylinder, Sphere, Move, Combine, Hole (simple, counterbore, countersink, clearance,
  tapped), Remove, Scale, Mirror, Split (plane, face, curved tool), rectangular and circular patterns, copied
  bodies, sketch texts, splines, ellipses, Offset Faces, Shell, revolve about any axis, components.
- Frozen states: a step that cannot be rebuilt takes Fusion's result from its state file, and the steps around it
  stay editable. Mesh bases start from their converted mesh.
- Grades per design: `exact`, `exact-with-frozen-steps`, `partial-but-matching`, `imported-as-is`,
  `volume-mismatch`, checked against Fusion's own measurements body by body.
- Every design that does not come back right with history also gets `<design>.geometry.sc`: its exact final shape.
- Bodies end up in the components Fusion had them in, with Fusion's body names.
- Writes `state-wanted.json` (what the next extraction should fetch) after every run.
- `--jobs`, `--verify-timeout` and an automatic second try of designs that ran out of time.
- A later run builds only designs whose input changed since the last one (`--full` builds all).
- A design saved with its timeline marker rolled back is rebuilt with SolidCraft's marker at the same place
  (`timeline.roll_to`): the steps after it stay in the history, and the result is the state Fusion shows. The
  extractor records the marker (`marker_position`); for older timelines it is found from the final bodies.
- A frozen state is still taken when SolidCraft leaves bodies out of the file and says so ("solid '…': not
  imported" or "left out"), as long as those are the only bodies without a partner. They are noted
  (`lost_on_import` per step, `bodies_lost_on_import` per design) and left out of every later comparison, so one
  refused body no longer stops every later state from being used. Such a design is graded at best
  `partial-but-matching` (`fidelity_capped`): it is short of those bodies.
- An extrude that starts at a face ("From object") starts there: the face's distance from the sketch plane
  becomes `start_offset`. Before, it was built on the sketch plane, and a join landing inside the body added
  nothing. A start with an offset of its own is reported as untranslated until its sign is checked.
- A sketch on an origin plane keeps Fusion's sketch axes. In a Z-up design Fusion's XZ sketch runs x along -Z and
  y along -X; naming the plane "XZ" (SolidCraft: x along X, y along -Z) turned the part 90 degrees about Y with
  the same volume. Where the recorded frame differs from SolidCraft's, the frame is given. `PLANE_FRAMES["XZ"]`
  now holds SolidCraft's actual XZ frame.
- A hole on several sketch points is drilled at every one of them. Before, only `position` (the first point) got
  a hole.
- A hole drilled "to" a face (`OneSideToExtentDefinition`) is translated: each hole starts where its recorded
  cylinder face enters the material and is drilled `to` where that face ends (axis-aligned holes only).
- A design saved with its timeline marker rolled back is rolled to the right step when suppressed steps or steps
  inside a mesh base come before the marker. They were missing from the per-step command count, which put the
  marker too late (a step built that Fusion had rolled back) or crashed the design (`list index out of range`).
- Fillets and chamfers on whole faces: the extractor (schema 28) records the edges of a face the user picked for a
  fillet or chamfer, and each set's tangent-chain flag. It recorded the face's surface origin, which lies on no edge.
  The translator builds such sets with `tangent_chain: false`, honours Fusion's own tangent-chain setting, and passes a
  chamfer's second distance or angle on.
- Sketches carry their Fusion name (`sketch.create` with `name`, unique per design; a name of the engine's own
  form `SketchN` gets ` (Fusion)`). Features used to name their sketch by counting the script's own sketches, but a
  Fusion state imported as STEP brings sketches the engine numbers too: every later feature then named the wrong
  sketch ("5 profiles are listed, but Sketch5 has 2"). The report keeps a frozen step's own mismatch as
  `lockstep_before_freeze`.
- Offset start (`OffsetStartDefinition` with an offset) is translated as `start_offset`, counted along Fusion's
  sketch normal and flipped where SolidCraft's plane faces the other way. The expression stays parametric.
- Revolve angle comes from Fusion's extent record (`extentDefinition.angle`, also `isSymmetric`): the extractor
  never fills the flat `angle`, so a half revolve was built as 360 degrees with twice the volume.
- "To object" target: when the flat `to_point` lies in the sketch plane (the pole of a sphere the sketch touches),
  a point of the target face from Fusion's extent record is used instead.
- Unitless parameters are created with `unit: ""`. Left out, SolidCraft took a count as a length, and
  `42 * count * 1 mm` became an area it refused, with every feature naming the parameter failing after it.
- Edge sets of one fillet or chamfer: an edge two sets share (two picked faces meeting at it) stays with the first
  set, and sets with the same settings become one command. Each command is its own operation here, so the shared
  edge was gone when the second set came ("is where 2 edges meet").
- A fillet or chamfer the engine refuses is retried in the lockstep: without the edges it calls smooth (Fusion's
  whole-face picks include edges where the face runs on tangentially, and Fusion passes over them), then one edge per
  command, where SolidCraft could not join the ends of several edges in one blend. The report notes
  `smooth_edges_dropped`, `edges_one_by_one` and the original refusal; the lockstep comparison still decides.
- Join, cut and intersect extrudes name Fusion's bodies as `targets` when each has exactly one counterpart.
  Without targets SolidCraft takes every body the tool touches (a lid was merged into the body beside it).
- A hole drilled "to" a face ends where its axis meets the face Fusion's extent names (`toEntity`), its radius read from
  Fusion's value when the diameter is a parameter; a countersink or counterbore starts at its sketch point, since
  its recorded cylinder begins below the sink.
- Through-all extrudes (`ThroughAllExtentDefinition`) become `through_all`, on the side Fusion's
  `isPositiveDirection` gives.
- An empty base feature at the start of a timeline (no bodies, a STEP file without a solid) is passed over instead
  of failing the design at its first step.
- An ellipse whose orientation Fusion did not report takes it from its major axis line (Fusion draws both axes as
  construction lines through the centre).
- Loft through sketch profiles (`solid.loft`), each section's profiles found again by area and centroid; rails,
  centre lines, face or point sections and end conditions other than free are reported as not translated.
- Sweep along a sketch path or along body edges (`solid.sweep`), with orientation and twist; taper, profile scaling
  and guide rails are reported as not translated. Path tokens read with the timeline rolled back can differ from the
  sketch's own; a sketch whose drawn (non-construction) curves are exactly as many as the path then gives the path.
- A design imported whole (no history) counts as matching when its import matches Fusion's bodies.
- A translated step that changed no solid body in Fusion (a join beside the body, a feature Fusion could not compute)
  is left out when the rebuild without it pairs with Fusion's bodies; built anyway, every later step compared
  against the wrong body.
- Canvas (a reference image) and Snapshot (a saved position) are carried: they hold no geometry.
- Splines whose NURBS is a clamped uniform B-spline of degree 3 or 5 with unit weights become SolidCraft control
  point splines of that degree with Fusion's own control points, the exact curve instead of a fit through samples
  (36 splines in the corpus). Profiles are then found again exactly: VentilMotor 9 -> 12 of 13 steps.
- Profile matching takes slivers (0.0002 mm2 regions Fusion makes bodies of) with a small absolute tolerance; a
  sliver that cannot be found again is left out rather than failing the feature.
- A placement step after which Fusion's bodies all pair with the rebuild's but some rebuilt bodies are left over
  (a linked component taken away again) removes those bodies, instead of carrying them to a later frozen state.
- Split face along the curves of one sketch (`solid.split_face` with `sketch`, `loops` when Fusion does not extend
  the tool): Gridfinity fully translated.
- Linked components (schema 29): ExtractTimeline writes, for each linked placement, the design it comes from
  (`link`: lineage id, hub/project/folder path, the version used). The translator translates linked designs first
  and inserts them with `component.insert_design` at Fusion's placement (`occurrence.move` with the matrix, cm
  turned into mm) when the linked design's translation ends with Fusion's bodies, else its exact geometry
  (`.geometry.sc`) when that matches; without either, or without a placement Fusion reports (one inside another
  component), Fusion's state is taken as before. Corpus: EndstopHalter fully translated, AbsaugungKugelVentil's
  final bodies now match Fusion (step checks 46 -> 64 of 69).
- The geometry fallback's saved design is kept in the engine cache too (its bytes differ between runs, and an
  assembly that links it has its content in every later key); `regress.py diff` writes each run's own folder as
  `<run>` before comparing scripts.
- A step that changed no solid body in Fusion and is left out gets its own status `no-effect` (and
  `steps_no_effect` in the report) instead of being counted as frozen: nothing of Fusion's geometry is taken over,
  the rebuild stays editable, so it counts as rebuilt. In the corpus 13 of 33 "frozen" steps were of this kind
  (Y-Gantry-Plate's two splits and move, which split and moved nothing in Fusion, among them).
- Engine answers are kept in a disk cache (`f2s/verify/cache.py`, `~/.cache/f2s-engine`, off with `--no-cache` or
  `F2S_CACHE=0`): step checks, frozen-state imports, face attachment probes, the final build and the saved `.sc`.
  The key is the commands with every file path replaced by the file's content hash, plus the CLI build; timeouts
  are not kept. A second corpus run of 32 designs takes 3 s instead of 270 s and writes identical scripts; after a
  change only the steps whose commands changed reach the engine. Each answer keeps the engine seconds it cost, and
  the face attachment budget is counted in those seconds, so it decides the same on a cache hit as live.
- `--all` starts the biggest timelines first; the corpus runner defaults to 8 jobs.
- Mirror of whole components (Fusion's MirrorComponent: an occurrence as the mirror's input): the component's bodies
  are mirrored without combining and the new component (`case(Mirror)`) is created; the copies go into it at the end
  like any paired body. Skipped when Fusion makes a different number of bodies (sub-components).
- Loft sections that are a planar face of a body (`{face, body}`), read from the feature's inputs when the props lack
  them; a face names its body bare, so where components share the name the body whose extent holds the face is
  taken. A join loft between faces of two bodies joins both, as Fusion does. Makita's Erhebung1 and KugelVentil's
  Erhebung1 and MirrorComponent1 are translated: corpus 348 -> 351 translated, frozen 21 -> 18.
- Joints (schema 30): the extractor records, after every step, which placements moved (`occurrences_moved`: path,
  component, placement before and after, the components inside it). A joint then becomes the same rigid motion of
  the bodies that moved in Fusion (`solid.move` by after × before⁻¹), a linked design inserted as a placement is set
  to its new placement (`occurrence.move`). Of the bodies in the moved placement only those whose box Fusion shows
  changed are moved: a component can have placements inside and outside it (KugelVentil's EndstückMännlich). SolidCraft
  gets the position, not a joint. An older extract says why the joint is not translated. KugelVentil's three rigid
  joints are translated; corpus 351 -> 355 translated, frozen 18 -> 15.
- Schema 30 also records the placements a step brought in (`occurrences_added`, with their place in the model). A
  linked placement whose timeline record has no path or matrix (KugelVentil's M90S_ali:3) is placed from there:
  M90S is inserted as its own translation instead of Fusion's frozen state, corpus 355 -> 356 translated. Every
  remaining open step in the corpus is now a kernel limit, a kernel error or a kernel measuring difference.
- A readable conversion report (`f2s/report.py`): `<design>.report.md` next to each script and
  `conversion-report.md` for a run. It lists every step that did not become a SolidCraft feature, what happened to it
  (Fusion's geometry taken over, left out, rebuild stops short) and why, sorted into causes: beyond what SolidCraft's
  kernel can build (with the largest size that fits, when SolidCraft names it), kernel error, edge selection, built
  but different, not supported by the converter yet, missing data from Fusion. Steps the kernel cannot build are
  reported rather than worked around.
- SolidCraft 0.64: a Fusion body under 0.01 mm3 without a partner counts as a drawing artefact
  (`ARTEFACT_BODY_MM3`, `names.artefacts`). VentilMotor's Körper3 (0.0064 mm3, extruded from a 0.0002 mm2 gap where a
  spline almost meets a line) no longer exists in 0.64, which closes the gap, and every later step check failed on it.
  A refusal from the long-lived session is no longer final: the fresh build decides (AbsaugungKugelVentil Fase5 was
  refused by the session and builds fresh, 0.0014 % from Fusion's volume). Corpus on 0.64: 348 translated (347 on
  0.44.1), one build failure instead of two (Makita's Kombinieren2 now builds), 34 of 35 final bodies match.
- MFT-CNC run (57 designs with Fusion's step states): the profile cache followed the Fusion sketch name, so where
  several components each have a "Skizze1" every later one was compared with the first one's regions and the extrude
  fell back to points that picked the same region twice; it now follows the translated sketch. A further placement of
  a component already built (`:2`, `:3`, pasted where the first one is) becomes a copy of its twin bodies, and a joint
  finds the bodies of the placement it moved by their position in the last pairing, not by name (five bodies called
  LanglochNegativ in TopPlate). JointOrigin is carried like a construction plane; CutPasteBody needs no command when
  Fusion's bodies keep shape and place (all ten cases). A linked design that was not converted in the same run is
  reported as such (`linked-missing`) instead of "not supported". MFT-CNC: 81 % -> 86 % of steps translated, frozen
  150 -> 121; 19 designs better, none worse. Still open: features inside a component placed away from the origin are
  recorded in the component's own coordinates and land in the wrong place (75 steps in 6 designs).
- Small MFT-CNC designs (52, the big assemblies left for later): a "To object" extrude whose recorded point lies off
  the target plane ends at Fusion's own point on that face (X-Belt-Tensioner Extrusion5); holes drill only the bodies
  Fusion chose (`targets`); a Snapshot moves placements like a joint (VacuumPod's Position1 lifts Oberteil 25.5 mm);
  a linked design is inserted where the step brought it in, not where it ends up (Absaugsystem's IGM-Zyklon); a
  further placement put at its own spot right away becomes a copy moved by the motion between the two recorded
  placements, its twins may sit in sub-components; a fillet or chamfer over several bodies becomes one command per
  body; a symmetric through-all extrude is Two Sides through all; the final check also accepts Fusion's final bodies
  (a closing Snapshot was recorded in its saved position). The report has its own sections for steps that change
  nothing in Fusion and for mesh conversions. Small designs: 89 % -> 92 % of steps translated, frozen 89 -> 67, the
  run takes 10 minutes.
- Big assemblies one at a time, SchubladenschrankHochEinReihig first (45 -> 50 of 57 steps, frozen 11 -> 6, final
  bodies match): a split whose one recorded face cut a body into more than two pieces cuts at every plane its new
  faces lie on, the piece cut next keeping the name (`keep_name_at`); a joint finds the bodies that moved as a multiset
  of name and box, not by name (two placements both hold a Links#); when one joint moves several placements of the
  same component, each body goes with the motion that puts its box onto one of Fusion's new boxes, not with all of
  them. Still open: features inside a component placed several times are built by Fusion in every placement at once.
- MFT-CNC_CNC-Steuerung (final bodies now match, 53 of 57): a joint or Snapshot that moves a linked design brought in
  as Fusion's geometry moves its bodies instead of giving up; bodies of components inside a linked design (not listed
  in `inside`) go along when the motion puts them exactly onto one of Fusion's new boxes. That box test applies only
  to bodies no moved component owns, and a body moves with one motion per step (MagnetConnection's USB board and its
  holder move almost alike). Small batch: two designs better, none worse.
- MFT-CNC-TopPlate (58 -> 74 of 79, frozen 17 -> 3): Fusion records a sketch inside a component in that component's
  own coordinates. When the component is placed once and not at the origin, the sketch plane is put where the
  placement takes it (`component_placement`); the 2D curves and profile picks stay as they are. Components placed
  several times (SchubladenschrankHochEinReihig) are not covered yet.
- ParallelAnschlag (104 -> 133 of 141, final bodies match): placements inside a placement a joint or Snapshot moved
  go along with it (`carry_nested`); Fusion lists only the moved placement itself. One case stays open where Fusion's
  own data disagree (FixierRing built after Position7 lies away from its parent).
- Checkpoints instead of building from nothing (15 Dec). A SolidCraft `.sc` holds the engine's geometry cache: opening
  one or building a few commands on it with `eval --in` takes about a second where the script from nothing took a
  minute (TopPlate 1 s against 55 s). The step check's session saves its design when it refuses a command; a second
  engine process builds the rest of the step on that state instead of the whole script
  (`CROSSLINK_FULL_ON_REFUSAL=1` goes back to the old way), and the session opens the state that engine saved and
  goes on from there. A refused command that leaves something behind is taken back with undo before the session is
  given up; a new session opens the last checkpoint instead of replaying. `attach_faces` builds each try on saved
  states of the shared beginning (`PrefixRunner`); each attachment is still checked on its own (checking all together
  first failed in 6 of 6 designs, one of them always changed the bodies). X-Belt-Tensioner: with the same 150 s budget 14 sketches tried
  instead of 9, 11 attached instead of 7. `--no-face-attach` leaves the pass out for quick runs.
- Delete Face (`DeleteFaceFeature`, 16 Dec) becomes `face.delete` with the gap healed, from the points the extractor
  records on the deleted faces. SolidCraft deletes no part of a surface that an imported body has split into several
  faces ("would lose its boundary"); the report lists that as a kernel limit (DrillGuideDogHole100: 1 of 8 builds).
- Features suppressed in Fusion (16 Dec) are translated and then suppressed with `timeline.suppress`, so turning one
  back on works in SolidCraft as in Fusion. The step is kept only when the bodies after it are those before it, and
  its translation leaves nothing behind for the later steps. Small corpus: all 21 such steps, by unique feature names (the ids a session gives are not those of a build from nothing).
  Only the sketch names it took stay taken (17 Dec): they are in the script, and a later sketch of the same Fusion
  name got the same name again (BenchDogProject, two `Skizze2`, the first suppressed: editable 43 -> 46).
- Effect of open steps (16 Dec, `f2s/impact.py`). The coverage file holds `editability`: from Fusion's body lists the
  run works out which bodies each step changed; a frozen step lists the translated steps before it whose bodies its
  Fusion geometry replaces (`dead_steps`), and the design how many steps with an effect stay editable.
  `final_deviation` sizes a finished rebuild that differs from Fusion (volume, body count, largest offset and body
  volume difference). `tests/corpus/rank.py OUT` groups a run's open steps by cause and orders them by effect times
  count (steps + ineffective steps + a weight per falsified final result). Small corpus: 72 of 76 final results match,
  631 of 891 steps with an effect stay editable (71 %).
- Cosmetic features left out instead of frozen (16 Dec). A fillet or chamfer SolidCraft's kernel cannot build, which
  changes each body's volume in Fusion by less than 1 % (`CROSSLINK_COSMETIC_OMIT_PCT`), gets status `omitted`
  instead of taking Fusion's geometry: freezing replaced the bodies and made their whole history ineffective. Each
  body's volume difference is noted (`omit_offset`), so later step checks allow for the missing edge; a later
  fillet or chamfer on the same body whose edge pick then finds no single edge is left out as well. The record keeps
  the commands, Fusion's change and the kernel's words for adding the feature later. The final comparison is made
  strictly (`final_bodies_match`) and allowing for the features left out (`final_match_except_omitted`); the reports
  say "match except for the cosmetic features left out". `regress.py diff` counts fewer editable steps as worse and
  notes a strict-only final difference. Small corpus: 21 steps left out, editable steps 631 -> 717 of 891 (80 %),
  12 designs more editable and none less, 72 final results still match allowing for the left-out edges.
- Left-out cosmetic features added later (16 Dec, `f2s/addlater.py`). After the last step each omitted fillet or
  chamfer is tried again, first in its own place in the timeline (`timeline.roll_to` its position, the feature, back
  to the end: the edge points are where they were recorded, also in a design saved with its marker rolled back, and
  the order is Fusion's), then at the end: as recorded, then edge by edge over all its commands (a failing edge once
  more with the largest size the kernel says fits). The omitted steps go in timeline order, each place moved on by
  what went in before it; a marker rolled back moves on by what was inserted before it. A try is kept when it
  builds, keeps every body and brings the bodies closer to Fusion's final volumes (bodies made from it later may
  change with it). As recorded and closing the gap it counts as translated, otherwise `approximated` with how;
  180 engine seconds per design, edge by edge up to 60 edges. Small corpus: of 21, 15 approximated, 6 still open
  (with their tries in the coverage file); final results matching exactly 65 -> 69 of 76.
- Joints into a linked design (16 Dec). A joint of the assembly can move a placement inside a linked design
  (MFT-Table-SchulladenFrontenGriffFrässung: `VacuumPod:1+RechteckigmitEndstop:1`, the end stop with its screws).
  The extractor lists no placements inside linked designs, so such a joint had no recorded move and counted as
  "holds what is in place" while Fusion's bodies moved by up to 157 mm. When Fusion's state of the step names
  changed bodies, the joint is now left to that state (frozen) instead. The real fix is an extractor that records
  those placements; until then the position is right, the joint is not editable.
- Holes into a component placed more than once (16 Dec). Fusion drills every placement's twin; without targets the
  rebuild drilled whatever body lay in the place, here another drawer front in the same spot. Holes now target every
  rebuilt twin of the recorded body when all twins belong to its component. MFT-Table: lockstep matches 35 -> 42,
  final bodies paired 20 -> 39 of 43; editable steps 21 -> 15 (the three joints).
- Features in a component placed more than once (16 Dec, `f2s/twins.py`). Fusion changes every placement of a
  component with one feature; the rebuild builds in the design's space and reached one body (or, without targets,
  merged both twins and a neighbour). Joins, cuts and fillets/chamfers now work on the first twin only, and after
  the step every twin Fusion shows changed is replaced by a copy of that one, moved by the motion between the two
  placements (or in place). The copy follows its source, as a placement follows its component. Kept only when more
  bodies pair with Fusion's. Whole hub: 4 designs, 15 steps. MFT-Table: lockstep matches 42 -> 54, final bodies now
  match Fusion; its offset of a twin's face stays frozen (the point finds no face in SolidCraft).
- Body pairing by best fit (16 Dec). Pairing took the first rebuilt body within the extent and volume limits; two
  drawer fronts in one place, 0.39 % apart in volume, swapped names, and a chamfer named the wrong body ("equally
  near 2 edges", the other front already chamfered there). Each Fusion body now takes the partner that fits extent
  and volume best together. Offset faces name their body as chamfers do (twins: the first, then copied). The other
  "equally near" cases of the small corpus are chamfers on the arc of a fillet SolidCraft does not build. Small
  corpus: editable steps 711 -> 728 of 891, 4 designs better, none worse; MFT-Table 22 editable steps, final match.
- Sketch texts found by their words (16 Dec). "Sketch text has no recorded outline" was wrong in every case of the
  small corpus: the outline was there, but the profile names the text by a Fusion token that differs from the one
  the sketch recorded (tokens are not stable between reads). When the token finds nothing, the one text of the
  sketch with the same words is taken. Body pairing also allows 1 um over a body's surface besides the percentage
  (`SURFACE_TOL_MM`): a digit 0.2 mm thick came out 0.022 mm3 = 0.8 % off from the spline fit of its outline (all
  24 recorded points instead of 9: the same). Small corpus: ConnectableSetupBlocks 11 -> 15 editable steps,
  VisionPlates' text extrude translated; none worse.
- Sketch texts as SolidCraft text (16 Dec, Jakob: preferred over the outline). `sketch.text` with Fusion's words,
  font, bold/italic and height expression (VisionPlates: `langSpacerBreite - 3 mm`), so the words stay editable and
  the height follows its parameter. Fusion places a text by its frame, SolidCraft by capital height and baseline
  (digits came out 0.18 mm low), so the text is built once in the CLI, its letters measured and moved onto the box
  Fusion's letters cover; letters more than 2 % off in size are refused. When the step does not pair with Fusion's
  bodies, it is built again from the outline (`text_as: outline` with the reason). Font names work in the CLI
  (installed fonts); the MCP server cannot read system fonts. Small corpus: 5 designs now carry SolidCraft text,
  none worse, final results unchanged.
- "From object" extrude starts without a recorded object (16 Dec). The extractor noted the start kind but could not
  read the entity; the extrude's own faces hold its caps, parallel to the sketch and its distance apart (z = 7.5
  and 11.5 for 4 mm), and the one it runs from is the start. Only when exactly one pair fits; the step check
  confirms it. A sketch text, extruded from its own sketch without a profile list, no longer counts as an extrude
  from a body face. Small corpus: all 6 such steps translated, 5 designs better (ConnectableSetupBlocks 15 -> 27
  editable steps), none worse; editable steps 732 -> 752.
- Designs Fusion shows faults in are not migrated (16 Dec, Jakob: repair them in Fusion first). `tools/
  fusion_health_check.py` runs in Fusion through the MCP `script` feature: it opens each design hidden, lists
  timeline items in a warning or error state (with Fusion's message) and linked designs not at their latest
  version, closes it unsaved, and appends one JSON line per design to a file (resumable after a timeout). The
  finding lies beside the extract as `<design>.health.json` (or in it as `fusion_health`). The converter then
  writes no script; the report lists what to repair. A finding for another version of the design does not count,
  so a repaired, newly extracted design goes through again. Suppressed and rolled-back items are no faults.
  regress notes held-back designs, rank lists them apart. Whole hub: 8 of 82 designs held back (small corpus 5:
  Absaugsystem, MFC-CNC-StoppButton, MFT-CNC-X-Belt-Tensioner, MFT-Table-SchulladenFrontenGriffFrässung,
  SchubladenModularSchrank).
- `tools/fusion_update_links.py` (16 Dec): Fusion script that takes the latest version of every stale linked
  design, recomputes and saves only when no fault is new and fewer links are stale. It saved nothing in the
  small corpus: in MFT-CNC-TopControlBox and Absaugsystem the update broke a joint, so Jakob repaired those by hand.
- Repaired designs re-extracted, and two rebuild faults they uncovered (16 Dec). Jakob repaired the five held-back
  designs of the small corpus in Fusion; after a new health check and extract they all go through again, three of
  them matching Fusion at the end. In MFT-Table-SchulladenFrontenGriffFrässung the frozen state of the joint Starr 1
  took bodies out of the linked VacuumPod, and VacuumPod:2 and :3 reused that emptied component (11 bodies short).
  A later placement of a linked design whose shared component a Fusion state emptied now comes in as a copy of its
  own (`VacuumPod #2`). Then SolidCraft left that copy's end stop 50 mm below the rest: it had taken the name of a
  leftover body removed one step earlier, and an `occurrence.move` passes over such a body. Every removal
  (`f2s.remove`) now renames the bodies to names of their own first. GriffFrässung: final bodies match again, step
  checks 36 -> 54 of 54; a chamfer and an offset that were wrong unnoticed are now frozen (editable 24 -> 19).
  Small corpus: final match 69 -> 70 of 76.
- Left-out cosmetic features that move a box, and their copies (17 Dec). A 0.5 mm chamfer on an outer edge takes
  0.354 mm off a body's extent; without the chamfer the rebuilt body never paired again, the omission failed, the
  step stayed `build-failed` and every later step fell with it (Kabeldurchführung). What Fusion's box moved is now
  noted with the volume (`omit_extent`) and allowed for outside `strict`. A body new in a later step whose volume is
  that of a body with a left-out feature, to a millionth, is taken as its copy (a mirror, a further placement, a
  pasted body): it gets the same volume allowance and may lie off by the largest box shift in any direction
  (`omit_extent_tol`), kept only when more of Fusion's bodies pair. SolidCraft's mirror can merge two faces of the
  copy, so the face count is not compared. Edges of a fillet or chamfer over two bodies whose boxes both hold a point
  go to the body whose faces made by the feature hold it (two halves of a split along a diagonal). "no edge at" and
  "is where N edges meet" count as edge selection. Corpus of 89 designs (TopControlBox left out): Kabeldurchführung
  48 -> 54 of 58 translated, MFT-Table and Makita take a fillet out of the frozen states (left out, added later),
  CNC-SpindleControlUnit 90 -> 91; none worse.
- Profiles and extrude sides (17 Dec). Every translated sketch is kept under its Fusion name
  (`sketch_versions`); when a feature's profile is not among the regions of the latest sketch of that name, the earlier
  ones are tried, latest first, and the one that has it stands in for that step (Schleifauflage45Grad: Filz's extrude
  uses Schleifauflage's Skizze1, drawn before Brett's and Dogs'). Sketch bounds include the samples of splines and
  conics: a profile bounded by them lay outside the box of the lines, so its centroid was read as model coordinates and
  picked nothing. A second side "To object" becomes `to2` (with `to_offset2`), and a first side of 0 mm leaves the
  second as the only one; both were left out or refused. A join also targets the bodies Fusion took in (there before
  the step, gone after it), not only the one it names. Corpus of 89: MagnetConnection 54 -> 56 (nothing frozen),
  Schleifauflage45Grad 16 -> 17, CNC-SpindleControlUnit 91 -> 93; none worse.
- Moved and repeated placements (17 Dec). A placement's matrix is taken from the next step that moves it with a
  recorded `before`, where nothing moves it or its parent in between (ParallelAnschlag: FixierRing:1 sits where
  Starr 2 says, not where the carried matrix put it, 192.5 mm off). A feature takes the sketch of its own component
  when another component drew a namesake later, since Fusion names sketches per component. A sketch a feature uses is
  drawn again on the moved plane when its component moved since it was drawn. A mirror on a component's origin plane
  takes the plane where the placement puts it when only that one maps the bodies onto Fusion's. A hole's direction in
  the component's axes is turned by the placement when only the turned one is along the sketch normal. A component
  placed several times is drawn in its first placement unless one is at the origin, so the twins step has a copy to
  start from; face and hole points in its coordinates are moved there where only the moved ones lie on Fusion's bodies. Corpus of 89:
  ParallelAnschlag 134 -> 140 of 141, SchubladenschrankHochEinReihig 50 -> 56 of 57; none worse.
- Fillets without tangent propagation (18 Dec). When SolidCraft refuses a fillet or chamfer because its tangent
  propagation took in more than the picked edges, it is tried with tangent_chain false; Fusion's edge points already
  list every edge of its chain, and the lockstep comparison decides (BeltTension Abrundung1, 3 -> 4 of 5). The four
  chamfers reported as "equally near 2 edges" were not an edge-pick fault: each follows a fillet the kernel could not
  build as Fusion did, and their points lie on that fillet's missing arcs.
- Steps that built but not as Fusion had them (18 Dec). Edges of picked faces go without tangent propagation; where
  the result is not Fusion's and Fusion had it on, the chamfer or fillet is tried with it on (Schleifauflage45Grad,
  Duct-Plate, MFT-Table Fase1). A revolve whose recorded axis line is not the axis every cylinder and cone it made
  shares takes the faces' axis, keeping the recorded sense (CNC MinenHalter Drehen1). Holes on sketch points measure
  depth and counterbore depth from the point (measure_from: position), as Fusion does; SolidCraft measured from the
  face first met (SchubladenVerschraubungsjig Bohrung3). A loft that joins or cuts sketch profiles gets Fusion's
  bodies as targets (AbsaugungKugelVentil Erhebung1). Removed twins carry the step number in their names, so a second
  step with twins does not reuse one an earlier removal holds (MFT-Table). Corpus of 89: 1791 -> 1801 translated,
  50 -> 42 frozen, editable 1027 -> 1059 of 1210; none worse.
- Cosmetic threshold 3 % (18 Dec). A fillet or chamfer the kernel cannot build is left out instead of frozen up to
  3 % volume change of each body (was 1 %); on small parts a 0.3 to 0.8 mm chamfer is 2 % (BeltTension Fase1).
  Corpus of 89: 42 -> 38 frozen, editable 1059 -> 1077 of 1210 (DrehVerschlussSimple, BeltTension,
  SchubladenModularSchrank, CNC MinenHalter); none worse.
- Switched-off placements and nested component mirrors (18 Dec). A placement entry that comes again with its light
  bulb off drops its bodies from Fusion's list; they are kept as hidden for the step checks and hidden in the rebuild
  (Kabeldurchführung BasisKomponente:1, was "-1 bodies"). Mirroring a component also takes the bodies of the
  components placed inside it (VisionPlates Komponente spiegeln1: LangSpacer holds Kontrast). Corpus of 89:
  1801 -> 1803 translated, 38 -> 37 frozen; none worse.
- Feature mirrors and a corner limit (18 Dec). A mirror of features (not bodies) becomes solid.mirror with features,
  as a pattern of features does (VacuumPadRoundWithORing Spiegeln2). "A convex and a concave round meeting" and
  "meets a corner of this kind" count as kernel limits, not edge picks, so a cosmetic chamfer there is left out
  instead of frozen (VacuumPadRoundWithORing Fase1). Corpus of 89: 37 -> 35 frozen, editable 1078 -> 1082; none worse.
- An empty design (no steps, no bodies in Fusion) counts as matching; MFT-CNC_WechselträgerHolder was reported as a
  mismatch (18 Dec).
- Placements after a switched-off one (19 Dec). The bodies of a placement switched off earlier stay in the step
  checks as hidden, but Fusion no longer lists them; every later new, empty component was therefore read as one
  arriving with -1 bodies (AbsaugungMotorUndFilterEinheit after DummyFilterPlatte:1, 26 placements). The count now
  leaves hidden bodies out. Corpus of 109: AbsaugungMotorUndFilterEinheit 152 -> 178 translated; none worse.
- To Object offset sign (19 Dec). Fusion's offset of an extrude to an object runs past the object when negative,
  SolidCraft's `to_offset` when positive; it was passed on unchanged (AbsaugungMotorUndFilterEinheit Extrusion1:
  sketch at z 4, face at z 5.92, offset -0.5 mm, Fusion ends at z 6.42, the rebuild 1 mm short). Corpus of 109:
  the Einheit matches Fusion in 25 instead of 20 steps (Extrusion1 to Abrundung1). The regress tool counts it as
  worse (178 -> 177 translated): Schale3 and Fase4 now fail to build, both far past the first divergence, where 9 of
  43 bodies matched before. Only three extrudes in the corpus have such an offset; ConnectorsToFemale1 Extrude7
  still fails ("the profile reaches past the offset surface of the To face").
- Body patterns tried again as feature patterns (19 Dec). When a pattern of bodies does not come out as Fusion has
  it, the same pattern is tried over the features that built those bodies (each step notes which rebuilt bodies
  its features created or changed), provided those features touched nothing else; it is kept when more bodies
  match. AbsaugungMotorUndFilterEinheit C-Anordnung1: copies of a filleted loft turned by 45 and 135 deg could not be
  measured by the kernel (see the import limits below); repeating Loft1 and Fillet3 makes each fillet in place and
  all eight ribs match. Corpus of 109: the Einheit matches Fusion in 37 instead of 25 steps; none worse.
- Loft over a ring-shaped profile (19 Dec). Fusion lofts the outer loop of a profile with holes; SolidCraft lofted the
  ring. The loft now also passes the regions filling each hole loop (recursively), so the section is solid
  (TubberFilterBox loft 11,270,400 mm3, Fusion 11,270,405 mm3). Corpus of 109: TubberFilterBox matches in 14 instead
  of 12 steps; none worse.
- Symmetric extrudes measured per side (19 Dec). Fusion's symmetric extent with isFullLength off gives each side's
  distance; it was passed on as the total (65mmSpindelWassergekühlt Extrusion1: 9 mm per side, built 4.5). Such an
  extrude now carries SolidCraft's `convention: legacy_per_side`. Corpus of 109: 65mmSpindel matches Fusion in all
  5 steps and at the end; none worse.
- Shells name their body (19 Dec). The point on an opened face can lie where another body touches it; without a body
  SolidCraft took the neighbour's face (TubberFilterBox Schale1: the open bottom of the box sits on the frame, the
  frame was shelled and failed, "a wall of 2 mm does not fit"). A shell on one body now names it.
- Pairing keeps its partners (19 Dec). Among rebuilt bodies within the limits, the one paired with a Fusion body
  after the step before now wins; only for names Fusion gives one body. Kabeldurchführung Verschieben2 turned a copy
  onto its original, the two alike bodies swapped names, and Verschieben3 turned the original back instead of the
  copy. Corpus of 109 (with the shell fix): Kabeldurchführung and TubberFilterBox now match Fusion at the end,
  AbsaugungMotorUndFilterEinheit 178 -> 182 translated; none worse.
- Threads (19 Dec). Fusion's thread feature becomes `solid.thread`: the designation (BSP "G 1/4-19" as "G 1/4"), the
  series, modelled or cosmetic, hand, length and offset. Fusion sets a shaft under a cosmetic metric thread to the
  class's major diameter (M3x0.5 4g6g: 3.0 -> 2.927 mm over the whole face); the face is moved by that much first
  when the volume Fusion lost confirms the nominal size before. A modelled internal thread is read after the cut, so
  its points lie out in the groove; they are pulled in to the hole a Fusion hole feature drilled on that axis, else
  to the nominal metric size. Face records name their body without the component and now find the component-named
  body. Corpus of 109: the Linsenschraube M3 x 8 matches Fusion in every step and at the end; none worse. Black Ice
  stops at the limit below.
- Shell points in a placed component (19 Dec). The opened face worked out from the cavity lies in the component's own
  coordinates; it is now moved to where the component is built, as offset faces already were (Müllschublade Schale1
  in MüllsackHalter120LSäcke: "no face at [-80.5, 810, -282.685]"). Corpus of 109: Müllschublade 83 -> 87
  translated, 18 -> 48 steps matching Fusion; CNC-SpindleControlUnit 94 -> 95; none worse.
- Chamfer sides swapped on retry (19 Dec). Which face takes the first of two unequal chamfer distances is not
  recorded, and SolidCraft can pick the other face (CNC MinenHalter Fase1, 0.7 x 6 mm on a 1.3 mm wide step). When
  the step fails, the retry swaps distance and distance2 before falling back to fewer edges. Corpus of 209: CNC
  MinenHalter 14 -> 15 translated, final bodies now match exactly; AbsaugungMotorUndFilterEinheit 182 -> 183; none
  worse.
- Features added at the end reach the bodies made from them later (19 Dec). In Fusion a fillet or chamfer that stood
  before a mirror or copy is on the mirrored or copied body too; added at the end, it reached only the body it was
  picked on (Kabeldurchführung Fase4: the Gegenstück, mirrored after it, kept its sharp edges, and the final
  comparison, allowing for the omitted step, did not notice). Every other body that still differs from Fusion and did
  not change with the feature now gets the same commands named to it, edge by edge, kept when the volumes come closer
  to Fusion's. Kabeldurchführung: deviation 30.5 -> 4.0 mm³ (was 21.7), two bodies more. Corpus of 209: only that
  script changed, none worse. Fillets put back in their place that break later chamfers when the file is opened
  again (MagnetConnection Chamfer2 and Chamfer3) were checked by reopening all 15 designs with such an insert: only
  MagnetConnection, reworked by hand, so not changed here.
- Open bodies of a linked design left out of the step check (19 Dec). The steps compare Fusion's solids only, but a
  linked design brings its sheets along (BTT HDMI5: three open bodies), so the placement never paired and was frozen
  to Fusion's state. When Fusion's list has no surface body, the rebuild's open bodies (closed false, no volume) are
  left out too. Corpus of 209: MFT-CNC_CNC-Steuerung 55 -> 56 translated, every step editable; none worse.
- Edges where two bodies touch (19 Dec). SolidCraft refuses an edge point that lies on edges of two bodies ("name
  the one to chamfer with `body`"); Fusion's record does not say which. Before the other retries, each such edge is
  tried alone on each body SolidCraft names, the one pairing best with Fusion's bodies wins, and the commands are
  grouped by body. DachFensterStuff Fase1 and cableCarWheelAxis Fase4 now stop at their real limit (chamfer larger
  than the faces allow). Corpus of 255: AbsaugungMotorUndFilterEinheit 183 -> 185 translated, Müllschublade 87 -> 88,
  MFT-CNC-Old 425 -> 426; none worse.
- Pipe, draft, shell faces, combine tools, zero-length lines (20 Dec). `PipeFeature` becomes `solid.pipe`: the path
  is read as a sweep's, the section size is the diameter, a hollow pipe gets the section thickness as its wall
  (circular section over the whole path only). A draft takes its neutral plane from the recorded face instead of
  always XY, moves the face points, recorded after the draft, back by height times tan(angle), and tries both pull
  sides and each face alone; the variant closest to Fusion's bodies stays (SolidCraft refuses to draft a cone whose
  apex lies between the neutral plane and the face, which Fusion's tangent chain takes in). A shell opens the faces
  read before the step (`inputEntities`) before the box guess. A combine leaves out a tool that is still there after
  the step, same volume and box under any name (Fusion's tool list is read at the end of the timeline). A sketch
  line of zero length is skipped: SolidCraft took it as the end of the sketch. Corpus of 255: Curved_pipe 13 -> 23
  translated, CableSlider now matches Fusion, AbsaugungSchlauchAnschluss100mm 14 -> 15 (draft −21.8 % -> −2.96 %,
  the chamfer cone Fusion drafts along is the kernel limit), StaubsaugerRoboterDockAnschluss 59 -> 62; none worse.
  `CoilFeature` stays untranslated: Fusion's API gives a coil no dimensions.

## Documentation

- **README** rewritten as a step-by-step guide (install, steps 0 to 5 with their settings and outputs, grades,
  troubleshooting).
- **`AGENTS.md`** (and `CLAUDE.md` pointing to it): how an AI agent drives a migration, what the person does, where
  the agent stops and asks, how to read the result and improve it round by round.
- **`CONTRIBUTING.md`**: how to add a Fusion feature to the translator, prove it with a golden case and a before/after
  comparison, and send it back without design data.
- **`docs/windows-test.md`, `docs/windows-test-results.md`**: the Windows test plan and its results, including the
  full night loop over 215 designs.

## Known SolidCraft import limits seen along the way

All from Fusion STEP exports, SolidCraft CLI 0.41.0; worth reporting upstream with minimal cases.
- Some surface bodies are not imported ("SMLib export: not supported yet: a sheet touching itself along an edge";
  "the solid's only face … outer loop runs clockwise in (u, v)").
- Some solids come in as surfaces with volume 0 ("pcurves failed … off the spline's knot range on a rational net").
- One solid came in 12 % too large with no warning.
- A solid whose shell is not closed (edges used by four faces) is not imported ("edge loop … is not connected").
- Very large files are refused ("STEP file has more than 20000000 parameters").
- `solid.scale` with unequal factors about a point on an imported body can leave a body of volume 0.
- A circular pattern of a lofted, filleted body (8 copies about Z) leaves the copies at +45° and +135° unmeasurable:
  "SMLib: solidcore: the definition of face 6 does not certify its net within 0"; the other six match Fusion's
  volume exactly (AbsaugungMotorUndFilterEinheit C-Anordnung1, SolidCraft 19 Dec). A plain copy turned by +45 deg fails the
  same way, -45 and 15 deg do not; the face is the blend between a cone and a plane. A pattern of the features works.
  A plain translation fails too: the joint Starr 3 moves the combined body by 0.12 mm down and face 18 then fails the
  same check.
- A modelled internal thread on a hole drilled smaller than the thread is refused ("an G 1/4 thread does not fit a
  5.00 mm hole"); Fusion widens the hole to the thread's minor diameter (Hardwarelabs Black Ice Gewinde1, two
  5 mm holes, 118 deg tip). Widening the hole first with `solid.offset_face` fails next to the drill tip: "SMLib
  offset faces: the offset is refused at face 17: face 16 beside it never meets its new surface within 1.0417 of
  vertex 62". Both on SolidCraft CLI of 19 Dec.
- A hole placed on the section face of a split body is refused once built: "Hole2: the reference
  `F59:section#[F26:side:l24,F28:inner(F26:side:l24)]` no longer exists as it was picked; reselect it"
  (Müllschublade Bohrung1 and Bohrung2 after Teilen1 and Teilen2, 19 Dec).
- A refused feature command still finishes the open sketch, and that is no undo step (SolidCraft 0.69.1, 22 Dec).
  `solid.hole` with `from_position: true` on a point that already lies on a face ("the hole's position is already on
  a face. Omit from_position") and a `solid.extrude` join the kernel refuses ("SMLib boolean … certified_vertex_gaps:
  imprinting on a face failed") both leave `active_sketch: null` with the undo count unchanged; a following `undo`
  takes back the sketch's last curve. `sketch.edit {sketch}` opens it again without an undo step. Seen in
  InductiveProbeHalter (Skizze2 lost the line that splits it in two) and FlexibleAbsaugungDrillPress (Skizze4 (3)
  lost an arc). The lockstep session now reopens the sketch and fingerprints each sketch's curve count; the engine
  cache key carries a generation (`GENERATION` in `f2s/verify/cache.py`) so answers given under the old handling
  are not replayed.
