export function normalizePolygon(vertices, referenceWidth, referenceHeight) {
  return vertices.map(([x, y]) => [
    Number((x / referenceWidth).toFixed(6)),
    Number((y / referenceHeight).toFixed(6)),
  ]);
}

export function denormalizePolygon(vertices, referenceWidth, referenceHeight) {
  return vertices.map(([x, y]) => [
    x * referenceWidth,
    y * referenceHeight,
  ]);
}

export function polygonArea(vertices) {
  if (!Array.isArray(vertices) || vertices.length < 3) return 0;
  let area = 0;
  for (let i = 0; i < vertices.length; i += 1) {
    const [x1, y1] = vertices[i];
    const [x2, y2] = vertices[(i + 1) % vertices.length];
    area += x1 * y2 - x2 * y1;
  }
  return Math.abs(area / 2);
}

export function pointInPolygon(point, vertices) {
  const [px, py] = point;
  let inside = false;
  for (let i = 0, j = vertices.length - 1; i < vertices.length; j = i++) {
    const [xi, yi] = vertices[i];
    const [xj, yj] = vertices[j];
    if ((yi > py) !== (yj > py) &&
      px < ((xj - xi) * (py - yi)) / (yj - yi || 1e-12) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

export function segmentsIntersect(a, b, c, d) {
  const cross = (p, q, r) =>
    (q[0] - p[0]) * (r[1] - p[1]) -
    (q[1] - p[1]) * (r[0] - p[0]);
  const abC = cross(a, b, c);
  const baD = cross(b, a, d);
  return ((abC >= 0) !== (cross(a, b, d) >= 0)) &&
    ((baD >= 0) !== (cross(b, a, c) >= 0));
}

export function polygonsIntersect(a, b) {
  if (!a.length || !b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    for (let j = 0; j < b.length; j += 1) {
      if (segmentsIntersect(a[i], a[(i + 1) % a.length], b[j], b[(j + 1) % b.length])) {
        return true;
      }
    }
  }
  return pointInPolygon(a[0], b) || pointInPolygon(b[0], a);
}
