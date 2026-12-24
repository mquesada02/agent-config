export function searchPath(term) {
  return `/search?q=${encodeURIComponent(term)}`;
}
