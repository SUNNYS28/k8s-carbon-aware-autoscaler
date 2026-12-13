/**
 * load-tests/daily-cycle.js
 * k6 compressed daily-cycle load test — models gradual morning ramp,
 * midday plateau, evening peak, and overnight cool-down.
 *
 * Usage:
 *   k6 run load-tests/daily-cycle.js
 *   k6 run -e BASE_URL=http://localhost:8000 load-tests/daily-cycle.js
 */
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const STRESS_MS = parseInt(__ENV.STRESS_MS || '120');

const errors = new Counter('daily_cycle_errors');

export const options = {
  stages: [
    { duration: '45s', target: 4 },   // Overnight baseline
    { duration: '60s', target: 15 },  // Morning ramp
    { duration: '60s', target: 12 },  // Midday dip
    { duration: '60s', target: 28 },  // Evening peak
    { duration: '45s', target: 6 },   // Night cool-down
    { duration: '30s', target: 0 },   // Ramp to zero
  ],
  thresholds: {
    http_req_failed: ['rate<0.05'],
    http_req_duration: ['p(95)<1500'],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/stress?duration_ms=${STRESS_MS}`, {
    tags: { name: 'daily-stress' },
  });

  const ok = check(res, {
    'status 200': (r) => r.status === 200,
  });
  if (!ok) errors.add(1);

  sleep(0.3);
}

