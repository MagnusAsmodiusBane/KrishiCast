import { staticPath } from "./staticPath";

// Same examples as tests/test_api.py::test_static_paths.
describe("staticPath", () => {
  it.each([
    ["/api/v1/meta", "meta.json"],
    ["/api/v1/forecasts/wheat", "forecasts/wheat.json"],
    ["/api/v1/forecasts/wheat/punjab--ludhiana", "forecasts/wheat/punjab--ludhiana.json"],
    ["/api/v1/districts/geojson", "districts/geojson.json"],
    ["/api/v1/districts/punjab--ludhiana/yields?crop=wheat", "districts/punjab--ludhiana/yields/wheat.json"],
  ])("%s -> %s", (api, file) => {
    expect(staticPath(api)).toBe(file);
  });
});
