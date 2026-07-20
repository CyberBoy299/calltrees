/* Call-tree builder — a JS port of calltree.py's linking and BFS expansion.
 *
 * Used by sandbox.html (paste records, see trees) and by test_builder.js.
 * Kept behaviourally identical to the Python so the sandbox is a real test of
 * the algorithm and not merely a lookalike. If you change one, change both --
 * test_builder.js pins the expected shapes.
 *
 * Loads as a browser global (window.CallTree) or a CommonJS module.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.CallTree = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var DEFAULT_MAX_CALL_DURATION = 4 * 3600;
  var HAS_TZ = /([zZ]|[+-]\d{2}:?\d{2})$/;

  function toEpoch(value) {
    if (typeof value === "number") return value;
    if (typeof value === "string") {
      var text = value.trim();
      // naive timestamps are treated as UTC, matching records.to_epoch
      var ms = Date.parse(HAS_TZ.test(text) ? text : text + "Z");
      if (isNaN(ms)) throw new Error("cannot read a timestamp from " + JSON.stringify(value));
      return ms / 1000;
    }
    throw new Error("cannot read a timestamp from " + JSON.stringify(value));
  }

  function normalizeNumber(raw) {
    if (raw === null || raw === undefined) return "";
    var text = String(raw).trim();
    var digits = text.replace(/\D/g, "");
    return text.charAt(0) === "+" ? "+" + digits : digits;
  }

  var DEFAULT_FIELDS = {
    call_id: "call_id", caller: "caller", receiver: "receiver",
    start: "start_time", end: "end_time"
  };

  /* Parse raw records. Returns calls plus per-record problems, so the sandbox
   * can show what was rejected instead of silently dropping it. */
  function parseRecords(records, fields, minimalCallLength) {
    fields = Object.assign({}, DEFAULT_FIELDS, fields || {});
    minimalCallLength = minimalCallLength || 0;
    var calls = [], errors = [], tooShort = 0;

    if (!Array.isArray(records)) throw new Error("records must be a JSON array");

    records.forEach(function (record, i) {
      try {
        if (record === null || typeof record !== "object")
          throw new Error("not an object");
        [fields.caller, fields.receiver, fields.start, fields.end].forEach(function (k) {
          if (!(k in record)) throw new Error("missing field \"" + k + "\"");
        });
        var start = toEpoch(record[fields.start]);
        var end = toEpoch(record[fields.end]);
        if (end < start) throw new Error("end_time precedes start_time");
        var call = {
          call_id: String(record[fields.call_id] !== undefined ? record[fields.call_id] : i),
          caller: normalizeNumber(record[fields.caller]),
          receiver: normalizeNumber(record[fields.receiver]),
          start: start, end: end, duration_sec: end - start
        };
        if (call.duration_sec < minimalCallLength) { tooShort++; return; }
        calls.push(call);
      } catch (e) {
        errors.push({ index: i, message: e.message });
      }
    });

    return { calls: calls, errors: errors, tooShort: tooShort };
  }

  function indexCalls(calls) {
    var to = {}, from = {};
    calls.forEach(function (c) {
      (to[c.receiver] = to[c.receiver] || []).push(c);
      (from[c.caller] = from[c.caller] || []).push(c);
    });
    return { to: to, from: from };
  }

  function links(parent, child, window_, isTreeUp) {
    if (isTreeUp) {
      return child.receiver === parent.caller &&
             child.start <= parent.end &&
             parent.start - child.end <= window_;
    }
    return child.caller === parent.receiver &&
           child.end >= parent.start &&
           child.start - parent.end <= window_;
  }

  function pivot(call, isTreeUp) { return isTreeUp ? call.caller : call.receiver; }

  /* Total order matching Python's Call ordering (start, end, call_id).
   * Both implementations must sort identically or the same input produces
   * differently ordered trees. */
  function byCallOrder(a, b) {
    if (a.start !== b.start) return a.start - b.start;
    if (a.end !== b.end) return a.end - b.end;
    return a.call_id < b.call_id ? -1 : a.call_id > b.call_id ? 1 : 0;
  }

  /* The widest time range any call in the forest can occupy. Mirrors
   * calltree.search_bounds(); the sandbox has every record in memory, so this
   * only matters for parity with the fetching path. */
  function searchBounds(params) {
    var anchor = toEpoch(params.timeStamp);
    var w = params.timeDifferenceBetweenCalls;
    var maxDur = params.maxCallDuration || DEFAULT_MAX_CALL_DURATION;
    var reach = params.maxLayers * (w + maxDur) + maxDur;
    return params.isTreeUp
      ? [anchor - w - reach, anchor + w]
      : [anchor - w, anchor + w + reach];
  }

  function buildForests(calls, params) {
    var anchor = toEpoch(params.timeStamp);
    var w = params.timeDifferenceBetweenCalls;
    var up = !!params.isTreeUp;
    var index = indexCalls(calls);
    var side = up ? index.to : index.from;

    var seeds = (params.phoneNumbersExpansion || []).map(normalizeNumber).filter(Boolean);
    var limit = params.fanOutLimit === undefined || params.fanOutLimit === null ||
                params.fanOutLimit === "" ? null : Number(params.fanOutLimit);
    if (limit !== null && (!isFinite(limit) || limit < 1))
      throw new Error("fanOutLimit must be at least 1 when set");
    var truncatedNodes = 0;
    var forests = [];
    var frontier = [];

    seeds.forEach(function (seed) {
      var roots = (side[seed] || []).filter(function (c) {
        return c.start <= anchor + w && c.end >= anchor - w;
      }).sort(byCallOrder).map(function (c) {
        return Object.assign({}, c, { layer: 0, children: [], truncated: false });
      });
      forests.push({ seed: seed, trees: roots });
      roots.forEach(function (n) { frontier.push({ node: n, seen: [seed] }); });
    });

    for (var layer = 0; layer < params.maxLayers; layer++) {
      if (!frontier.length) break;

      // a number already on this branch stops it, rather than looping
      var pending = frontier.filter(function (e) {
        return e.seen.indexOf(pivot(e.node, up)) === -1;
      });
      if (!pending.length) break;

      var next = [];
      pending.forEach(function (entry) {
        var p = pivot(entry.node, up);
        var branchSeen = entry.seen.concat([p]);

        var candidates = (side[p] || []).filter(function (child) {
          return child.call_id !== entry.node.call_id &&
                 links(entry.node, child, w, up);
        }).sort(byCallOrder);

        // a hub number would otherwise expand into thousands of children
        if (limit !== null && candidates.length > limit) {
          entry.node.truncated = true;
          truncatedNodes++;
          candidates = candidates.slice(0, limit);
        }

        candidates.forEach(function (child) {
          var childNode = Object.assign({}, child, {
            layer: entry.node.layer + 1, children: [], truncated: false
          });
          entry.node.children.push(childNode);
          next.push({ node: childNode, seen: branchSeen });
        });
      });
      frontier = next;
    }

    return {
      meta: {
        anchor: typeof params.timeStamp === "string"
          ? params.timeStamp : new Date(anchor * 1000).toISOString(),
        window: w,
        max_layers: params.maxLayers,
        minimal_call_length: params.minimalCallLength || 0,
        fan_out_limit: limit,
        truncated_nodes: truncatedNodes,
        direction: up ? "up" : "down"
      },
      forests: forests
    };
  }

  return {
    toEpoch: toEpoch,
    normalizeNumber: normalizeNumber,
    parseRecords: parseRecords,
    searchBounds: searchBounds,
    links: links,
    buildForests: buildForests,
    DEFAULT_FIELDS: DEFAULT_FIELDS
  };
});
