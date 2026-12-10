/** Where an API response lives in the static snapshot. Must match `static_path` in
 *  src/krishicast/site.py; both are tested against the same examples. */
export function staticPath(apiPath: string): string {
  const [path = "", query = ""] = apiPath.split("?");
  let rel = path.replace(/^\/api\/v1\//, "").replace(/^\/+|\/+$/g, "");
  if (query.startsWith("crop=")) rel = `${rel}/${query.slice("crop=".length)}`;
  return `${rel}.json`;
}
