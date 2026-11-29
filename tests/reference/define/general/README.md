# define case: general

Edit General: crack spacing and moment axis, each behind its Automatic box.

**By hand**, in Response-2000 on Windows (anything not listed stays as Response shows it):

1. File > Open `..\..\newbeam\input.r2t` (Newbeam).
2. Define > Edit General: set:
   - Crack Spacing, Automatic Longitudinal Spacing: n
   - Crack Spacing, Longitudinal Spacing: 300 mm
   - Moment Axis, Centroidal Moment axis: n
   - Moment axis: 250 mm from bottom
   - then OK
3. File > Save As `hand.r2t` in this folder.

**By r2x:** `tests/test_define_cases_wine.py` gives the same answers by field key (`cases.json`)
to r2x's worker under Wine (it makes `r2x.r2t` from a copy of Newbeam) and compares it with
`hand.r2t`, byte for byte.

Written by `tools/define_cases.py` from `cases.json`.
