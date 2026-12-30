import http from 'k6/http';
import { check } from 'k6';

export default function () {
  check(http.get(`${__ENV.BASE_URL}/search`), { ok: (r) => r.status === 200 });
}
