/**
 * load-tests/spike-arrival-rate.js
 * Open-loop k6 spike load test using ramping-arrival-rate so both HPA and
 * the custom controller receive the EXACT same offered request rate schedule
 * regardless of response latency.
 *
 * Usage:
 *   k6 run -e BASE_URL=http://sample-workload.autoscaler.svc.cluster.local:8000 load-tests/spike-arrival-rate.js
 */
import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const STRESS_MS = parseInt(__ENV.STRESS_MS || '100');

const errors = new Counter('spike_arrival_errors');

export const options = {
  scenarios: {
    open_loop_spike: {
      executor: 'ramping-arrival-rate',
      startRate: 1,
      timeUnit: '1s',
      preAllocatedVUs: 20,
      maxVUs: 80,
      stages: [
        { duration: '90s', target: 1 },   // Idle/baseline (~100% of 100m CPU request on 1 pod)
        { duration: '60s', target: 14 },  // Spike ramp-up
        { duration: '120s', target: 14 }, // Sustained spike within 5-pod capacity
        { duration: '60s', target: 1 },   // Ramp back down
        { duration: '60s', target: 1 },   // Recovery
      ],
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.05'],
    http_req_duration: ['p(95)<2000'],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/stress?duration_ms=${STRESS_MS}`, {
    tags: { name: 'spike-arrival-stress' },
  });

  const ok = check(res, {
    'status 200': (r) => r.status === 200,
  });
  if (!ok) errors.add(1);
}

