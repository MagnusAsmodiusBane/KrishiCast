## In-season nowcast, test years 2015-2022

Each year is nowcast by a model trained only on earlier years, at 0-100 % of
each crop's season observed; the rest of the season is filled with weather from
earlier years (`enso`: the 8 closest in El Niño state; `all`: every earlier year).

| method | season observed | RMSE (t/ha) | skill vs trend | variation explained | 80% range coverage | range width (t/ha) |
|---|---|---|---|---|---|---|
| all | 0% | 0.628 | 12.4% | 23.3% | 83.8% | 2.04 |
| all | 25% | 0.627 | 12.5% | 23.5% | 83.8% | 2.04 |
| all | 50% | 0.626 | 12.7% | 23.7% | 83.8% | 2.02 |
| all | 75% | 0.624 | 13.0% | 24.3% | 83.9% | 2.03 |
| all | 100% | 0.622 | 13.3% | 24.8% | 84.3% | 2.03 |

### By crop (skill vs trend)

| method | crop | 0% | 25% | 50% | 75% | 100% |
|---|---|---|---|---|---|---|
| all | cotton | 29.4% | 28.8% | 29.1% | 29.2% | 30.2% |
| all | groundnut | 5.9% | 5.9% | 5.8% | 6.6% | 7.3% |
| all | maize | 11.3% | 11.5% | 11.6% | 12.2% | 12.7% |
| all | rice | 13.1% | 13.1% | 13.4% | 14.0% | 14.5% |
| all | soybean | 20.9% | 20.6% | 20.8% | 20.7% | 22.1% |
| all | wheat | 15.1% | 15.4% | 15.4% | 14.3% | 13.0% |
