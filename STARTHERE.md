# PyPSA-GB
A full exploration of the package including validation, and enhancement.

## Baseline

We start with using PyPSA-GB, off-the-shelf to understand how it works. Our goal is to run a **minimal,  reproducible baseline** of the system.

### Running Locally

```bash
# Clone the repo
git clone https://github.com/andrewlyden/PyPSA-GB.git
cd PyPSA-GB

# Install conda (see: https://docs.conda.io/projects/conda/en/latest/user-guide/install/index.html)
conda env create -f envs/pypsa-gb-demo.yaml
conda activate pypsa-gb-demo

# Install Gurobi (see: https://www.gurobi.com/academics)

# Check Python and key packages
python -c "import pypsa; print(f'PyPSA version: {pypsa.__version__}')"
python -c "import snakemake; print('Snakemake OK')"

# Dry run to check workflow
snakemake --cores 4 -n -p

# Generate cutouts
snakemake -s Snakefile_cutouts --cores 1

# Comment out all scenarios in config/config.yaml except "Historical_2020_zonal"

# Run active scenarios
# (listed in config/config.yaml)
snakemake --cores 4
```

### Running on HPC

```bash
# Submit the job
qsub BASELINE.pbs

# Check the status
# qstat -u {YOUR-USERNAME-HERE}
```
