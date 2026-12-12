// =====================================================================
// 42 BioTech — BioScan-1 / single-dish rig  v11
// Backlight box + column + ESP32-CAM slider + DHT11 holder + cable parts
// Parametric, OpenSCAD.
//
// part = "box"       light box tray: floor, walls, diffuser ledge,
//                    column socket, cable hole, electronics shelf
// part = "lid"       solid top plate with dish recess + light window (lifts off)
// part = "diffuser"  optional test diffuser plate (print in white PLA/PETG)
// part = "column"    column with cable groove (print lying on its side)
// part = "slider"    collar + arm + ESP32-CAM cradle with lens seat
// part = "camtest"   cradle only: quick fit test for the board and lens seat
// part = "dht"       DHT11 module holder on a collar
// part = "clip"      cable ring for the column groove (print 2-3)
// part = "powerbox"  enclosure for BEC + MOSFET module, sits on the box shelf
// part = "powerlid"  its lid (friction fit, vent slots)
// part = "all"       assembly preview (not for printing)
//
//   openscad -D 'part="box"' -o box.stl bioscan_esp32cam_stand.scad
//
// Camera cradle: snug side walls (27.2 mm) follow "ESP32-CAM Focus Adjustment
// Helper" by AndyGadget (https://www.thingiverse.com/thing:5027224, CC BY).
// v8: lens seat stack (8.1 mm square grip, wrench snap ring, PCB height, far-end pad,
// lens 9.0 mm from the board end) taken from "ESP32-CAM Lens Focus Plate and
// Clip-on Wrench" by PBCharlie (https://makerworld.com/models/3497749, CC BY-NC:
// non-commercial use only, keep this attribution if you share the file).
//
// All default sizes are TYPICAL values, not measured on your parts.
// Measure: glass dish lid OD, ESP32-CAM board, DHT11 module, M3 nut.
// =====================================================================

part = "all";
$fn = 96;

// ---------- Glass Petri dish ----------
dish_od        = 100;   // lid outer diameter (outer step of the recess) - MEASURE
dish_base_d    = 95;    // dish bottom outer diameter (centering seat)
base_gap       = 1.0;   // radial gap around the dish bottom
base_depth     = 1.5;   // centering seat depth below the outer step
dish_h         = 20;    // dish height with lid (preview only)
pocket_gap     = 1.5;   // radial gap in the pocket
window_d       = 86;    // light window under the dish

// ---------- Light box ----------
wall           = 2.4;   // box wall
floor_t        = 2.4;   // box floor
inner          = 116;   // inner size X = Y (diffuser sheet size = inner - 1)
led_gap        = 30;    // LED floor -> diffuser distance (more = more even light)
ledge_w        = 6;     // ledge the diffuser rests on
lid_ledge_w    = 2.5;   // upper ledge the lid rests on
diff_max_t     = 3;     // max diffuser thickness (space between the two ledges)
lid_t          = 8;     // lid plate thickness (solid, prints face up, no supports)
pocket_depth   = 4;     // dish recess depth in the lid
lid_fit        = 0.4;   // gap lid <-> walls
cable_hole_d   = 7;     // LED / power cable hole

// ---------- Column ----------
col_w          = 20;    // along X
col_d          = 12;    // along Y
col_len        = 240;   // total length (bottom sits on the floor)
sock_depth     = 25;    // socket depth
sock_wall      = 4;
fit            = 0.4;   // column <-> socket/collar gap per side
groove_w       = 7;     // cable groove on the back (+X) face
groove_d       = 5;

// ---------- M3 ----------
m3_d           = 3.4;
m3_nut_w       = 5.8;
m3_nut_t       = 2.8;

// ---------- Slider / ESP32-CAM ----------
collar_wall    = 4;
collar_h       = 28;
board_w        = 27.0;  // ESP32-CAM width
board_l        = 40.5;  // ESP32-CAM length
side_fit       = 0.1;   // snug fit between side walls (27.2 like the reference jig)
end_fit        = 0.25;  // gap at each end of the board
lens_from_end  = 9.0;   // lens centre -> nearest board end (from board-plate.stl, MakerWorld)
// Lens seat copied from "ESP32-CAM Lens Focus Plate and Clip-on Wrench" (PBCharlie,
// MakerWorld 3497749, CC BY-NC): 8.1 mm square grips the lens holder, snap ring for
// the clip-on wrench, PCB 7.3 mm above the ring end, lens hood 8 mm from the PCB.
lens_grip      = 8.1;   // square that grips the lens holder (stops it turning)
lens_lead      = 8.5;   // lead-in size at the top of the collar
collar_t       = 0.9;   // collar above the floor (lead-in 8.5 -> 8.1)
ring_h         = 0;     // snap ring for the MakerWorld wrench: 2.2 = on, 0 = off (v9: off,
                        // lens sticks out ~2.9 mm below the floor for the flat wrenches)
ring_lip_d     = 12.4;  // ring lip (outer end, 0.8 mm)
ring_d         = 12.0;
ring_lip_h     = 0.8;
ring_hole_d    = 9.0;   // round hole in the ring for the lens hood
plate_t        = 1.6;   // floor above the ring
groove_r       = 8.3;   // clearance for the wrench clips around the ring
pcb_above     = 3.5;   // PCB (camera side) above the floor top (MakerWorld plate)
pad_l          = 8;     // pad under the far end of the PCB
pad_w          = 12;
cradle_floor   = ring_h + plate_t;   // 1.6 without the ring, 3.8 with it
pcb_z          = cradle_floor + pcb_above;
cradle_wall    = 2.4;
cradle_wall_h  = 9;     // wall height above the floor
sd_notch_w     = 14;    // notch for the microSD card in the camera-end wall
arm_t          = 6;
arm_w          = 14;

// ---------- DHT11 module ----------
dht_w          = 12.5;  // module PCB width   - MEASURE
dht_l          = 28.5;  // module PCB length  - MEASURE
dht_t          = 1.8;   // PCB slot thickness
dht_arm        = 3;     // distance from column face toward the dish (keep sensor outside the dish)

// ---------- Electronics shelf (Arduino Nano etc., zip-ties) ----------
shelf_l        = 60;
shelf_d        = 28;
shelf_t        = 3;

// ================= derived =================
box_o      = inner + 2*wall;
ledge_z    = floor_t + led_gap;                       // diffuser rests here
lid_z      = ledge_z + diff_max_t;                    // lid underside (upper ledge top)
box_h      = lid_z + lid_t;                           // wall top = lid top (flush)
pocket_d   = dish_od + 2*pocket_gap;
diff_size  = inner - 2*lid_ledge_w - 1;               // diffuser sheet size
cin_w      = col_w + 2*fit;
cin_d      = col_d + 2*fit;
sock_o_w   = cin_w + 2*sock_wall;
sock_o_d   = cin_d + 2*sock_wall;
col_x      = box_o/2 + sock_o_w/2 - 0.01;             // column centre X (dish centre = 0,0)
lid_top    = box_h;
dish_z     = lid_top - pocket_depth - base_depth;

cout_w     = cin_w + 2*collar_wall;
cout_d     = cin_d + 2*collar_wall;
clamp_x    = m3_nut_t + 3;

pk_w       = board_w + 2*side_fit;
pk_l       = board_l + 2*end_fit;
cr_w       = pk_w + 2*cradle_wall;
cr_l       = pk_l + 2*cradle_wall;

assert(pocket_d + 8 <= inner - 2*lid_fit, "dish pocket too close to the lid edge - increase inner");
assert(window_d < inner - 2*ledge_w, "window larger than the diffuser opening");
assert(window_d + 6 <= dish_base_d, "window too big: dish bottom needs a rim to rest on");
assert(diff_size > inner - 2*ledge_w + 4, "diffuser would not rest on its ledge");

// ================= common: clamping collar =================
// Collar around the column, centre at (0,0), Z from 0 to h.
// Clamp screw M3 along +X with a nut slot from the top.
module collar_solid(h) {
    translate([-cout_w/2, -cout_d/2, 0]) cube([cout_w + clamp_x, cout_d, h]);
}
module collar_cut(h) {
    translate([-cin_w/2, -cin_d/2, -1]) cube([cin_w, cin_d, h + 2]);
    translate([0, 0, h/2]) rotate([0, 90, 0]) cylinder(d = m3_d, h = cout_w + clamp_x + 2);
    translate([cin_w/2 + 1.5, -m3_nut_w/2, h/2 - m3_nut_w/2 - 0.3])
        cube([m3_nut_t, m3_nut_w, h]);
}

// ================= box =================
module box() {
    difference() {
        union() {
            // tray
            translate([-box_o/2, -box_o/2, 0]) cube([box_o, box_o, box_h]);
            // column socket on +X
            translate([col_x - sock_o_w/2, -sock_o_d/2, 0])
                cube([sock_o_w, sock_o_d, sock_depth]);
            // electronics shelf on -Y wall
            translate([-shelf_l/2, -box_o/2 - shelf_d, 0]) shelf();
        }
        // cavity
        translate([-inner/2, -inner/2, floor_t]) cube([inner, inner, box_h]);
        // column hole + cross bolt (Y direction)
        translate([col_x - cin_w/2, -cin_d/2, -1]) cube([cin_w, cin_d, sock_depth + 2]);
        translate([col_x, 0, sock_depth/2]) rotate([90, 0, 0])
            cylinder(d = m3_d, h = sock_o_d + 2, center = true);
        // cable hole in the -Y wall, low, next to the shelf
        translate([shelf_l/2 + 8, -box_o/2 + wall + 1, floor_t + cable_hole_d/2 + 2])
            rotate([90, 0, 0]) cylinder(d = cable_hole_d, h = wall + 2);
        // finger notches to lift the lid
        for (s = [-1, 1])
            translate([0, s*(box_o/2 - wall/2), box_h - 2])
                cube([24, wall + 2, 5], center = true);
    }
    // two ledges with 45° undersides (print without supports):
    // lower one holds the diffuser, upper one holds the lid
    for (a = [0, 90, 180, 270]) rotate([0, 0, a]) {
        ledge_strip(ledge_z, ledge_w);
        ledge_strip(lid_z, lid_ledge_w);
    }
}

module ledge_strip(z_top, w) {
    // strip along one wall: flat top at z_top, 45° chamfer below
    translate([-inner/2, -inner/2, z_top])
        hull() {
            translate([0, 0, -0.01]) cube([inner, w, 0.01]);
            translate([0, 0, -w])    cube([inner, 0.01, 0.01]);
        }
}

module shelf() {
    // flat shelf with zip-tie slots + side gussets, attached to the wall
    difference() {
        cube([shelf_l, shelf_d + 0.01, shelf_t]);
        for (x = [10, shelf_l - 10], y = [6, shelf_d - 6])
            translate([x - 2, y - 1, -1]) cube([4, 2, shelf_t + 2]);   // 4x2 zip-tie slots
    }
    for (x = [0, shelf_l - 3])
        translate([x, shelf_d, shelf_t])
            hull() {
                cube([3, 0.01, 15]);
                translate([0, -12, 0]) cube([3, 0.01, 0.01]);
            }
}

// ================= lid =================
// Solid plate that drops inside the walls and rests on the upper ledge.
// Top is flush with the box. Print face up: no supports.
module lid() {
    s = inner - 2*lid_fit;
    difference() {
        translate([-s/2, -s/2, 0]) cube([s, s, lid_t]);
        // dish recess: outer step for the lid skirt
        translate([0, 0, lid_t - pocket_depth]) cylinder(d = pocket_d, h = pocket_depth + 1);
        // centering seat for the dish bottom (95 mm)
        translate([0, 0, lid_t - pocket_depth - base_depth])
            cylinder(d = dish_base_d + 2*base_gap, h = base_depth + 0.01);
        // light window
        translate([0, 0, -1]) cylinder(d = window_d, h = lid_t + 2);
        // two finger notches at the recess edge to lift the glass dish
        for (a = [45, 225]) rotate([0, 0, a])
            translate([pocket_d/2 - 4, -8, lid_t - pocket_depth]) cube([10, 16, pocket_depth + 1]);
    }
}

// ================= diffuser (optional test plate) =================
module diffuser(t = 0.8) {
    translate([-diff_size/2, -diff_size/2, 0]) cube([diff_size, diff_size, t]);
}

// ================= column =================
// Modelled standing; print lying on a 20 mm face.
module column() {
    difference() {
        translate([-col_w/2, -col_d/2, 0]) cube([col_w, col_d, col_len]);
        // cable groove on +Y face (clamp screws press on +X, not on the cables)
        translate([-groove_w/2, col_d/2 - groove_d, sock_depth + 2])
            cube([groove_w, groove_d + 1, col_len]);
        // cross-bolt hole for the socket
        translate([0, 0, sock_depth/2]) rotate([90, 0, 0])
            cylinder(d = m3_d, h = col_d + 2, center = true);
        // centre line on the dish-facing face (alignment)
        translate([-col_w/2 - 0.5, -0.5, sock_depth + 5]) cube([1, 1, col_len]);
    }
}

// ================= slider (ESP32-CAM) =================
// v8: camera faces DOWN. Stack = MakerWorld board-plate turned over:
// ring 0..2.2, floor 2.2..3.8 with the 8.1 square grip, collar 3.8..4.7 with lead-in,
// PCB at 7.3 resting on the far-end pad and on the lens holder.
// Lens hood ends ~0.7 mm below the ring: the clip-on wrench snaps on the ring and
// its pegs catch the lens, so focus is set with the board in place.
// Bottom is flat (prints floor-down, no supports); a groove around the ring
// leaves room for the wrench clips.
module slider() {
    xa = -col_x - lens_from_end - end_fit;   // inner face of the end wall at the camera end
    x0 = xa - cradle_wall;
    x1 = xa + pk_l + cradle_wall;
    difference() {
        union() {
            collar_solid(collar_h);
            translate([x1 - 1, -arm_w/2, 0]) cube([-cout_w/2 - x1 + 2, arm_w, arm_t]);
            translate([x0, -cr_w/2, 0]) cube([x1 - x0, cr_w, cradle_floor + cradle_wall_h]);
        }
        collar_cut(collar_h);
        translate([xa, -pk_w/2, cradle_floor]) cube([pk_l, pk_w, cradle_wall_h + 1]);
        translate([-col_x, 0, 0]) {
            // square grip through the floor
            translate([-lens_grip/2, -lens_grip/2, ring_h - 0.01]) cube([lens_grip, lens_grip, plate_t + 1]);
            if (ring_h > 0) {
            // round hole through the ring
            translate([0, 0, -1]) cylinder(d = ring_hole_d, h = ring_h + 1.01);
            // groove around the ring (45° outer wall)
            difference() {
                union() {
                    translate([0, 0, -0.01]) cylinder(r = groove_r, h = ring_h + 0.01);
                    translate([0, 0, -0.01]) cylinder(r1 = groove_r + ring_h, r2 = groove_r, h = ring_h);
                }
                translate([0, 0, -1]) cylinder(d = ring_lip_d, h = ring_lip_h + 1);
                cylinder(d = ring_d, h = ring_h + 1);
            }
            }
        }
        for (sy = [-1, 1])
            translate([xa + pk_l/2, sy*(pk_w/2 + cradle_wall/2), cradle_floor + cradle_wall_h])
                cube([12, cradle_wall + 2, 8], center = true);
        // notch in the end wall at the camera end: room for the microSD card that sticks out.
        // Goes down to the floor; the wall parts left and right still stop the board.
        translate([xa - cradle_wall - 1, -sd_notch_w/2, cradle_floor])
            cube([cradle_wall + 2, sd_notch_w, cradle_wall_h + 10]);
        for (x = [x1 + 6, -cout_w/2 - 6])
            translate([x - 1, -arm_w/2 - 1, -1]) cube([2, arm_w + 2, 2.2]);
    }
    // collar with lead-in: 8.5 at the top -> 8.1 at the floor
    translate([-col_x, 0, cradle_floor]) difference() {
        translate([-(lens_lead + 2)/2, -(lens_lead + 2)/2, 0]) cube([lens_lead + 2, lens_lead + 2, collar_t]);
        translate([0, 0, -0.01]) linear_extrude(height = collar_t + 0.02, scale = lens_lead/lens_grip)
            square(lens_grip, center = true);
    }
    // pad under the far end of the PCB
    translate([xa + pk_l - pad_l, -pad_w/2, cradle_floor]) cube([pad_l, pad_w, pcb_z - cradle_floor]);
}

// ================= DHT11 holder =================
// Collar + short arm toward the dish + vertical slot for the module PCB.
// Sensor faces the dish side; open front and slots let air through.
module dht_holder() {
    h = 14;
    bw = dht_w + 2*1.6;          // holder outer width
    difference() {
        union() {
            collar_solid(h);
            translate([-cout_w/2 - dht_arm, -bw/2, 0]) cube([dht_arm + 1, bw, h]);
            // slot block (PCB stands vertically)
            translate([-cout_w/2 - dht_arm - 6, -bw/2, 0]) cube([6, bw, h]);
        }
        collar_cut(h);
        // PCB slot, open to the top: module slides in from above
        translate([-cout_w/2 - dht_arm - 3 - dht_t/2, -dht_w/2, 2]) cube([dht_t, dht_w, h]);
        // lightening window in the arm
        translate([-cout_w/2 - dht_arm + 4, -bw/2 + 2, -1]) cube([dht_arm - 8, bw - 4, h + 2]);
    }
}

// ================= antenna mount =================
// Collar on the column + plate with a hole for the SMA bulkhead connector of the
// antenna pigtail. Plate points to -Y (away from the cable groove and the clamp screw).
// Print plate-down. Install with the plate on top: connector body below, nut and
// antenna on top, antenna standing up.
ant_hole_d     = 6.6;   // SMA bulkhead thread is 1/4" (6.35 mm) - MEASURE
ant_plate_t    = 3;     // check the thread is long enough for plate + washer + nut
ant_plate_l    = 18;    // plate length from the collar face
ant_plate_w    = 18;
ant_collar_h   = 16;

module antenna_mount() {
    difference() {
        union() {
            collar_solid(ant_collar_h);
            translate([-ant_plate_w/2, -cout_d/2 - ant_plate_l, 0])
                cube([ant_plate_w, ant_plate_l + 1, ant_plate_t]);
            // side gussets
            for (x = [-ant_plate_w/2, ant_plate_w/2 - 2])
                translate([x, -cout_d/2, 0])
                    hull() {
                        cube([2, 0.01, ant_collar_h]);
                        translate([0, -ant_plate_l + 1, 0]) cube([2, 0.01, ant_plate_t]);
                    }
        }
        collar_cut(ant_collar_h);
        translate([0, -cout_d/2 - ant_plate_l/2 - 1, -1])
            cylinder(d = ant_hole_d, h = ant_plate_t + 2);
    }
}

// ================= cable clip =================
module clip() {
    h = 6;
    difference() {
        translate([-cout_w/2 + 1, -cout_d/2 + 1, 0])
            cube([cout_w - 2, cout_d - 2, h]);
        translate([-cin_w/2, -cin_d/2, -1]) cube([cin_w, cin_d, h + 2]);
    }
}

// ================= assembly preview =================
// ================= power box (BEC + MOSFET module) =================
// Sits on the electronics shelf of the box, between the two gussets; the outer part hangs
// past the shelf edge. Flat bottom: prints open side up with NO supports.
// Local frame: X along the box wall (= along the shelf), Y = away from the box wall,
// y = 0 is the face touching the box wall. Boards lie flat, long side along Y.
// All openings (12 V jack, LED wire, camera cable) are in the x = 0 wall; in the
// assembly the box is turned 180 deg, so that wall faces the column and the box cable hole.
// MOSFET module: next to the openings wall, on 2 standoffs (its own 2 mm holes, 12 mm apart,
//   at the PWM/GND end) + a support block under the blue terminal; M2 self-tapping screws
//   (pilot 1.6 mm) or the standoff tips melted over with a soldering iron.
//   Raised 3 mm: the solder joints underneath do not rock the board.
// BEC: corner stops + double-sided foam tape; optional zip tie lengthwise
//   (floor slots at both ends + groove under the floor).
// Box fixing: the shelf gussets hold it sideways, the box wall from behind;
// double-sided tape on the shelf holds it down and keeps it from sliding out.
// The free end (y > boards) holds the DC jack body and the wire bundle.
pb_bec         = [35, 24, 6];   // Matek BEC12S-PRO  L x W x H (measured)
pb_mos         = [34, 16, 14];  // AOD4184 module, H incl. blue terminal (measured)
pb_mos_hole_s  = 12;            // MOSFET mounting holes: spacing across the board (measured)
pb_mos_hole_e  = 2;             // hole centre -> PWM/GND end of the board (measured)
pb_standoff_h  = 3;
pb_standoff_d  = 4.5;
pb_pilot_d     = 1.6;           // for M2 self-tapping screw
pb_gap         = 0.8;           // clearance around each board
pb_stop_h      = 3;             // corner stop height above what the board sits on
pb_stop_l      = 5;
pb_stop_t      = 1.6;
pb_wall        = 2.4;
pb_floor       = 2.4;
pb_free        = 22;            // free end for the jack body + wires
pb_jack_hole   = 11.4;          // DC jack thread 11 mm (measured)
pb_jack_z      = 11;            // jack centre above the box bottom
pb_inner_h     = 22;            // MOSFET 14 + 3 standoff + room for wires
pb_led_hole    = 6;
pb_cam_hole    = 5;
pb_shelf_gap   = 54;            // free length between the shelf gussets (shelf_l - 2*3)
pb_fin_depth   = 12;            // gusset depth from the box wall
pb_lid_t       = 2;
pb_lip         = 1.6;
pb_lip_h       = 3;
pb_fit         = 0.3;

pb_in_x  = pb_mos[1] + pb_bec[1] + 4*pb_gap + 2*pb_stop_t + 1;   // side walls act as the outer stops
pb_out_x = pb_in_x + 2*pb_wall;
pb_in_y  = max(pb_bec[0], pb_mos[0]) + 2*pb_gap + 2*pb_stop_t + 3 + 3 + pb_free;
pb_out_y = pb_in_y + 2*pb_wall;
pb_out_h = pb_floor + pb_inner_h;
pb_mos_x = pb_wall + pb_gap;                                     // board corners (box coords)
pb_bec_x = pb_mos_x + pb_mos[1] + pb_gap + pb_stop_t + 1 + pb_gap;
pb_brd_y = pb_wall + 3 + pb_stop_t + pb_gap;                     // 3 mm room for the BEC tie slot
pb_jack_y = pb_out_y - pb_wall - pb_free/2;
assert(pb_out_x <= pb_shelf_gap - 1, "power box wider than the space between the shelf gussets");

module pb_label(t, size = 4) {
    linear_extrude(0.6) text(t, size = size, font = "Liberation Sans:style=Bold",
                             halign = "center", valign = "center");
}

// horizontal hole along +X with a 45-degree pointed top: prints in a wall without supports
module pb_teardrop_x(d, h) {
    rotate([90, 0, 90]) linear_extrude(h)
        hull() { circle(d = d, $fn = 48); translate([0, d/2 * sqrt(2)]) square(0.01, center = true); }
}

// 4 L-shaped corner stops around a board [L (along Y), W (along X)] at (x0, y0), base at z0
module pb_pocket(x0, y0, L, W, z0, h) {
    for (sx = [0, 1], sy = [0, 1]) {
        cx = sx ? x0 + W + pb_gap : x0 - pb_gap - pb_stop_t;
        cy = sy ? y0 + L + pb_gap : y0 - pb_gap - pb_stop_t;
        ex = sx ? cx + pb_stop_t - pb_stop_l : cx;
        ey = sy ? cy + pb_stop_t - pb_stop_l : cy;
        translate([0, 0, pb_floor - 0.01]) {
            translate([ex, cy, 0]) cube([pb_stop_l, pb_stop_t, z0 + h]);
            translate([cx, ey, 0]) cube([pb_stop_t, pb_stop_l, z0 + h]);
        }
    }
}

module powerbox() {
    mos_cx = pb_mos_x + pb_mos[1]/2;
    difference() {
        cube([pb_out_x, pb_out_y, pb_out_h]);
        translate([pb_wall, pb_wall, pb_floor]) cube([pb_in_x, pb_in_y, pb_out_h]);
        // BEC lengthwise tie: slots before and after the board + groove under the floor
        for (y = [pb_brd_y - pb_gap - pb_stop_t - 2.4, pb_brd_y + pb_bec[0] + pb_gap + pb_stop_t + 0.4])
            translate([pb_bec_x + pb_bec[1]/2 - 2.5, y, -1]) cube([5, 2, pb_floor + 2]);
        translate([pb_bec_x + pb_bec[1]/2 - 3, pb_brd_y - pb_gap - pb_stop_t - 2.9, -1])
            cube([6, pb_bec[0] + 2*pb_gap + 2*pb_stop_t + 6.2, 2.2]);   // 6 mm bridge, no support needed
        // --- all openings in the x = 0 wall ---
        translate([-1, pb_fin_depth + 6, pb_floor + 5])   pb_teardrop_x(pb_led_hole, pb_wall + 2);
        translate([-1, pb_fin_depth + 22, pb_floor + 14]) pb_teardrop_x(pb_cam_hole, pb_wall + 2);
        translate([-1, pb_jack_y, pb_jack_z])             pb_teardrop_x(pb_jack_hole, pb_wall + 2);
        translate([0.5, pb_fin_depth + 6, pb_floor + 14]) rotate([90, 0, -90]) pb_label("LED", 3.5);
        translate([0.5, pb_fin_depth + 22, pb_floor + 6]) rotate([90, 0, -90]) pb_label("CAM", 3.5);
        translate([0.5, pb_jack_y, pb_out_h - 3.5])       rotate([90, 0, -90]) pb_label("12V", 3.5);
    }
    // MOSFET: 2 standoffs at the PWM/GND end (box-wall side) + support block under the terminal end
    for (dx = [-pb_mos_hole_s/2, pb_mos_hole_s/2])
        translate([mos_cx + dx, pb_brd_y + pb_mos_hole_e, pb_floor - 0.01])
            difference() {
                cylinder(d = pb_standoff_d, h = pb_standoff_h, $fn = 32);
                translate([0, 0, 0.8]) cylinder(d = pb_pilot_d, h = pb_standoff_h, $fn = 24);
            }
    translate([mos_cx - 5, pb_brd_y + pb_mos[0] - 6, pb_floor - 0.01]) cube([10, 5, pb_standoff_h]);
    pb_pocket(pb_mos_x, pb_brd_y, pb_mos[0], pb_mos[1], pb_standoff_h, pb_stop_h);
    pb_pocket(pb_bec_x, pb_brd_y, pb_bec[0], pb_bec[1], 0, pb_stop_h);
}

// Lid: plate + lip that drops inside the walls (friction fit), vent slots over the boards.
module powerlid() {
    difference() {
        union() {
            cube([pb_out_x, pb_out_y, pb_lid_t]);
            translate([pb_wall + pb_fit, pb_wall + pb_fit, pb_lid_t - 0.01])
                difference() {
                    cube([pb_in_x - 2*pb_fit, pb_in_y - 2*pb_fit, pb_lip_h]);
                    translate([pb_lip, pb_lip, -1])
                        cube([pb_in_x - 2*pb_fit - 2*pb_lip, pb_in_y - 2*pb_fit - 2*pb_lip, pb_lip_h + 2]);
                }
        }
        for (i = [0 : 4])
            translate([pb_wall + 4, pb_wall + 6 + i*6, -1]) cube([pb_in_x - 8, 2, pb_lid_t + 2]);
    }
}

module assembly(cam_above_dish = 130) {
    color("DimGray") box();
    color("SlateGray") translate([0, 0, lid_z]) lid();
    color([1, 1, 1, 0.6]) translate([0, 0, ledge_z]) diffuser();
    color("Silver") translate([col_x, 0, 0]) column();
    color([0.6, 0.8, 1, 0.5]) translate([0, 0, dish_z]) cylinder(d = dish_base_d, h = dish_h);
    color("Orange")  translate([col_x, 0, dish_z + dish_h + cam_above_dish]) slider();
    color("SeaGreen") translate([col_x, 0, lid_top + 6]) dht_holder();
    color("Gold") translate([col_x, 0, lid_top + 70]) clip();
    // power box on the shelf (local y = 0 at the box wall, facing -Y)
    color("SteelBlue") translate([pb_out_x/2, -box_o/2, shelf_t]) rotate([0, 0, 180]) powerbox();
}

if (part == "box")      box();
if (part == "lid")      lid();                           // print face up
if (part == "diffuser") diffuser();
if (part == "column")   rotate([90, 0, 0]) column();    // print lying on its side
if (part == "slider")   slider();
// quick fit test: only the cradle (no arm/collar), ~20 min print
if (part == "camtest")
    intersection() {
        slider();
        translate([-col_x - lens_from_end - cradle_wall - 1, -50, -1])
            cube([board_l + 2*end_fit + 2*cradle_wall + 2, 100, 50]);
    }
if (part == "dht")      dht_holder();
if (part == "clip")     clip();
if (part == "antenna")  antenna_mount();
if (part == "powerbox") powerbox();                      // print as is, open side up, no supports
if (part == "powerlid") powerlid();                      // print flat plate down
if (part == "all")      assembly();
