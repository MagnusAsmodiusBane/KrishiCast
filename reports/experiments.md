## Experiments: test years 2015-2022

Skill = 1 - RMSE / RMSE of the trend baseline (higher is better; 0 = no better than trend). `skill_area_w` weights districts by crop area.

| experiment | description | rmse_t_ha | skill | skill_area_w | skill_cotton | skill_groundnut | skill_maize | skill_rice | skill_soybean | skill_wheat |
|---|---|---|---|---|---|---|---|---|---|---|
| trend | Baseline: the district's own trend | 0.565 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| A_raw | LightGBM, raw weather (the first model) | 0.552 | 0.022 | 0.019 | 0.154 | 0.006 | 0.021 | 0.018 | 0.120 | 0.011 |
| B_anomalies | Weather relative to normal instead of raw | 0.548 | 0.029 | 0.015 | 0.140 | 0.026 | 0.032 | 0.030 | 0.093 | -0.000 |
| C_weighted | B + area-weighted training | 0.548 | 0.029 | 0.025 | 0.112 | 0.021 | 0.029 | 0.030 | 0.087 | 0.016 |
| D_no_climate | C without El Nino / IOD | 0.542 | 0.041 | 0.031 | 0.103 | 0.029 | 0.046 | 0.040 | 0.055 | 0.024 |
| E_no_state | C without state as an input | 0.543 | 0.039 | 0.028 | 0.123 | 0.026 | 0.040 | 0.040 | 0.083 | 0.023 |
| F_strong_reg | C with stronger regularisation | 0.555 | 0.018 | 0.022 | 0.103 | 0.018 | 0.015 | 0.019 | 0.065 | 0.012 |
| G_both_weather | F with raw and relative weather | 0.556 | 0.016 | 0.019 | 0.098 | 0.016 | 0.016 | 0.017 | 0.071 | -0.002 |
