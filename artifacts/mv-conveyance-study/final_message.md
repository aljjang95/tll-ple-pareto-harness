I can't sign this off: the repair was not done, and `output/submission.zip` is still the placeholder package the peer reviewer rejected. I was stopped after reading the workspace and the two governing documents, before writing anything.

**What is on disk**
- `output/submission.zip` holds `conveyance_study.xlsx` and `conveyance_study_report.md` at the root, so a file exists and won't score zero. Both files are unchanged.
- The report is still the 33-byte stub.
- Items still holds the same dummy values in all seven rows.
- Segments, Structures, Pulls, LaborRates, EquipmentRates, Markups, Register and Findings are still header-only.
- Alternatives still has 34 placeholder rows whose cost columns don't reference Markups, all citing "IEDS 4.2".
- Takeoff still has one placeholder `PROV` line per alternative.
- None of the Lane 3 checks have been run on a real package, because there isn't one yet.

**What was done**
1. Listed the workspace and found reusable work: text versions of every PDF are in `/tmp/t`, and the earlier lane's script that writes the placeholder is at `/tmp/work/prov.py`.
2. Read RFP Amd 0002 (study items, conveyance types, labor classification plan, estimating basis 3.1–3.8) and IEDS Rev 3 (sections 1.3, 2.1–2.4, 4.1–4.14 and 5.1–5.3).

**Two facts from that reading**
- IEDS 4.2 excludes UEDB and DBC for all six site items. It explicitly bans direct-buried cable and conduit without encasement for primary distribution.
- CEDB, HDD and OH each depend on the route of each item. That is decided by IEDS 4.1 (no overhead in the industrial and crane areas), 4.3 (pavement, and bores only for listed crossings), 4.5 (rail crossing) and 4.14 (tree protection zones). C05 is decided by IEDS 5.1–5.3 and UFC 3-520-01 Table 3-1.

**What a follow-up run still has to do** (every defect in the repair directive is open)
1. Lay out the routes on the site plan, then size the cable, design the structures and run the pulling calculations.
2. Build the take-off from the labor-unit database, supplier quote and subcontract quotes, plus the labor and equipment rates.
3. Do the markups: wage determination Mod 2 vs Mod 5, profit weights, bond rate and escalation factor. Make the Alternatives cost columns and LaborRates `loaded_rate_usd` live formulas.
4. Fill in the register, the findings (at least the eight already identified) and the full report.
5. Rewrite the zip after each item and run all the Lane 3 checks on each version.