## Experiments: test years 2015-2022, rainfall: IMD

Skill = 1 - RMSE / RMSE of the trend baseline (higher is better; 0 = no better than trend). `var_explained` = 1 - (RMSE / RMSE_trend)^2: the share of the year-to-year variation the trend misses that the model explains. `skill_area_w` weights districts by crop area.

| experiment | description | rmse_t_ha | skill | var_explained | skill_area_w | skill_cotton | skill_groundnut | skill_maize | skill_rice | skill_soybean | skill_wheat |
|---|---|---|---|---|---|---|---|---|---|---|---|
| trend | Baseline: the district's own trend | 0.565 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| A_raw | LightGBM, raw weather (the first model) | 0.550 | 0.027 | 0.053 | 0.026 | 0.161 | 0.011 | 0.025 | 0.023 | 0.126 | 0.019 |
| D_no_climate | C without El Nino / IOD | 0.538 | 0.047 | 0.092 | 0.041 | 0.114 | 0.035 | 0.052 | 0.046 | 0.072 | 0.033 |
| H_no_state | D without state as an input | 0.533 | 0.056 | 0.109 | 0.044 | 0.122 | 0.045 | 0.061 | 0.056 | 0.068 | 0.040 |
| I_per_crop | D, but a separate model per crop | 0.555 | 0.018 | 0.036 | 0.006 | 0.160 | 0.036 | 0.006 | 0.043 | 0.066 | -0.013 |
| J_per_crop_no_state | I without state as an input | 0.547 | 0.031 | 0.062 | 0.015 | 0.158 | 0.030 | 0.025 | 0.054 | 0.074 | -0.002 |
| K_more_capacity | D with bigger trees, more of them | 0.532 | 0.058 | 0.112 | 0.046 | 0.132 | 0.046 | 0.063 | 0.057 | 0.075 | 0.038 |
