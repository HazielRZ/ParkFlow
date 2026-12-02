import ws from 'k6/ws';
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Rate } from 'k6/metrics';

const wsBroadcastLatency = new Trend('ws_broadcast_latency_ms', true);
const wsDeliverySuccess = new Rate('ws_delivery_success');

export const options = {
  stages: [
    { duration: '10s', target: 25 },
    { duration: '20s', target: 50 },
    { duration: '10s', target: 0 },
  ],
  thresholds: {
    ws_broadcast_latency_ms: ['p(95)<3000', 'max<3000'], // RNF-01 <= 3 s
    ws_delivery_success: ['rate>0.99'],
  },
};

const BASE_HTTP = __ENV.PARKFLOW_HTTP_URL || 'http://127.0.0.1:8000';
const BASE_WS = __ENV.PARKFLOW_WS_URL || 'ws://127.0.0.1:8000/ws/parking-states';

export default function () {
  const res = ws.connect(BASE_WS, {}, function (socket) {
    socket.on('open', function () {
      if (__ITER % 5 === 0) {
        const sentAt = Date.now();
        const payload = JSON.stringify({
          schema_version: '1.0.0',
          camera_id: 'cam-itm-campus1-01',
          parking_lot_id: 'lot-itm-central',
          zone_id: 'zone-docentes-a',
          frame_sequence: __VU * 1000 + __ITER,
          detected_at: new Date(sentAt).toISOString(),
          events: [
            {
              spot_id: 'poly-itm-a01',
              slot_name: 'A-01',
              zone_id: 'zone-docentes-a',
              status: __ITER % 2 === 0 ? 'Ocupado' : 'Libre',
              iou: __ITER % 2 === 0 ? 0.84 : 0.04,
              confidence: 0.93,
              vehicle_class: __ITER % 2 === 0 ? 'car' : null,
            },
          ],
        });
        http.post(`${BASE_HTTP}/api/v1/inference/states`, payload, {
          headers: { 'Content-Type': 'application/json' },
        });
      }
    });

    socket.on('message', function (raw) {
      const msg = JSON.parse(raw);
      if (msg.event === 'parking_state_updated' && msg.timestamp) {
        const latencyMs = Math.max(0, Date.now() - Date.parse(msg.timestamp));
        wsBroadcastLatency.add(latencyMs);
        wsDeliverySuccess.add(latencyMs <= 3000);
      }
    });

    socket.setTimeout(function () {
      socket.close();
    }, 2500);
  });

  check(res, { 'WebSocket handshake 101': (r) => r && r.status === 101 });
  sleep(0.5);
}