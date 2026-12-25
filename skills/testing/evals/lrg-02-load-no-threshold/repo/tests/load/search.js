import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 1,
  iterations: 2,
};

export default function () {
  const res = http.get(`${__ENV.BASE_URL}/search?q=book`);
  check(res, { "status is 200": (r) => r.status === 200 });
  sleep(1);
}
