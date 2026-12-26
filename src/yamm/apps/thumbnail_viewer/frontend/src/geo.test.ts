import assert from "node:assert/strict";
import { test } from "node:test";
import {
  clusterPoints,
  clusterSize,
  countryName,
  describePlace,
  formatAltitude,
  formatPosition,
  type MapPoint,
  osmLink,
  plainPosition,
  pointsInside,
  sourceLabel,
} from "./geo.ts";

test("positions read the German way", () => {
  assert.equal(formatPosition({ latitude: 48.137123, longitude: 11.575491 }), "48,13712° N · 11,57549° O");
  assert.equal(formatPosition({ latitude: -33.8688, longitude: -70.65 }), "33,86880° S · 70,65000° W");
  assert.equal(plainPosition({ latitude: 48.1371234, longitude: -11.5 }), "48.137123, -11.500000");
  assert.equal(formatAltitude(null), null);
  assert.match(formatAltitude(1520.4) ?? "", /^1\.?520 m$/);
});

test("link to OpenStreetMap", () => {
  assert.equal(
    osmLink({ latitude: 48.137, longitude: 11.575 }),
    "https://www.openstreetmap.org/?mlat=48.137000&mlon=11.575000#map=15/48.137000/11.575000",
  );
});

test("country and place names", () => {
  assert.equal(countryName("DE"), "Deutschland");
  assert.equal(countryName("xq"), "XQ");
  assert.equal(
    describePlace({ name: "Munich", region: "Bavaria", country_code: "DE", distance_km: 0.4 }),
    "Munich, Bavaria, Deutschland",
  );
  assert.equal(describePlace({ name: "Apia", region: null, country_code: "WS", distance_km: 12.6 }), "Apia, Samoa (~13 km)");
  assert.equal(sourceLabel("user"), "von Hand");
  assert.equal(sourceLabel(null), null);
});

// a flat projection: one degree = 100 px
const flat = (lat: number, lon: number) => ({ x: lon * 100, y: -lat * 100 });

test("points close on the screen become one group at their mean", () => {
  const points: MapPoint[] = [
    [1, 48.1, 11.5],
    [2, 48.12, 11.52],
    [3, 52.5, 13.4],
  ];
  const groups = clusterPoints(points, flat, 60);
  assert.equal(groups.length, 2);
  assert.deepEqual(groups[0].ids, [1, 2]); // biggest first
  assert.ok(Math.abs(groups[0].latitude - 48.11) < 1e-9);
  assert.ok(Math.abs(groups[0].longitude - 11.51) < 1e-9);
  assert.deepEqual([groups[0].south, groups[0].north, groups[0].west, groups[0].east], [48.1, 48.12, 11.5, 11.52]);
  assert.deepEqual(groups[1].ids, [3]);
  assert.equal(clusterPoints([], flat).length, 0);
});

test("points inside an area, also across the date line", () => {
  const points: MapPoint[] = [
    [1, 10, 179.5],
    [2, 10, -179.5],
    [3, 10, 0],
    [4, 40, 179.5],
  ];
  const across = pointsInside(points, { south: 0, north: 20, west: 179, east: -179 });
  assert.deepEqual(across.map(([id]) => id), [1, 2]);
  const plain = pointsInside(points, { south: 0, north: 20, west: -10, east: 10 });
  assert.deepEqual(plain.map(([id]) => id), [3]);
});

test("marker size grows with the logarithm", () => {
  assert.equal(clusterSize(1), 24);
  assert.equal(clusterSize(10), 32);
  assert.equal(clusterSize(1_000_000), 56);
});
