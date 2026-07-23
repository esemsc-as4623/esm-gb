```bash
git clone https://github.com/andrewlyden/PyPSA-GB.git
cd PyPSA-GB

# install conda (see: https://docs.conda.io/projects/conda/en/latest/user-guide/install/index.html)
conda activate pypsa-gb-stable

# install Gurobi (see: https://www.gurobi.com/academics)

# Check Python and key packages
python -c "import pypsa; print(f'PyPSA version: {pypsa.__version__}')"
python -c "import snakemake; print('Snakemake OK')"

# Dry run to check workflow
snakemake --cores "${PBS_NCPUS:-4}" -n -p

# Generate cutouts
snakemake -s Snakefile_cutouts --cores 1

# Comment out all scenarios in config/config.yaml except "Historical_2020_zonal"

# Run active scenarios
# (listed in config/config.yaml)
snakemake --cores 4
```