# barra2-dl

[![Build Status](https://img.shields.io/github/actions/workflow/status/richard-gledhill/barra2-dl/main.yml?branch=main)](https://github.com/richard-gledhill/barra2-dl/actions/workflows/main.yml?query=branch%3Amain)
[![Python Version](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Frichard-gledhill%2Fbarra2-dl%2Fmain%2Fpyproject.toml)](https://github.com/richard-gledhill/barra2-dl/blob/main/pyproject.toml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

A tool for downloading BARRA version 2 (BARRA2) atmospheric reanalysis data.

![The barra2-dl notebook GUI: a form on the left and a map of BARRA2 grid nodes on the right](https://raw.githubusercontent.com/richard-gledhill/barra2-dl/main/docs/img/gui-form-and-map.png)

## Background

barra2-dl is a Python package that downloads data from BARRA2, the Australian Bureau of Meteorology's higher
resolution regional atmospheric reanalysis. It is primarily designed to support wind resource and energy assessment. It
downloads one or many sites from a notebook GUI, a project file or your own Python code, and writes csv or netCDF
files ready for analysis. It can download other BARRA2 variables too.

> BARRA2 provides the Bureau's higher resolution regional atmospheric reanalysis
> over Australia and surrounding regions, spanning 1979-present day time period.
> When completed, it replaces the first version of BARRA (Su et al.,
> doi: 10.5194/gmd-14-4357-2021; 10.5194/gmd-12-2049-2019).
>
>It is produced using the Bureau's data assimilation system for numerical weather
> prediction - 4D variational scheme, and ACCESS as a limited-area dynamical
> coupled atmosphere-land model - Unified Model (UM) and JULES.
>
>The data set includes sub-daily, daily and monthly data for temperature,
> moisture, wind and flux variables at sub-surface, surface, and pressure levels,
> and heights above surface. The vertical levels include many pressure levels and
> several heights above surface.
>
>Data Provider: Bureau of Meteorology
>
>NCI Data Catalogue: https://dx.doi.org/10.25914/1x6g-2v48
>NCI THREDDS Data Server: https://dx.doi.org/10.25914/1x6g-2v48
>License: https://creativecommons.org/licenses/by/4.0/
>Extended Documentation: https://opus.nci.org.au/x/DgDADw

Source: https://thredds.nci.org.au/thredds/fileServer/ob53/BARRA2/README.txt

The NCI THREDDS server holds each BARRA2 variable in its own folder, with one file per month, so a long series for one
site takes many requests. barra2-dl makes those requests through the server's NetCDF Subset Service, for your site only,
and merges the results.

These are examples of the urls it requests:

>Example URL for NetCDF grid files for ua50m wind speed:
> https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ua50m/latest/ua50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_197901-197901.nc?var=ua50m&north=-36&west=140&east=141&south=-37&horizStride=1&time_start=1979-01-01T00:00:00Z&time_end=1979-01-31T23:00:00Z&&&accept=netcdf3
>
>Or as grid points to get CSV files for ua50m wind speed:
>https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ua50m/latest/ua50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_197901-197901.nc?var=ua50m&latitude=-36&longitude=140&time_start=1979-01-01T00%3A00%3A00Z&time_end=1979-01-31T23%3A00%3A00Z&timeStride=&vertCoord=&accept=csv

Reference for downloading from thredds is provided here:
https://opus.nci.org.au/display/DAE/examples-thredds

To see the variables barra2-dl can download, use
[`download.list_variables`](https://richard-gledhill.github.io/barra2-dl/how-to-use/#finding-variables). Which datasets
are covered, and the known problems in the data, are on the
[BARRA2 data](https://richard-gledhill.github.io/barra2-dl/barra2-data/) page. The Bureau's own documentation is at
https://opus.nci.org.au/pages/viewpage.action?pageId=264241166


## Features

- **Data:** AUS-11 (BARRA-R2, about 11 km) at `1hr`, and AUST-04 (BARRA-C2, about 4 km) at `1hr` and `20min`. Wind at
  10, 50, 100, 150, 200, 250 and 1500 m, and every other variable BARRA2 publishes at those frequencies
- **Three ways to run it:** a notebook GUI with a map, a project file listing your sites, or Python functions for each
  step
- **Presets:** `wind`, `wind+density` (the default: winds plus pressure, temperature and humidity for air density),
  `wind+stability`, `extremes`, `environment` and `site`. `download.list_variables` lists, searches and exports the
  variables, and a mistyped name is refused with close matches before anything is downloaded
- **Choice of nodes:** the nearest grid node, an inverse-distance average of the four around the site, nodes you choose,
  or every node in a box or under a site boundary read from GeoJSON or KML
- **Outputs:** csv with a metadata header, or CF-style netCDF, with wind speed and direction derived from the `ua` and
  `va` components, and the node's position, its altitude and the dataset version recorded
- **Downloads that resume:** files run in parallel and are retried, files already in the cache are skipped, and a cached
  file that belongs to another location stops the run
- **A run summary** for each site, listing every file and any missing months
- **For use in other software:** typed, reports by logging only, with progress and cancel callbacks and a
  [declared public API](https://richard-gledhill.github.io/barra2-dl/modules/)

## Installation

You need Python 3.12 or later. barra2-dl is targeting release on PyPI from version 0.7.0:

```bash
pip install barra2-dl
```

Install it into a virtual environment rather than your system's Python:

```bash
# 1. Create the virtual environment (named .venv)
python -m venv .venv

# 2. Activate it
# On Windows (Command Prompt):
.venv\Scripts\activate
# On Windows (PowerShell):
.venv\Scripts\Activate.ps1
# On macOS / Linux:
source .venv/bin/activate

# 3. Install
pip install barra2-dl
```

For the latest code on `main`, and before it is released on PyPI install from the GitHub repository:

```bash
pip install git+https://github.com/richard-gledhill/barra2-dl.git
```

### Notebook GUI

To select sites on a map instead of writing code for downloading data, run the notebook GUI. It is not part of the
installed package: it runs from a clone of the repository with [uv](https://docs.astral.sh/uv/), and adds JupyterLab,
about 140 MB:

```bash
git clone https://github.com/richard-gledhill/barra2-dl.git
cd barra2-dl
uv run --group gui python scripts/gui/launch.py
```

The last line copies the notebook into `./barra2-dl-gui` (or a folder you name after it), never overwriting your copy
(`--reset` replaces it), and opens JupyterLab on it. The cache, the output and `last_session.json` go in that folder. The [GUI guide](https://richard-gledhill.github.io/barra2-dl/gui/) describes the form, the map and the run summary.

### Development

To work on the code, clone the repository and install everything with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/richard-gledhill/barra2-dl.git
cd barra2-dl
uv sync --group gui
```

See [Contributing](#contributing) for more details.

## Example

Sites and settings may also be listed in a project file, `project.toml`:

```toml
[settings]
start = "2023-01-01"
end = "2023-03-31"
domain = "AUS-11"          # or "AUST-04"
freq = "1hr"               # or "20min" on AUST-04, with the "wind" preset
preset = "wind+density"
format = "csv"             # or "netcdf"

[[site]]
name = "mast-north"        # becomes the start of the filenames
lat = -23.55
lon = 133.40

[[site]]
name = "mast-south"
lat = -23.75
lon = 133.40
node_selection = "average4"   # the four nodes around the site, averaged
```

Then run every site:

```python
import logging

import barra2_dl

logging.basicConfig(level=logging.INFO, format='%(message)s')  # show progress; the library only logs

project = barra2_dl.project.load_project('project.toml')
for site in project.sites:
    result = barra2_dl.project.run_site(site, project.settings)
    print(result.site, result.status, result.missing, result.outputs)
```

The results go in `output/` and the downloaded files in `cache/`, both beside the project file. Run it again to carry on
after an interruption: files already downloaded are skipped.

A project downloads a preset. To choose your own variables, or work with the data in pandas or xarray, call the steps
yourself: see the [how-to guide](https://richard-gledhill.github.io/barra2-dl/how-to-use/#step-by-step-in-python).
Runnable examples, as scripts and Jupyter notebooks, are in
[`scripts/`](https://github.com/richard-gledhill/barra2-dl/tree/main/scripts), and every project-file key is in the
[project-file reference](https://richard-gledhill.github.io/barra2-dl/project-file/).

## License

The code is released under the [MIT licence](https://github.com/richard-gledhill/barra2-dl/blob/main/LICENSE). Releases
up to and including v0.4.0 were published under CC-BY-4.0 and remain available under that licence.

The BARRA2 data is not covered by the MIT licence. It is provided by the Bureau of Meteorology under
[CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/), so attribute the Bureau of Meteorology when you use or share
it. The variable inventory shipped in the package (`src/barra2_dl/data/barra2_variables.csv`) is compiled from the
Bureau of Meteorology and NCI metadata for that data.


## Citation

If you use BARRA2 data, cite both of these (see
[how to cite](https://richard-gledhill.github.io/barra2-dl/barra2-data/#how-to-cite)):

- Bureau of Meteorology (2023). Bureau of Meteorology Atmospheric high-resolution Regional Reanalysis for Australia -
  Version 2 (BARRA2). NCI Australia. <https://doi.org/10.25914/1X6G-2V48>
- Su, C.-H., et al. (2025). The Australian regional atmospheric reanalysis system, version 2 - BARRA2. Journal of
  Southern Hemisphere Earth Systems Science, 75, ES25032. <https://doi.org/10.1071/ES25032>


## Roadmap

Planned work, bugs and requests are tracked as [GitHub issues](https://github.com/richard-gledhill/barra2-dl/issues);
please add yours there. Ideas under consideration, not yet scheduled, are in the
[backlog](https://github.com/richard-gledhill/barra2-dl/blob/main/docs/development/backlog.md). For what each release
changed, see the [changelog](https://richard-gledhill.github.io/barra2-dl/changelog/).

## Contributing
Refer to [Contributing.md](https://github.com/richard-gledhill/barra2-dl/blob/main/CONTRIBUTING.md)

Or if you are so inclined or use this for commercial work you can
[!["Buy Me A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://www.buymeacoffee.com/richardgledhill)

## Authors and acknowledgment

[richard-gledhill](https://github.com/richard-gledhill)

The notebook GUI proposal was raised by [atl3b](https://github.com/atl3b)
in [issue #59](https://github.com/richard-gledhill/barra2-dl/issues/59).

This project was originally generated with [`wemake-python-package`](https://github.com/wemake-services/wemake-python-package).
Refactored after 0.3.0 to uv based on  [`osprey-oss/cookiecutter-uv`](https://github.com/osprey-oss/cookiecutter-uv).
Updated repo architecture after 0.6.0 based on
[richard-gledhill/python-uv-template](https://github.com/richard-gledhill/python-uv-template).
