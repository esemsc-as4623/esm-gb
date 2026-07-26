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
grbgetkey "$GUROBI_LICENSE_KEY"

# Check Python and key packages
python -c "import pypsa; print(f'PyPSA version: {pypsa.__version__}')"
python -c "import snakemake; print('Snakemake OK')"

# Dry run to check workflow
snakemake --cores 4 -n -p

# Generate cutouts
snakemake -s Snakefile_cutouts --cores 1

# Comment out all scenarios in config/config.yaml
# except "Historical_2015_reduced", "Historical_2020_zonal", "Historical_2020_reduced", "Historical_2020_ETYS", "Historical_2020_clustered"

# Run the intended demo scenario(s) explicitly
snakemake --config scenario=Historical_2015_reduced --cores 4
snakemake --config scenario=Historical_2020_zonal --cores 4
snakemake --config scenario=Historical_2020_reduced --cores 4
snakemake --config scenario=Historical_2020_ETYS --cores 4
snakemake --config scenario=Historical_2020_clustered --cores 4
```

### Running on HPC

```bash
# Submit the job
qsub BASELINE.pbs

# Check the status
# qstat -u {YOUR-USERNAME-HERE}
```