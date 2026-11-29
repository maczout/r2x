# define case: section

Concrete Section: Newbeam as a T-beam.

**By hand**, in Response-2000 on Windows (anything not listed stays as Response shows it):

1. File > Open `..\..\newbeam\input.r2t` (Newbeam).
2. Define > Concrete Section, Basic Shapes: set:
   - Shape: T-Beam
   - btop: 600 mm
   - bweb: 250 mm
   - ttop: 150 mm
   - then OK
3. File > Save As `hand.r2t` in this folder.

**By r2x:** `tests/test_define_cases_wine.py` gives the same answers by field key (`cases.json`)
to r2x's worker under Wine (it makes `r2x.r2t` from a copy of Newbeam) and compares it with
`hand.r2t`, byte for byte.

Written by `tools/define_cases.py` from `cases.json`.
