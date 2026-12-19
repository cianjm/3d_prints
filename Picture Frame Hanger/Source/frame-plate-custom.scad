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
frame_recess = 7.1; // [7.1:0.05:40]

/* [Peg notches] */
// Peg positions in mm from the plate centre, separated by commas. Look at the back of the picture (face down, top edge away from you): negative = left of centre, positive = right. Leave empty for no notches.
peg_notches = "";

/* [Hidden] */
notch_width = 6;        // across the plate (mm)
notch_length = 9;       // down from the top edge (mm)
base_recess = 7.1;      // frame_recess the imported STLs were exported at
clearance = 0.25;       // wall gap behind the plate, from Fusion
base_thickness = base_recess - clearance;   // 6.85
plate_height = 31.7929; // Y size of the exported plate
rabbet_height = 8;      // rabbet along the top edge, backboard side
rabbet_depth = 2.75;
// Thickening stretches the plate inside Z ranges where its cross-section
// doesn't change, so it matches Fusion's extrude exactly:
main_span = [5.5, 6.5]; // main body: seat chamfers end at Z = 5.15, top at 6.85
band_span = [1.5, 3.5]; // rabbet band: solid from Z = 0 to 4.1
// The two are split 1 mm below the rabbet floor, where the plate is solid
// through its full thickness (the seats end 4 mm lower).
split_y = plate_height - rabbet_height - 1;
eps = 0.01;

extra = frame_recess - base_recess;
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

pegs = [for (t = _split(peg_notches)) _num(t)];

// ---- checks ----

assert(frame_recess >= base_recess - 1e-6,
       str("frame_recess must be at least ", base_recess, " mm; use the bottom spacers for shallower frames."));
for (p = pegs)
    assert(abs(p) <= plate_width / 2,
           str("Peg at ", p, " mm is off the ", plate_width, " mm plate."));

echo(str("Plate ", plate_width, " mm wide, ", thickness, " mm thick, for a ", frame_recess, " mm frame recess"));
echo(str("Peg notches (mm from centre, viewed from the back of the picture): ", pegs));

// ---- geometry ----

module base_plate() { import(stl_path, convexity = 10); }

// The part of the plate between y0 and y1, made `by` thicker by stretching
// the Z range span = [z0, z1], where its cross-section must be constant.
// Only translate and scale are used, so the walls of the three pieces line
// up exactly and the union stays clean.
module stretched(y0, y1, span, by) {
    module region(z0, z1) {
        intersection() {
            base_plate();
            translate([-1, y0, z0]) cube([plate_width + 2, y1 - y0, z1 - z0]);
        }
    }
    z0 = span[0];
    z1 = span[1];
    union() {
        region(-1, z1);
        translate([0, 0, z0]) scale([1, 1, (z1 - z0 + by) / (z1 - z0)])
            translate([0, 0, -z0]) region(z0, z1);
        translate([0, 0, by]) region(z0, base_thickness + 1);
    }
}

module thick_plate() {
    if (extra < 1e-6) {
        base_plate();
    } else {
        union() {
            stretched(-1, split_y + eps, main_span, extra);
            stretched(split_y - eps, plate_height + 1, band_span, extra);
        }
    }
}

// Looking at the back of the picture you see the plate's wall face, which
// is the face on the bed (viewed from below), so "left" in that view is +X
// here and a negative peg position moves the notch towards +X.
difference() {
    thick_plate();
    for (p = pegs)
        translate([plate_width / 2 - p - notch_width / 2, plate_height - notch_length, -1])
            cube([notch_width, notch_length + 1, thickness + 2]);
}
