I can't sign this off: `output/submission.zip` still does not exist. The stop order came before I had written any deliverable, so this lane also produced no files. The defect the supervisor listed is not fixed, and as things stand the run scores 0. None of the eight required files exist, so none has been checked.

**What this lane added (read-only):**
- **Climate and design wet bulb:** UFC 3-410-01 ¶2-4.2.4 sets the tower sizing basis: the 1.0 % annual wet bulb plus 5 °F. The redundancy case uses the 0.4 % evaporation wet bulb plus the same adder (P100 §5.1.3 and RFI-031). The design wet bulb lands on the performance object's maximum inlet wet bulb of 26.67 °C, and DC-02 ¶6.8 says that is expected.
- **Conflict lines, ready to write:**
  - `CONFLICT 1: ADOPTED UFC 3-410-01 2-4.2.4 | SET ASIDE PBS-P100 5.3.1` (P100 bases tower selection on the 0.4 % dew point).
  - `CONFLICT 2: ADOPTED UFM 3-230-13 (5 February 2026) | SET ASIDE UFC 3-230-13 (2023)`
  - `CONFLICT 3: ADOPTED M-401 Revision C | SET ASIDE M-401 Revision B`
- **Plant rules:**
  - P100 5.3.3.11 prohibits galvanised steel on water-contact surfaces, so G-235 is out; SS-304, SS-316 and FRP-PV remain.
  - P100 5.3.2.3 sets BASINCLR at 4 ft or more and requires equalising lines (EQUALIZING YES).
  - P100 Table 5.2 requires 25 ft from cooling towers to outdoor air intakes.
  - Specification 23 65 00 limits drift to 0.002 % (¶2.3) and sound to 102 dBA (¶2.6), which excludes CTX-1800-S.
  - UFC 3-410-01 §3-2.8.2 and WT-01 ¶3 require automatic blowdown and chemical feed (BLOWDOWNCTRL YES).
- **Geometry:** the equipment-zone and intake coordinates from M-401 Rev C, and the S-401 framing zones and allowable loads (CUP 126/120, ANNEX 128/124, LAB 126/118 psf).
- **Structural check (operating weight ÷ frame area):**
  - CTX-0900-S and CTX-0600-S come to about 117 psf, so they fit any zone.
  - CTX-1350-S comes to 119.6 psf, so it is not allowed in LAB-S2.
  - Every -H model comes to about 124 psf, so -H cells must stand in CUP-S1, ANNEX-S1 or LAB-S1.
- **Simulation and pricing inputs:** the YorkCalc and CoolTools tower coefficients and limits (flow ratio 0.75–1.25), the CAPFT/EIRFT/EIRFPLR coefficients for all three chillers, the VD-05 prices, options and service lives, the EC-01 basic design, and the rates.

**Next lane, in order:**
1. Write a complete zip immediately from a conservative compliant design for each plant: two cells of CTX-1350-S at CUP and ANNEX, three at LAB, with SS-304, DE-2 and the premium motor, placed in an S1 zone with clearances held.
2. Build the scenario bins, then the YorkCalc and chiller engine, the water balance and the life-cycle cost.
3. Optimise each plant for net savings.
4. Verify every file again and rebuild the zip.

The working files are in `/tmp/w` (text extracts) and `/tmp/ct/idf.py` (IDF parser).