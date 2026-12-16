// Pruebas del orden adaptable del menú lateral (flota/static/flota/nav-orden.js).
const assert = require("node:assert/strict");
const path = require("node:path");
const { decayed, rank, HALF_LIFE_DAYS } = require(path.join(__dirname, "..", "..", "flota", "static", "flota", "nav-orden.js"));

const DAY = 86400000;
const now = Date.UTC(2026, 11, 16);

// El peso de un uso baja a la mitad cada HALF_LIFE_DAYS días.
assert.equal(decayed({ s: 8, t: now }, now), 8);
assert.ok(Math.abs(decayed({ s: 8, t: now - HALF_LIFE_DAYS * DAY }, now) - 4) < 1e-9);
assert.equal(decayed(undefined, now), 0);

// Lo más usado primero; empates y enlaces sin uso conservan el orden de base.
const base = ["salida", "entrada", "historial", "peajes", "vehiculos"];
const scores = { historial: 9, vehiculos: 9, entrada: 2 };
assert.deepEqual(rank(base, (k) => scores[k] || 0), ["historial", "vehiculos", "entrada", "salida", "peajes"]);
assert.deepEqual(rank(base, () => 0), base);

// Un uso reciente le gana a muchos usos viejos.
const old = decayed({ s: 10, t: now - 70 * DAY }, now);
const recent = decayed({ s: 2, t: now - DAY }, now);
assert.ok(recent > old, `${recent} debería superar a ${old}`);

console.log("nav-orden: ok");
