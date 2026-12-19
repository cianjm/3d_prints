"""Export print files for the PictureFrameHanger Fusion design.

Run inside Autodesk Fusion with the PictureFrameHanger document active
(Utilities > Add-Ins > Scripts and Add-Ins > + > Script from my computer,
then pick this folder).

What it writes, relative to the "Picture Frame Hanger" project folder:
  STLs/   one STL per printed part, already oriented for printing
          (flat side on the bed, millimetres):
            horizontal-slider-left.stl, horizontal-slider-right.stl
            vertical-slider.stl                       (print 2)
            clamp-screw.stl                           (print 6, plus spares)
            wall-cleat-<length>mm.stl                 (`cleat_length` follows
                                                       the plate width)
            frame-plate-<width>mm-depth-<depth>mm.stl (one per size and depth)
            bottom-spacer.stl                         (print 2; only for frames
                                                       shallower than the hanger)
  <root>/ combined 3MF files, one set of parts per plate size and frame recess:
            Picture Frame Hanger - <width>mm plate - <recess>mm recess.3mf
          If a set does not fit on one bed it is split into
          "... - bed 1 of 2.3mf", "... - bed 2 of 2.3mf". Parts longer than
          the bed are laid diagonally.
  Source/ PictureFrameHanger.f3d (Fusion archive of the design)
  Design/ assembly-preview.png (the current Fusion view)

For each plate size and frame recess the script sets the `plate_total_width`
and `frame_recess` user parameters, lets Fusion rebuild, meshes the
size-dependent parts, then puts both parameters back. Nothing else in the
design is changed, and the document is not saved.

Frame recess and the bottom spacer: the plate can't be thinner than the
hanger hardware, so its front face sits at least `hanger_depth + clearance`
from the wall. For a frame with a shallower recess the script builds the plate
at that minimum depth (it never sets `frame_recess` below it) and adds two
BottomSpacers. They glue to the backboard like the plate and reach the wall,
so the picture hangs parallel to the wall. Frames with a deeper recess rest on
their own back edge and need no spacers.

Every mesh is welded and checked: each edge must be shared by exactly two
triangles and the enclosed volume must be positive. A part that fails the
check is reported and not written.
"""

import math
import os
import struct
import traceback
import zipfile

import adsk.core
import adsk.fusion

# ---------------------------------------------------------------- settings --

# Outer edge-to-edge plate widths to export (the `plate_total_width` values).
PLATE_WIDTHS_MM = [100, 150, 200, 250]

# Frame recess depths to export (the `frame_recess` values): the distance from
# the back edge of the frame to the backboard. None keeps the value currently
# set in the design. Example: [0, 3, 7.1, 10]
FRAME_RECESSES_MM = None

# Clamp screws in each combined 3MF (6 are used, the rest are spares).
SCREWS_PER_SET = 8
SPACERS_PER_SET = 2

# Print bed used for laying out the combined 3MF files.
BED_SIZE_MM = 250.0          # square bed
BED_MARGIN_MM = 3.0
PART_GAP_MM = 5.0

# Mesh fineness. Modeled threads need a fine mesh.
MESH_QUALITY = adsk.fusion.TriangleMeshQualityOptions.VeryHighQualityTriangleMesh

EXPORT_F3D = True
SAVE_PREVIEW_IMAGE = True

# Show a summary dialog at the end (turn off when running unattended).
SHOW_MESSAGE_BOX = True

# How each component is laid on the bed. Every part is thin along the design's
# X axis (out from the wall), so each one is printed with a large flat face down:
#   'back_down'  - the wall side (smallest X) on the bed
#   'front_down' - the frame side (largest X) on the bed
# (component name, file stem, orientation, copies per set)
SHARED_PARTS = [
    ('HorizontalSliderLeft', 'horizontal-slider-left', 'back_down', 1),
    ('HorizontalSliderRight', 'horizontal-slider-right', 'back_down', 1),
    ('VerticalSlider', 'vertical-slider', 'front_down', 2),
    ('ClampScrew', 'clamp-screw', 'back_down', SCREWS_PER_SET),
]
CLEAT_PART = ('WallCleat', 'wall-cleat', 'back_down', 1)
PLATE_PART = ('FramePlate', 'frame-plate', 'back_down', 1)
SPACER_PART = ('BottomSpacer', 'bottom-spacer', 'back_down', SPACERS_PER_SET)

WIDTH_PARAM = 'plate_total_width'
RECESS_PARAM = 'frame_recess'


# ------------------------------------------------------------------ paths --

def project_dir():
    """The "Picture Frame Hanger" folder: two levels above this script's folder."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def fmt_mm(value):
    """10.0 -> '10', 7.1 -> '7.1'."""
    text = ('%.2f' % value).rstrip('0').rstrip('.')
    return text if text not in ('', '-0') else '0'


def usable_bed():
    return BED_SIZE_MM - 2 * BED_MARGIN_MM


# ------------------------------------------------------------------- mesh --

class Mesh:
    """Welded triangle mesh in millimetres."""

    def __init__(self, name, vertices, triangles):
        self.name = name
        self.vertices = vertices      # list of (x, y, z)
        self.triangles = triangles    # list of (i, j, k)

    def bounds(self):
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        zs = [v[2] for v in self.vertices]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def size(self):
        lo, hi = self.bounds()
        return tuple(hi[k] - lo[k] for k in range(3))

    def volume(self):
        total = 0.0
        verts = self.vertices
        for i, j, k in self.triangles:
            ax, ay, az = verts[i]
            bx, by, bz = verts[j]
            cx, cy, cz = verts[k]
            total += (ax * (by * cz - bz * cy)
                      - ay * (bx * cz - bz * cx)
                      + az * (bx * cy - by * cx))
        return total / 6.0

    def edge_problems(self):
        """(edges used once, edges used more than twice)."""
        counts = {}
        for tri in self.triangles:
            for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
                key = (a, b) if a < b else (b, a)
                counts[key] = counts.get(key, 0) + 1
        open_edges = sum(1 for n in counts.values() if n == 1)
        non_manifold = sum(1 for n in counts.values() if n > 2)
        return open_edges, non_manifold

    def transformed(self, func):
        return Mesh(self.name, [func(v) for v in self.vertices], self.triangles)

    def moved_to_origin(self):
        lo, _ = self.bounds()
        return self.transformed(lambda v: (v[0] - lo[0], v[1] - lo[1], v[2] - lo[2]))


def mesh_body(body, name):
    """Mesh a BRep body, weld the per-face meshes and return a Mesh in mm."""
    calc = body.meshManager.createMeshCalculator()
    calc.setQuality(MESH_QUALITY)
    tri_mesh = calc.calculate()
    coords = tri_mesh.nodeCoordinatesAsDouble
    indices = tri_mesh.nodeIndices

    # Fusion meshes each face separately; merge nodes that share a position.
    weld = {}
    remap = []
    vertices = []
    for n in range(tri_mesh.nodeCount):
        x, y, z = coords[3 * n] * 10.0, coords[3 * n + 1] * 10.0, coords[3 * n + 2] * 10.0
        key = (round(x * 1000.0), round(y * 1000.0), round(z * 1000.0))  # 0.001 mm grid
        idx = weld.get(key)
        if idx is None:
            idx = len(vertices)
            weld[key] = idx
            vertices.append((x, y, z))
        remap.append(idx)

    triangles = []
    for t in range(tri_mesh.triangleCount):
        i, j, k = remap[indices[3 * t]], remap[indices[3 * t + 1]], remap[indices[3 * t + 2]]
        if i != j and j != k and k != i:
            triangles.append((i, j, k))

    mesh = Mesh(name, vertices, triangles)
    if mesh.volume() < 0:
        mesh.triangles = [(i, k, j) for i, j, k in mesh.triangles]
    return mesh


def orient_for_print(mesh, orientation):
    """Turn a design-space mesh so its flat side is on the bed (Z = 0).

    Both mappings are proper rotations, so the part is never mirrored.
    The longer footprint side is laid along the bed's X axis.
    """
    if orientation == 'back_down':
        rotated = mesh.transformed(lambda v: (v[1], v[2], v[0]))
    elif orientation == 'front_down':
        rotated = mesh.transformed(lambda v: (-v[1], v[2], -v[0]))
    else:
        raise ValueError('Unknown orientation: %s' % orientation)
    sx, sy, _ = rotated.size()
    if sy > sx:
        rotated = rotated.transformed(lambda v: (-v[1], v[0], v[2]))
    return rotated.moved_to_origin()


def check_mesh(mesh):
    """Return a list of problems (empty when the mesh is printable)."""
    problems = []
    if not mesh.triangles:
        problems.append('no triangles')
        return problems
    open_edges, non_manifold = mesh.edge_problems()
    if open_edges:
        problems.append('%d open edges' % open_edges)
    if non_manifold:
        problems.append('%d non-manifold edges' % non_manifold)
    if mesh.volume() <= 0:
        problems.append('non-positive volume')
    return problems


def max_diagonal_length(width):
    """Longest part of this width that fits the bed laid corner to corner."""
    return usable_bed() * math.sqrt(2.0) - width


# ---------------------------------------------------------------- writers --

def write_stl(mesh, path):
    verts = mesh.vertices
    with open(path, 'wb') as handle:
        header = ('PictureFrameHanger %s' % mesh.name).encode('ascii', 'replace')[:80]
        handle.write(header.ljust(80, b' '))
        handle.write(struct.pack('<I', len(mesh.triangles)))
        for i, j, k in mesh.triangles:
            a, b, c = verts[i], verts[j], verts[k]
            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            handle.write(struct.pack('<12fH', nx / length, ny / length, nz / length,
                                     a[0], a[1], a[2], b[0], b[1], b[2],
                                     c[0], c[1], c[2], 0))


def plan_beds(items):
    """Lay (mesh, copies) out on as few beds as practical.

    Returns a list of beds; each bed is a list of (mesh, x, y, angle_degrees)
    where the mesh (already at the origin) is rotated about Z by the angle and
    then moved by (x, y). Parts longer than the bed share a diagonal bed
    (side by side along the diagonal); everything else is shelf-packed.
    Raises ValueError for a part that cannot fit at all.
    """
    usable = usable_bed()
    long_parts, short_parts = [], []
    for mesh, copies in items:
        sx, sy, _ = mesh.size()
        for _ in range(copies):
            if sx <= usable and sy <= usable:
                short_parts.append(mesh)
            elif sx <= max_diagonal_length(sy):
                long_parts.append(mesh)
            else:
                raise ValueError('%s (%.0f x %.0f mm) does not fit a %g mm bed, even diagonally.'
                                 % (mesh.name, sx, sy, BED_SIZE_MM))

    beds = []

    # Diagonal beds: stack long parts side by side, rotate the stack 45 degrees.
    long_parts.sort(key=lambda m: m.size()[0], reverse=True)
    while long_parts:
        group, offsets, width = [], [], 0.0
        for mesh in list(long_parts):
            sx, sy, _ = mesh.size()
            new_width = width + (PART_GAP_MM if group else 0.0) + sy
            length = max([m.size()[0] for m in group] + [sx])
            if group and (length + new_width) / math.sqrt(2.0) > usable:
                continue
            offsets.append(width + (PART_GAP_MM if group else 0.0))
            group.append(mesh)
            width = new_width
            long_parts.remove(mesh)
        length = max(m.size()[0] for m in group)
        c = math.sqrt(0.5)
        # Rotate the stack's local frame by 45 degrees and centre it on the bed.
        centre_x, centre_y = length / 2.0, width / 2.0
        shift_x = BED_SIZE_MM / 2.0 - (centre_x * c - centre_y * c)
        shift_y = BED_SIZE_MM / 2.0 - (centre_x * c + centre_y * c)
        bed = []
        for mesh, offset in zip(group, offsets):
            bed.append((mesh, shift_x - offset * c, shift_y + offset * c, 45.0))
        beds.append(bed)

    # Shelf beds for everything else.
    short_parts.sort(key=lambda m: (m.size()[1], m.size()[0]), reverse=True)
    bed, x, y, row_height = [], BED_MARGIN_MM, BED_MARGIN_MM, 0.0
    for mesh in short_parts:
        sx, sy, _ = mesh.size()
        if x > BED_MARGIN_MM and x + sx > BED_MARGIN_MM + usable:
            x = BED_MARGIN_MM
            y += row_height + PART_GAP_MM
            row_height = 0.0
        if y + sy > BED_MARGIN_MM + usable:
            beds.append(bed)
            bed, x, y, row_height = [], BED_MARGIN_MM, BED_MARGIN_MM, 0.0
        bed.append((mesh, x, y, 0.0))
        x += sx + PART_GAP_MM
        row_height = max(row_height, sy)
    if bed:
        beds.append(bed)
    return beds


def write_3mf(placements, path, title):
    objects = []
    object_ids = {}
    for mesh, _, _, _ in placements:
        if id(mesh) not in object_ids:
            object_ids[id(mesh)] = len(objects) + 1
            objects.append(mesh)

    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n',
             '<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n',
             '<metadata name="Title">%s</metadata>\n' % title,
             '<resources>\n']
    for mesh in objects:
        parts.append('<object id="%d" type="model" name="%s"><mesh><vertices>\n'
                     % (object_ids[id(mesh)], mesh.name))
        parts.extend('<vertex x="%.4f" y="%.4f" z="%.4f"/>\n' % v for v in mesh.vertices)
        parts.append('</vertices><triangles>\n')
        parts.extend('<triangle v1="%d" v2="%d" v3="%d"/>\n' % t for t in mesh.triangles)
        parts.append('</triangles></mesh></object>\n')
    parts.append('</resources>\n<build>\n')
    for mesh, x, y, angle in placements:
        # 3MF transforms use row vectors: [x y z 1] * M.
        cos_a, sin_a = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        parts.append('<item objectid="%d" transform="%.6f %.6f 0 %.6f %.6f 0 0 0 1 %.4f %.4f 0"/>\n'
                     % (object_ids[id(mesh)], cos_a, sin_a, -sin_a, cos_a, x, y))
    parts.append('</build>\n</model>\n')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" '
        'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        '</Types>\n')
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        '</Relationships>\n')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', content_types)
        archive.writestr('_rels/.rels', rels)
        archive.writestr('3D/3dmodel.model', ''.join(parts))


def write_set(root_dir, title, items, report):
    """Write one combined 3MF per bed for a set of parts."""
    try:
        beds = plan_beds(items)
    except ValueError as error:
        report.append('  3MF skipped: %s' % error)
        return
    for number, bed in enumerate(beds, 1):
        name = title if len(beds) == 1 else '%s - bed %d of %d' % (title, number, len(beds))
        write_3mf(bed, os.path.join(root_dir, name + '.3mf'), name)
        diagonal = ' (laid diagonally)' if any(p[3] for p in bed) else ''
        report.append('  %s.3mf: %d parts%s' % (name, len(bed), diagonal))


# ------------------------------------------------------------------ design --

def single_body(design, component_name):
    comp = design.allComponents.itemByName(component_name)
    if comp is None:
        raise RuntimeError('Component "%s" not found in the design.' % component_name)
    # Hidden bodies are exported too: hiding a part in the viewport is common.
    bodies = [b for b in comp.bRepBodies if b.isSolid]
    if len(bodies) != 1:
        raise RuntimeError('Component "%s" should have exactly one solid body, found %d.'
                           % (component_name, len(bodies)))
    return bodies[0]


def timeline_errors(design):
    errors = []
    for i in range(design.timeline.count):
        item = design.timeline.item(i)
        if item.healthState == adsk.fusion.FeatureHealthStates.ErrorFeatureHealthState:
            errors.append('%s: %s' % (item.name, item.errorOrWarningMessage))
    return errors


def param(design, name):
    p = design.userParameters.itemByName(name)
    if p is None:
        raise RuntimeError('User parameter "%s" not found.' % name)
    return p


def mm_value(design, name):
    return param(design, name).value * 10.0


def export_part(design, spec, stl_dir, stl_name, report, written):
    """Mesh, check and write one part. `written` caches files already written."""
    if stl_name in written:
        return written[stl_name]
    comp_name, _, orientation, _ = spec
    mesh = orient_for_print(mesh_body(single_body(design, comp_name), comp_name), orientation)
    problems = check_mesh(mesh)
    sx, sy, sz = mesh.size()
    if problems:
        report.append('  FAILED %s: %s (not written)' % (stl_name, ', '.join(problems)))
        mesh = None
    else:
        write_stl(mesh, os.path.join(stl_dir, stl_name))
        report.append('  %s: %.1f x %.1f x %.2f mm, %d triangles'
                      % (stl_name, sx, sy, sz, len(mesh.triangles)))
    written[stl_name] = mesh
    return mesh


def export_all(app):
    design = adsk.fusion.Design.cast(app.activeProduct)
    if design is None:
        raise RuntimeError('Open the PictureFrameHanger design first.')
    if design.timeline.markerPosition != design.timeline.count:
        raise RuntimeError('Move the timeline marker to the end before exporting.')
    errors = timeline_errors(design)
    if errors:
        raise RuntimeError('The design has errors:\n' + '\n'.join(errors))

    root_dir = project_dir()
    stl_dir = os.path.join(root_dir, 'STLs')
    source_dir = os.path.join(root_dir, 'Source')
    design_dir = os.path.join(root_dir, 'Design')
    for folder in (stl_dir, source_dir, design_dir):
        os.makedirs(folder, exist_ok=True)

    report = ['Output folder: %s' % root_dir, 'Bed: %g x %g mm' % (BED_SIZE_MM, BED_SIZE_MM), '']
    written = {}

    width_param = param(design, WIDTH_PARAM)
    recess_param = param(design, RECESS_PARAM)
    original_width = width_param.expression
    original_recess = recess_param.expression
    recesses = FRAME_RECESSES_MM if FRAME_RECESSES_MM is not None else [round(recess_param.value * 10.0, 3)]
    minimum_depth = mm_value(design, 'hanger_depth') + mm_value(design, 'clearance')
    has_spacer = design.allComponents.itemByName(SPACER_PART[0]) is not None

    report.append('Same for every size:')
    shared = []
    for spec in SHARED_PARTS:
        mesh = export_part(design, spec, stl_dir, spec[1] + '.stl', report, written)
        if mesh is not None:
            shared.append((mesh, spec[3]))
    shared_ok = len(shared) == len(SHARED_PARTS)

    # Spacers are always exported on their own, so they can be printed for any
    # shallow frame without re-running the export with a smaller recess.
    if has_spacer:
        spacer = export_part(design, SPACER_PART, stl_dir, SPACER_PART[1] + '.stl', report, written)
        if spacer is not None:
            write_set(root_dir, 'Picture Frame Hanger - bottom spacers',
                      [(spacer, SPACER_PART[3])], report)

    try:
        for recess in recesses:
            # Shallow frames get the thinnest plate plus spacers; the model is
            # never asked for a plate thinner than the hardware.
            plate_depth = max(recess, minimum_depth)
            needs_spacers = recess < minimum_depth - 1e-6
            recess_param.expression = '%s mm' % fmt_mm(plate_depth)
            for width in PLATE_WIDTHS_MM:
                width_param.expression = '%s mm' % fmt_mm(width)
                report.append('')
                report.append('%smm plate, %smm frame recess:' % (fmt_mm(width), fmt_mm(recess)))
                errors = timeline_errors(design)
                if errors:
                    report.append('  FAILED: design errors: %s' % '; '.join(errors))
                    continue
                set_items = list(shared)
                ok = shared_ok

                cleat_length = mm_value(design, 'cleat_length')
                cleat = export_part(design, CLEAT_PART, stl_dir,
                                    'wall-cleat-%smm.stl' % fmt_mm(cleat_length), report, written)
                ok = ok and cleat is not None
                if cleat is not None:
                    set_items.append((cleat, CLEAT_PART[3]))
                    if cleat.size()[0] > usable_bed():
                        report.append('  NOTE: the cleat is longer than the bed, so it is laid diagonally.')
                spacing = mm_value(design, 'hanger_spacing')
                max_spacing = cleat_length - mm_value(design, 'slider_length')
                if spacing > max_spacing + 1e-6:
                    report.append('  WARNING: hanger spacing %.1f mm is more than the %s mm cleat '
                                  'allows (%.1f mm).' % (spacing, fmt_mm(cleat_length), max_spacing))

                plate = export_part(design, PLATE_PART, stl_dir,
                                    'frame-plate-%smm-depth-%smm.stl' % (fmt_mm(width), fmt_mm(plate_depth)),
                                    report, written)
                ok = ok and plate is not None
                if plate is not None:
                    set_items.append((plate, PLATE_PART[3]))
                    if abs(plate.size()[0] - width) > 0.05:
                        report.append('  WARNING: plate measures %.2f mm wide, expected %s mm.'
                                      % (plate.size()[0], fmt_mm(width)))
                    if abs(plate.size()[2] - (plate_depth - mm_value(design, 'clearance'))) > 0.02:
                        report.append('  WARNING: plate is %.2f mm thick, expected %.2f mm '
                                      '(frame_recess - clearance).'
                                      % (plate.size()[2], plate_depth - mm_value(design, 'clearance')))

                if needs_spacers:
                    if not has_spacer:
                        report.append('  WARNING: this frame needs bottom spacers, but there is '
                                      'no %s component.' % SPACER_PART[0])
                    else:
                        spacer = export_part(design, SPACER_PART, stl_dir, SPACER_PART[1] + '.stl',
                                             report, written)
                        ok = ok and spacer is not None
                        if spacer is not None:
                            set_items.append((spacer, SPACER_PART[3]))
                            # The spacer spans backboard to wall: the plate's thickness
                            # (wall gap ignored) up to the full plate depth.
                            thickness = spacer.size()[2]
                            if not (minimum_depth - mm_value(design, 'clearance') - 0.02
                                    <= thickness <= minimum_depth + 0.02):
                                report.append('  WARNING: spacer is %.2f mm thick; the backboard sits '
                                              '%.2f mm from the wall.' % (thickness, minimum_depth))

                if not ok:
                    report.append('  3MF skipped: a part failed its mesh check.')
                    continue
                title = 'Picture Frame Hanger - %smm plate - %smm recess' % (fmt_mm(width), fmt_mm(recess))
                write_set(root_dir, title, set_items, report)
    finally:
        width_param.expression = original_width
        recess_param.expression = original_recess

    report.append('')
    if EXPORT_F3D:
        f3d_path = os.path.join(source_dir, 'PictureFrameHanger.f3d')
        options = design.exportManager.createFusionArchiveExportOptions(f3d_path)
        design.exportManager.execute(options)
        report.append('Fusion archive: Source/PictureFrameHanger.f3d')
    if SAVE_PREVIEW_IMAGE and app.activeViewport:
        app.activeViewport.saveAsImageFile(os.path.join(design_dir, 'assembly-preview.png'), 1600, 1000)
        report.append('Preview image: Design/assembly-preview.png')
    builder = os.path.join(source_dir, 'build_makerworld_scad.py')
    if os.path.exists(builder):
        # Re-embed the new plate meshes in the MakerWorld SCAD.
        try:
            namespace = {'__file__': builder, '__name__': 'build_makerworld_scad'}
            with open(builder, encoding='utf-8') as f:
                exec(compile(f.read(), builder, 'exec'), namespace)
            namespace['main']()
            report.append('MakerWorld SCAD: Source/frame-plate-makerworld.scad')
        except Exception as error:
            report.append('WARNING: could not rebuild frame-plate-makerworld.scad: %s' % error)
    report.append('Parameters restored: %s = %s, %s = %s'
                  % (WIDTH_PARAM, original_width, RECESS_PARAM, original_recess))
    return report


def run(_context):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        report = export_all(app)
        text = '\n'.join(report)
        print(text)
        if SHOW_MESSAGE_BOX and ui:
            ui.messageBox(text, 'Picture Frame Hanger export')
    except Exception:
        text = 'Export failed:\n' + traceback.format_exc()
        print(text)
        if SHOW_MESSAGE_BOX and ui:
            ui.messageBox(text, 'Picture Frame Hanger export')
        raise
