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

# Comment out all scenarios in config/config.yaml
# except "Historical_2020_zonal", "Historical_2015_reduced"

# Run the intended demo scenario(s) explicitly
snakemake --config scenario=Historical_2015_reduced --cores 4
snakemake --config scenario=Historical_2020_zonal --cores 4
```

### Running on HPC

```bash
# Submit the job
qsub BASELINE.pbs

# Check the status
# qstat -u {YOUR-USERNAME-HERE}
```

Sample logs:
```shell
# SNAKEMAKE #1 (~6 minutes)
localrule prepare_cutouts

# SNAKEMAKE #2 (~)
job                                        count
---------------------------------------  -------
FES_data                                       1
build_zonal_base_network                       1
extract_dukes_generator_data                   1
extract_historical_interconnector_flows        1
extract_repd_dispatchable_sites                1
extract_storage_from_repd                      1
ingest_dukes                                   1
ingest_neso_register                           1
prepare_renewable_site_data                    1
build_base_demand                              1
combine_datasets                               1
generate_hydro_profiles                        1
generate_marine_profiles                       1
generate_renewable_profiles                    1
enrich_locations                               1
finalize_demand                                1
add_renewables_to_network                      1
clean                                          1
add_thermal_generators_to_network              1
availability                                   1
map_to_buses                                   1
finalize_generator_integration                 1
apply_marginal_costs_to_network                1
add_storage_to_network                         1
add_hydrogen_system                            1
add_interconnectors_to_network                 1
finalize_network                               1
solve_network                                  1
analyze_and_visualize_solved_network           1
generate_analysis_notebook                     1
all                                            1
```