/* Tests for builder.js — run with:  node test_builder.js
 *
 * builder.js is a port of calltree.py, so these pin the behaviour both are
 * expected to have: linking rules, the layer cap, filters, direction, cycle
 * safety, and number normalisation.
 */
"use strict";
const CT = require("./builder.js");

/* ---- tiny harness ---- */
let passed = 0, failed = 0;
function check(name, actual, expected) {
  const a = JSON.stringify(actual), e = JSON.stringify(expected);
  if (a === e) { passed++; console.log("  ok   " + name); }
  else { failed++; console.log("  FAIL " + name + "\n       expected " + e + "\n       actual   " + a); }
}
function ok(name, cond) { check(name, !!cond, true); }
function group(name) { console.log("\n" + name); }

/* ---- fixtures ---- */
const ANCHOR = Date.parse("2026-07-20T12:00:00Z") / 1000;
const iso = (mins) => new Date((ANCHOR + mins * 60) * 1000).toISOString();
const rec = (id, from, to, a, b) => ({
  call_id: id, caller: from, receiver: to, start_time: iso(a), end_time: iso(b)
});
const N = (i) => "+1555010" + String(i).padStart(4, "0");

const CASCADE = [
  rec("c001", N(2), N(1), 0, 2),
  rec("c002", N(3), N(1), -1, 0.5),
  rec("c003", N(4), N(2), -10, -4),
  rec("c004", N(5), N(2), -2, -0.5),
  rec("c005", N(6), N(3), -8, -5),
  rec("c006", N(7), N(4), -20, -13),
  rec("c007", N(8), N(5), -9, -6),
  rec("c008", N(9), N(7), -30, -22),
];
const DECOYS = [
  rec("d001", N(50), N(2), -3, -2.917),   // 5s — dropped by minimal_call_length
  rec("d002", N(51), N(2), -180, -175),   // right number, gap far beyond window
  rec("d003", N(52), N(1), -180, -175),   // reaches sink, but off-anchor
  rec("d004", N(1), N(53), 1, 3),         // right time, wrong direction
];
const ALL = CASCADE.concat(DECOYS);

const flatten = (out) => {
  const acc = [];
  out.forests.forEach(f => f.trees.forEach(function w(n) { acc.push(n); n.children.forEach(w); }));
  return acc;
};
const ids = (out) => flatten(out).map(n => n.call_id).sort();
const kids = (n) => n.children.map(c => c.call_id);

function run(records, params) {
  const parsed = CT.parseRecords(records, null, params.minimalCallLength || 0);
  if (parsed.errors.length) throw new Error("parse errors: " + JSON.stringify(parsed.errors));
  return CT.buildForests(parsed.calls, params);
}

const UP = {
  timeStamp: "2026-07-20T12:00:00Z",
  timeDifferenceBetweenCalls: 300,
  phoneNumbersExpansion: [N(1)],
  isTreeUp: true,
  maxLayers: 4,
  minimalCallLength: 30,
};

/* ---- 1. the planted cascade ---- */
group("cascade (up, window 300s, 4 layers, min 30s)");
{
  const out = run(ALL, UP);
  const f = out.forests[0];
  const tree = (id) => f.trees.find(t => t.call_id === id);

  check("two root calls", f.trees.length, 2);
  check("eight calls total", flatten(out).length, 8);
  check("only cascade ids", ids(out), ["c001","c002","c003","c004","c005","c006","c007","c008"]);
  // roots are sorted chronologically; Python's test_roots_sorted_chronologically
  // pins the identical order. If these two ever disagree, the port has drifted.
  check("roots sorted chronologically", f.trees.map(t => t.call_id), ["c002", "c001"]);
  check("root c001 children", kids(tree("c001")), ["c003", "c004"]);
  check("c003 -> c006", kids(tree("c001").children[0]), ["c006"]);
  check("c006 -> c008", kids(tree("c001").children[0].children[0]), ["c008"]);
  check("c004 -> c007", kids(tree("c001").children[1]), ["c007"]);
  check("root c002 children", kids(tree("c002")), ["c005"]);
  check("deepest layer", Math.max(...flatten(out).map(n => n.layer)), 3);
}

/* ---- 2. every decoy is rejected for its own reason ---- */
group("decoys");
{
  const out = run(ALL, UP);
  const got = ids(out);
  ok("d001 dropped (too short)", !got.includes("d001"));
  ok("d002 dropped (gap beyond window)", !got.includes("d002"));
  ok("d003 dropped (off-anchor)", !got.includes("d003"));
  ok("d004 dropped (wrong direction)", !got.includes("d004"));

  // and d001 is excluded ONLY by the length filter, not by accident
  const loose = run(ALL, Object.assign({}, UP, { minimalCallLength: 0 }));
  ok("d001 returns at min length 0", ids(loose).includes("d001"));
  ok("d002 still gone at min length 0", !ids(loose).includes("d002"));
}

/* ---- 3. layer cap ---- */
group("max_layers");
{
  const one = run(ALL, Object.assign({}, UP, { maxLayers: 1 }));
  check("1 layer = 5 calls", flatten(one).length, 5);
  check("1 layer, deepest is 1", Math.max(...flatten(one).map(n => n.layer)), 1);

  const zero = run(ALL, Object.assign({}, UP, { maxLayers: 0 }));
  check("0 layers = roots only", flatten(zero).length, 2);
}

/* ---- 4. direction ---- */
group("down-tree");
{
  const out = run(ALL, {
    timeStamp: "2026-07-20T11:30:00Z",   // anchored at the cascade's origin
    timeDifferenceBetweenCalls: 300,
    phoneNumbersExpansion: [N(9)],
    isTreeUp: false,
    maxLayers: 4,
    minimalCallLength: 30,
  });
  // d004 belongs here: it is a decoy for the UP direction only. Read forwards,
  // the sink calling onwards is a real 5th layer of the cascade.
  check("diverging chain", ids(out), ["c001", "c003", "c006", "c008", "d004"]);
  check("starts at c008", out.forests[0].trees[0].call_id, "c008");
  check("c008 -> c006", kids(out.forests[0].trees[0]), ["c006"]);
  check("d004 is the deepest layer",
    flatten(out).find(n => n.call_id === "d004").layer, 4);

  // ...and the layer cap still governs it
  const capped = run(ALL, {
    timeStamp: "2026-07-20T11:30:00Z", timeDifferenceBetweenCalls: 300,
    phoneNumbersExpansion: [N(9)], isTreeUp: false,
    maxLayers: 3, minimalCallLength: 30,
  });
  ok("d004 cut at 3 layers", !ids(capped).includes("d004"));
}

/* ---- 5. overlapping calls must link ---- */
group("overlap");
{
  const out = run([
    rec("p", N(20), N(10), 0, 2),
    rec("q", N(30), N(20), -1, 1),   // still running when p starts
  ], Object.assign({}, UP, { phoneNumbersExpansion: [N(10)] }));
  check("overlapping child links", kids(out.forests[0].trees[0]), ["q"]);
}

/* ---- 6. a cycle must stop the branch, not hang ---- */
group("cycle safety");
{
  const out = run([
    rec("x1", N(41), N(40), -5, -4),   // B -> A
    rec("x2", N(40), N(41), -10, -9),  // A -> B, earlier
  ], Object.assign({}, UP, { phoneNumbersExpansion: [N(40)], maxLayers: 6 }));
  check("cycle stops at 2 calls", flatten(out).length, 2);
  check("deepest layer is 1", Math.max(...flatten(out).map(n => n.layer)), 1);
}

/* ---- 6b. fan-out limit (mirrors tests/test_builder.py::TestFanOutLimit) ---- */
group("fan-out limit");
{
  const hub = [rec("root", N(60), N(10), 0, 2)];
  for (let i = 0; i < 12; i++) hub.push(rec("h" + String(i).padStart(2, "0"),
    N(100 + i), N(60), -6 - i * 0.1, -3));

  const uncapped = run(hub, Object.assign({}, UP, { phoneNumbersExpansion: [N(10)] }));
  check("uncapped takes everything", kids(uncapped.forests[0].trees[0]).length, 12);

  const capped = run(hub, Object.assign({}, UP,
    { phoneNumbersExpansion: [N(10)], fanOutLimit: 5 }));
  check("capped to five", kids(capped.forests[0].trees[0]).length, 5);
  ok("node flagged truncated", capped.forests[0].trees[0].truncated === true);
  check("truncated counted in meta", capped.meta.truncated_nodes, 1);

  const three = run(hub, Object.assign({}, UP,
    { phoneNumbersExpansion: [N(10)], fanOutLimit: 3 }));
  check("truncation keeps earliest", kids(three.forests[0].trees[0]),
    ["h11", "h10", "h09"]);

  let threw = false;
  try {
    run(hub, Object.assign({}, UP, { phoneNumbersExpansion: [N(10)], fanOutLimit: 0 }));
  } catch (e) { threw = true; }
  ok("zero limit rejected", threw);
}

/* ---- 7. number normalisation ---- */
group("normalisation");
{
  check("formatting stripped", CT.normalizeNumber("+1 (555) 010-0002"), "+15550100002");
  check("national form kept distinct", CT.normalizeNumber("05551234"), "05551234");
  const out = run([
    rec("m1", "+1 (555) 010-0002", N(1), 0, 2),
    rec("m2", N(4), "+1-555-010-0002", -10, -4),
  ], UP);
  check("formatted numbers still link", kids(out.forests[0].trees[0]), ["m2"]);
}

/* ---- 8. parse errors are reported, not swallowed ---- */
group("parsing");
{
  const p = CT.parseRecords([
    { call_id: "good", caller: "1", receiver: "2",
      start_time: "2026-07-20T12:00:00Z", end_time: "2026-07-20T12:01:00Z" },
    { call_id: "nofield", caller: "1" },
    { call_id: "backwards", caller: "1", receiver: "2",
      start_time: "2026-07-20T12:05:00Z", end_time: "2026-07-20T12:00:00Z" },
  ], null, 0);
  check("one good record", p.calls.length, 1);
  check("two problems reported", p.errors.length, 2);
  ok("missing field named", /missing field/.test(p.errors[0].message));
  ok("reversed times named", /precedes/.test(p.errors[1].message));
  check("naive timestamps read as UTC",
    CT.toEpoch("2026-07-20T12:00:00"), CT.toEpoch("2026-07-20T12:00:00Z"));
}

/* ---- 9. search bounds ---- */
group("search bounds");
{
  const [since, until] = CT.searchBounds({
    timeStamp: ANCHOR, timeDifferenceBetweenCalls: 300,
    maxLayers: 4, isTreeUp: true, maxCallDuration: 3600
  });
  ok("up-tree reaches backwards", since < ANCHOR - 4 * 3600);
  check("up-tree stops just after anchor", until, ANCHOR + 300);
}

console.log("\n" + passed + " passed, " + failed + " failed");
process.exit(failed ? 1 : 0);
