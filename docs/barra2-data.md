# BARRA2 data

BARRA2 is the Bureau of Meteorology's atmospheric reanalysis for Australia and the surrounding region. NCI serves it
from its THREDDS server. This page says which parts of it barra2-dl downloads, what to watch for in wind work, and how
to cite it.

The data starts in January 1979 and runs to about 3 to 4 months ago. It is extended monthly.

## What is supported

| Dataset | Model | Grid spacing | Frequency | Variables |
|---|---|---|---|---|
| AUS-11 | BARRA-R2 | 0.11° (about 11 km) | `1hr` | 129 |
| AUS-11 | BARRA-R2 | 0.11° (about 11 km) | `fx` (fixed fields) | 2 |
| AUST-04 | BARRA-C2 | 0.04° (about 4 km) | `1hr` | 209 |
| AUST-04 | BARRA-C2 | 0.04° (about 4 km) | `20min` | 34 |
| AUST-04 | BARRA-C2 | 0.04° (about 4 km) | `fx` (fixed fields) | 2 |

These are all the variables the server publishes for these datasets and frequencies. The fixed fields don't change
with time: they are the node altitude (`orog`) and land fraction (`sftlf`). See [How to use](how-to-use.md) for
downloading.

## What is not supported

| Dataset | Model | Frequency (number of variables) | Why not |
|---|---|---|---|
| AUS-11 | BARRA-R2 | `3hr` (62), `day` and `mon` (186 each) | Not useful for wind analysis. `3hr` has no winds at heights above the surface |
| AUST-04 | BARRA-C2 | `3hr` (74), `day` and `mon` (238 each) | Same reason |
| AUS-22 (22-member ensemble, 0.22°) | BARRA-RE2 | `1hr` (129), `3hr` (62), `day` and `mon` (186 each), `fx` (2) | The server's subset service, which the package uses, returns an error for it |
| AUST-11 | BARRA-R2 | `1hr` (100), `day` and `mon` (4 each), `fx` (2) | Mostly storm parameters, outside the package's purpose |
| AUST-22 | BARRA-RE2 | `3hr` (15) | Storm parameters, outside the package's purpose |

## Known problems in the data

These are the problems that matter most for wind work. This is a summary as of December 2026. NCI's
[Known Issues](https://opus.nci.org.au/x/mADADw) page is the full and current list.

### Gusts (`wsgsmax`) are biased high

**Affects AUS-11 and AUST-04.** `wsgsmax` gusts are too high, by about 10% over land and 5% over sea on average. NCI
lists no correction. The `extremes` preset downloads `wsgsmax`.

### High and low 10 m winds

**Affects AUS-11 and AUST-04.** High 10 m wind speeds are underestimated and low ones are overestimated.

### Gaps at 150 m and 200 m over high ground

**Affects AUS-11.** `ua`, `va` and `ta` at 150 m and 200 m are masked (missing) over high ground.

### Coarser `sfcWind` from 2023

**Affects AUST-04.** Before 2023, `sfcWind` is stored in steps of about 0.002 m/s. From 2023 the steps are 0.25 m/s.

### Odd temperature cells

**Affects AUST-04.** Air temperature at heights above the surface (`ta50m`, `ta150m` and so on) has occasional grid
cells with anomalous values.

### Rare impossible humidity values

**Affects AUS-11 and AUST-04.** Before December 2024, specific humidity is occasionally zero, negative or close to zero,
which also affects `hurs` (relative humidity). The default `wind+density` preset downloads `hurs`, so check for these
values before you calculate air density.

### Artefacts near the edges of the domain

**Affects AUS-11 and AUST-04.** Winds and other fields can show unrealistic patterns near the edges of the domain, and
sometimes further in. Take care with sites close to an edge.

### The first two months

**Affects AUS-11 and AUST-04.** January and February 1979 are the model's spin-up period. Use them with caution.

## How to cite

NCI's [BARRA2 README](https://thredds.nci.org.au/thredds/fileServer/ob53/BARRA2/README.txt) asks you to cite both of
these. Fill in the dataset version you used; the netCDF output and the csv metadata header
[record it](how-to-use.md#csv-metadata-header).

- Bureau of Meteorology (2023). Bureau of Meteorology Atmospheric high-resolution Regional Reanalysis for Australia -
  Version 2 (BARRA2) (Version *your version*). NCI Australia. <https://doi.org/10.25914/1X6G-2V48>
- Su, C.-H., et al. (2025). The Australian regional atmospheric reanalysis system, version 2 - BARRA2. Journal of
  Southern Hemisphere Earth Systems Science, 75, ES25032. <https://doi.org/10.1071/ES25032>

## Licence of the data

The Bureau of Meteorology provides BARRA2 under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribute
the Bureau of Meteorology when you use or share the data. This is separate from the MIT licence of the barra2-dl code.
