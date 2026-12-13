/**
 * load-tests/steady-load.js
 * k6 steady load test for the sample workload.
 *
 * Usage:
 *   k6 run steady-load.js
 *   k6 run -e BASE_URL=http://localhost:8000 steady-load.js
 *   k6 run -e BASE_URL=http://localhost:8000 -e VUS=20 -e DURATION=300s steady-load.js
 *
 * Purpose:
 *   Maintains a constant number of virtual users (VUs) for a fixed duration.
 *   Use this to establish a baseline load level for comparison.
 */
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const VUS = parseInt(__ENV.VUS || '10');
const DURATION = __ENV.DURATION || '120s';

// Custom metrics
const errors = new Counter('custom_errors');
const stressLatency = new Trend('stress_endpoint_latency', true);

export const options = {
  vus: VUS,
  duration: DURATION,
  thresholds: {
    http_req_failed: ['rate<0.05'],          // <5% error rate
    http_req_duration: ['p(95)<500'],        // p95 < 500ms
    custom_errors: ['count<10'],
  },
};

export default function () {
  // Main stress endpoint — CPU-bound work
  const stressRes = http.get(`${BASE_URL}/stress`, {
    tags: { name: 'stress' },
  });
  stressLatency.add(stressRes.timings.duration);

  const ok = check(stressRes, {
    'status 200': (r) => r.status === 200,
    'response has elapsed_ms': (r) => {
      try {
        return JSON.parse(r.body).elapsed_ms !== undefined;
      } catch {
        return false;
      }
    },
  });
  if (!ok) errors.add(1);

  // Also hit root endpoint to test basic connectivity
  const rootRes = http.get(`${BASE_URL}/`, {
    tags: { name: 'root' },
  });
  check(rootRes, { 'root 200': (r) => r.status === 200 });

  sleep(0.5);
}
