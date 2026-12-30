"""esm-expand: capacity expansion as a layer over any built PyPSA network (expansion/DESIGN.md).

The layer reads a finalised, unsolved PyPSA network (for PyPSA-GB: resources/network/{scenario}.nc), adds
investment periods, greenfield candidates, costs and policy constraints from expansion/*.yaml and *.csv,
and solves one perfect-foresight LP over all periods. It reads nothing model-specific beyond the PyPSA
network, so any model that writes one can use it.

Runs in an environment with PyPSA (for PyPSA-GB: models/pypsa-gb/.venv), e.g.
    PYTHONPATH=src models/pypsa-gb/.venv/bin/python -m esm.expansion NETWORK.nc --config expansion/e1.yaml --out DIR
"""
