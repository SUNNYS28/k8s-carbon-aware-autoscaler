/**
 * load-tests/spike-load.js
 * k6 spike load test — simulates sudden traffic bursts.
 *
 * Usage:
 *   k6 run spike-load.js
 *   k6 run -e BASE_URL=http://localhost:8000 spike-load.js
 *
 * Pattern:
 *   0→2m: ramp from 2→5 VUs (baseline)
 *   2→4m: spike to 40 VUs (sudden surge)
 *   4→6m: sustained spike at 40 VUs
 *   6→8m: drop back to 5 VUs (recovery)
 *   8→10m: ramp down to 0
 *
 * Purpose:
 *   Tests whether the autoscaler responds quickly enough to traffic spikes.
 *   Compare urgent_scale_up events between custom controller and HPA.
 */
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const STRESS_MS = parseInt(__ENV.STRESS_MS || '200');

const errors = new Counter('spike_errors');

export const options = {
  stages: [
    { duration: '120s', target: 5 },   // Ramp to baseline
    { duration: '60s', target: 40 },   // Spike up
    { duration: '120s', target: 40 },  // Hold spike
    { duration: '60s', target: 5 },    // Drop back
    { duration: '60s', target: 0 },    // Ramp down
  ],
  thresholds: {
    http_req_failed: ['rate<0.10'],     // Allow higher error rate during spike
    http_req_duration: ['p(95)<2000'],  // p95 < 2s (relaxed for spike)
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/stress?duration_ms=${STRESS_MS}`, {
    tags: { name: 'spike-stress' },
  });

  const ok = check(res, {
    'status 200': (r) => r.status === 200,
  });
  if (!ok) errors.add(1);

  sleep(0.2);
}
