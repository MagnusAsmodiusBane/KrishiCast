## Experiments: test years 2015-2022, rainfall: POWER

Skill = 1 - RMSE / RMSE of the trend baseline (higher is better; 0 = no better than trend). `var_explained` = 1 - (RMSE / RMSE_trend)^2: the share of the year-to-year variation the trend misses that the model explains. `skill_area_w` weights districts by crop area.

| experiment | description | rmse_t_ha | skill | var_explained | skill_area_w | skill_cotton | skill_groundnut | skill_maize | skill_rice | skill_soybean | skill_wheat |
|---|---|---|---|---|---|---|---|---|---|---|---|
| trend | Baseline: the district's own trend | 0.565 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| A_raw | LightGBM, raw weather (the first model) | 0.552 | 0.022 | 0.043 | 0.019 | 0.154 | 0.006 | 0.021 | 0.018 | 0.120 | 0.011 |
| D_no_climate | C without El Nino / IOD | 0.542 | 0.041 | 0.080 | 0.031 | 0.103 | 0.029 | 0.046 | 0.040 | 0.055 | 0.024 |
| H_no_state | D without state as an input | 0.538 | 0.047 | 0.093 | 0.034 | 0.113 | 0.037 | 0.053 | 0.046 | 0.053 | 0.032 |
| I_per_crop | D, but a separate model per crop | 0.561 | 0.007 | 0.015 | -0.010 | 0.147 | 0.035 | -0.005 | 0.032 | 0.049 | -0.024 |
| J_per_crop_no_state | I without state as an input | 0.553 | 0.020 | 0.040 | -0.005 | 0.140 | 0.035 | 0.014 | 0.043 | 0.050 | -0.017 |
| K_more_capacity | D with bigger trees, more of them | 0.537 | 0.049 | 0.095 | 0.036 | 0.116 | 0.037 | 0.055 | 0.049 | 0.069 | 0.026 |
