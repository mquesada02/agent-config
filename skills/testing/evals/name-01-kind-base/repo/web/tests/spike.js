import http from 'k6/http'

export const options = { vus: 1, duration: '1s', thresholds: { http_req_failed: ['rate<0.01'] } }

export default function () {
  http.get('http://127.0.0.1:3000/cart')
}
