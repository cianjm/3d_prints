// Picture Frame Hanger - custom frame plate
//
// Takes a frame plate exported from Fusion (the thinnest version, for a
// 7.1 mm frame recess) and:
//   * thickens it for deeper frame recesses, the same way Fusion does
//     (only the backboard side grows; the slider seats are untouched and
//     the top rabbet stays 2.75 mm deep);
//   * cuts notches into the top edge for the metal pegs that hold a
//     frame's backboard in place.
//
// Run export_picture_frame_hanger.py in Fusion first: it writes the plate
// STLs this file imports from ../STLs/.
//
// Datum (as exported): wall face on the bed at Z = 0, plate width along X
// from 0, plate height along Y from 0 with the top edge at Y = plate_height.

/* [Plate] */
// Plate width (mm); must be one of the exported sizes.
plate_width = 100; // [100, 150, 200, 250]
// Depth behind the frame, from the backboard to the back of the frame (mm). The plate is this minus 0.25 mm thick. Below 7.1 mm, print the bottom spacers instead.
frame_recess_depth = 7.1; // [7.1:0.05:50]

/* [Peg notches] */
// Peg positions in mm from the plate centre, separated by commas. Look at the back of the picture (face down, top edge away from you): negative = left of centre, positive = right. Leave empty for no notches.
peg_notch_positions = "";
// Notch width across the plate (mm).
peg_notch_width = 6; // [3:0.5:10]
// Notch length down from the top edge (mm). The slider seats start 12 mm down; the maximum leaves at least 1 mm above them.
peg_notch_length = 9; // [4:0.5:11]

/* [Hidden] */
base_recess = 7.1;      // Fusion frame_recess the imported STLs were exported at
clearance = 0.25;       // wall gap behind the plate, from Fusion
base_thickness = base_recess - clearance;   // 6.85
plate_height = 31.7929; // Y size of the exported plate
rabbet_height = 8;      // rabbet along the top edge, backboard side
rabbet_depth = 2.75;
band_top = base_thickness - rabbet_depth;   // 4.1, rabbet band's back face
rabbet_floor_y = plate_height - rabbet_height;
seat_top_y = plate_height - 12;  // top of the slider seats (Fusion's 12 mm band)
min_seat_wall = 1;     // plate left between a notch and a seat (mm)
// Thickening stretches the plate from a Z level up to its back face, over
// a range where the cross-section doesn't change, so it matches Fusion's
// extrude exactly:
main_stretch_z = 5.5;   // main body: seat chamfers end at Z = 5.15
band_stretch_z = 1.5;   // rabbet band: solid from Z = 0 to band_top
overlap = 0.5;          // overlap between pieces, inside those ranges

extra = frame_recess_depth - base_recess;
thickness = base_thickness + extra;
stl_path = str("../STLs/frame-plate-", plate_width, "mm-depth-", base_recess, "mm.stl");

// ---- peg list parsing (the Customizer can't hold a list of any length) ----

function _split(s, i = 0, cur = "", acc = []) =
    i >= len(s) ? (cur == "" ? acc : concat(acc, [cur]))
    : let(c = s[i])
      (c == "," || c == " " || c == ";")
        ? _split(s, i + 1, "", cur == "" ? acc : concat(acc, [cur]))
        : _split(s, i + 1, str(cur, c), acc);

// frac = 0 before the decimal point, else the place of the next digit.
function _num(t, i = 0, v = 0, frac = 0, neg = false) =
    i >= len(t) ? (neg ? -v : v)
    : let(c = t[i], d = ord(c) - 48)
      (i == 0 && c == "-") ? _num(t, 1, 0, 0, true)
    : (i == 0 && c == "+") ? _num(t, 1, 0, 0, false)
    : c == "." ? assert(frac == 0, str("Bad peg position: ", t)) _num(t, i + 1, v, 1, neg)
    : assert(d >= 0 && d <= 9, str("Bad peg position: ", t))
      frac == 0 ? _num(t, i + 1, v * 10 + d, 0, neg)
                : _num(t, i + 1, v + d / pow(10, frac), frac + 1, neg);

pegs = [for (t = _split(peg_notch_positions)) _num(t)];

// ---- checks ----

assert(frame_recess_depth >= base_recess - 1e-6,
       str("frame_recess_depth must be at least ", base_recess, " mm; use the bottom spacers for shallower frames."));
for (p = pegs)
    assert(abs(p) <= plate_width / 2,
           str("Peg at ", p, " mm is off the ", plate_width, " mm plate."));
assert(peg_notch_width >= 3 && peg_notch_width <= 10, "peg_notch_width must be 3 to 10 mm.");
assert(peg_notch_length >= 4 && peg_notch_length <= plate_height - seat_top_y - min_seat_wall + 1e-6,
       str("peg_notch_length must be 4 to ", plate_height - seat_top_y - min_seat_wall, " mm."));

echo(str("Plate ", plate_width, " mm wide, ", thickness, " mm thick, for a ", frame_recess_depth, " mm frame recess"));
echo(str("Peg notches (mm from centre, viewed from the back of the picture): ", pegs));

// ---- geometry ----

module base_plate() { import(stl_path, convexity = 10); }

module region(y0, y1, z0, z1) {
    intersection() {
        base_plate();
        translate([-1, y0, z0]) cube([plate_width + 2, y1 - y0, z1 - z0]);
    }
}

// The part of the plate between y0 and y1, with everything from z0 up to
// its back face at `top` scaled in Z so that face moves up by `by`. The
// cross-section must be constant from z0 to top. Scaling keeps every wall
// in place in X and Y, so the two pieces line up exactly.
module stretched(y0, y1, z0, top, by) {
    union() {
        region(y0, y1, -1, z0 + overlap);
        translate([0, 0, z0]) scale([1, 1, (top - z0 + by) / (top - z0)])
            translate([0, 0, -z0]) region(y0, y1, z0, base_thickness + 1);
    }
}

module thick_plate() {
    if (extra < 1e-6) {
        base_plate();
    } else {
        union() {
            // Main body. The strip of rabbet band it includes sits below
            // main_stretch_z, so it isn't stretched; the band piece covers it.
            stretched(-1, rabbet_floor_y + overlap, main_stretch_z, base_thickness, extra);
            // Rabbet band. The strip of main body it includes gets stretched
            // too far, so clip it to just above the new band face: what's
            // left is inside the main body piece.
            intersection() {
                stretched(rabbet_floor_y - overlap, plate_height + 1, band_stretch_z, band_top, extra);
                translate([-1, -1, -1]) cube([plate_width + 2, plate_height + 2, band_top + extra + overlap + 1]);
            }
        }
    }
}

// Looking at the back of the picture you see the plate's wall face, which
// is the face on the bed (viewed from below), so "left" in that view is +X
// here and a negative peg position moves the notch towards +X.
difference() {
    thick_plate();
    for (p = pegs)
        translate([plate_width / 2 - p - peg_notch_width / 2, plate_height - peg_notch_length, -1])
            cube([peg_notch_width, peg_notch_length + 1, thickness + 2]);
}
