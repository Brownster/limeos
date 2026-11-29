import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { decodeStackInventory, readStackInventory, inventoryStale, StackReadError, StackInventoryController, StackManagement, StackPanel, wire } from "./helpers/stack-discovery.mjs";

const clone = () => structuredClone(wire);
const render = props => renderToStaticMarkup(React.createElement(StackManagement, { refresh() {}, ...props }));
function deferred() { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; }
function fakeClock() { let now = 101; let serial = 0; const timers = new Map(); return { now: () => now, schedule(fn, ms) { timers.set(++serial, { fn, ms }); return serial; }, cancel(id) { timers.delete(id); }, advance(at) { now = at; for (const [id, { fn }] of [...timers]) { timers.delete(id); fn(); } }, timers }; }

test("Rust-bound wire preserves replicas, one-offs and exact case paths", () => {
  const value = decodeStackInventory(clone());
  assert.equal(value.stacks[0].working_directory, "/opt/stacks/Media");
  assert.equal(value.stacks[0].services[0].members.length, 3);
  assert.equal(value.stacks[0].counts.one_offs, 1);
  const html = render({ value });
  assert.match(html, /Media/); assert.match(html, /1 of 2 service containers running/);
  assert.match(html, /One-off/); assert.match(html, /Service \/ replica/);
  assert.doesNotMatch(html, />Start<|>Stop<|>Apply<|>Delete</);
});

test("unknown initial state never becomes an empty inventory", () => {
  const html = render({ value: null });
  assert.match(html, /Stack inventory is unavailable/);
  assert.doesNotMatch(html, /No stacks are registered|0 service containers/);
});

test("file conflicts and unsupported source diagnostics reach the UI", () => {
  const value = clone(); value.stacks[0].files = { state: "conflict", candidates: ["compose.yaml", "docker-compose.yml"] };
  assert.match(render({ value }), /Multiple Compose files: compose.yaml, docker-compose.yml/);
  value.stacks[0].files = { state: "unsupported", reason: "environment" };
  assert.match(render({ value }), /unsupported \(environment\)/);
  value.stacks[0].files = { state: "unavailable" };
  assert.match(render({ value }), /source inspection is unavailable/);
});

test("stale UI withholds current counts and labels retained members as previous", () => {
  const html = render({ value: clone(), stale: true });
  assert.match(html, /Current container counts are unknown/);
  assert.match(html, /previously observed members/);
  assert.doesNotMatch(html, /1 of 2 service containers running/);
});

test("decoder refuses malformed, duplicate and oversized member reports", () => {
  for (const change of [v => { v.version = 2; }, v => { v.catalog.sampled_at = null; },
    v => { v.stacks[0].counts.running = 99; }, v => { v.stacks[0].services[0].members.push(v.stacks[0].services[0].members[0]); },
    v => { v.stacks = Array(9).fill(v.stacks[0]); }, v => { v.stacks[0].files = { state: "unsupported", reason: "shell" }; },
    v => { v.stacks[0].services[0].members[0].container.resource = "container:short"; }]) {
    const value = clone(); change(value); assert.throws(() => decodeStackInventory(value), StackReadError);
  }
});

test("age boundaries and clock rollback remain explicit", () => {
  assert.equal(inventoryStale(wire, 190), false); assert.equal(inventoryStale(wire, 191), true);
  assert.equal(inventoryStale(wire, 99), true);
});

test("client uses one fixed GET and preserves bounded server error details", async () => {
  const calls = []; const value = await readStackInventory(new AbortController().signal, async (url, init) => {
    calls.push({ url, init }); return new Response(JSON.stringify(wire));
  });
  assert.equal(value.version, 1); assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/v1/deployment/stacks"); assert.equal(calls[0].init.method, "GET");
  assert.equal(calls[0].init.credentials, "same-origin"); assert.equal(calls[0].init.cache, "no-store");
  await assert.rejects(readStackInventory(new AbortController().signal, async () => new Response(JSON.stringify({ message: "Collection budget exceeded", code: "unavailable", audit_id: "read-1" }), { status: 503 })), error => error.message === "Collection budget exceeded" && error.auditId === "read-1");
});

test("client caps streamed bodies and handles access loss before reading payloads", async () => {
  let cancelled = false;
  const body = new ReadableStream({ start(controller) { controller.enqueue(new Uint8Array(65_537)); }, cancel() { cancelled = true; } });
  await assert.rejects(readStackInventory(new AbortController().signal, async () => new Response(body)), StackReadError);
  assert.equal(cancelled, true);
  for (const status of [401, 403]) {
    await assert.rejects(readStackInventory(new AbortController().signal, async () => new Response("unreadable-private-error", { status })), error => error.status === status);
  }
});

test("concurrent refresh requests coalesce", async () => {
  const task = deferred(); let calls = 0; const clock = fakeClock();
  const controller = new StackInventoryController(() => {}, () => { calls++; return task.promise; }, clock);
  const first = controller.start(); const second = controller.refresh(); assert.equal(first, second);
  await Promise.resolve(); assert.equal(calls, 1); task.resolve(clone()); await first;
  assert.equal(controller.getSnapshot().loading, false); assert.equal(controller.getSnapshot().stale, false); controller.dispose();
});

test("default clock can construct and read without injection", async () => {
  const controller = new StackInventoryController(() => {}, async () => clone());
  await controller.start(); assert.equal(controller.getSnapshot().value.version, 1); controller.dispose();
});

test("failed refresh retains visibly stale data and the next read recovers", async () => {
  let broken = false; const controller = new StackInventoryController(() => {}, async () => { if (broken) throw new Error("Offline"); return clone(); }, fakeClock());
  await controller.start(); broken = true; await controller.refresh();
  assert.equal(controller.getSnapshot().value.stacks.length, 1); assert.equal(controller.getSnapshot().stale, true);
  assert.equal(controller.getSnapshot().error, "Offline"); broken = false; await controller.refresh();
  assert.equal(controller.getSnapshot().stale, false); controller.dispose();
});

test("expiry clears data and signals once; forbidden clears without login expiry", async () => {
  for (const status of [401, 403]) {
    let expired = 0; let denied = false;
    const controller = new StackInventoryController(() => expired++, async () => { if (denied) throw new StackReadError("Access changed", status); return clone(); }, fakeClock());
    await controller.start(); denied = true; await controller.refresh(); await controller.refresh();
    assert.equal(controller.getSnapshot().value, null); assert.equal(expired, status === 401 ? 1 : 0);
    assert.equal(controller.getSnapshot().denied, status === 403); controller.dispose();
  }
});

test("dispose aborts and ignores a late response; strict-effect restart works", async () => {
  const task = deferred(); let signal; let count = 0;
  const controller = new StackInventoryController(() => {}, s => { signal = s; return ++count === 1 ? task.promise : Promise.resolve(clone()); }, fakeClock());
  const old = controller.start(); await Promise.resolve(); controller.dispose(); assert.equal(signal.aborted, true);
  await controller.start(); const before = controller.getSnapshot(); task.resolve(clone()); await old;
  assert.equal(controller.getSnapshot(), before); assert.equal(count, 2); controller.dispose();
});

test("freshness expires without polling, including during a pending refresh", async () => {
  const clock = fakeClock(); const task = deferred(); let count = 0;
  const controller = new StackInventoryController(() => {}, () => ++count === 1 ? Promise.resolve(clone()) : task.promise, clock);
  await controller.start(); const refresh = controller.refresh(); await Promise.resolve();
  clock.advance(191); assert.equal(controller.getSnapshot().stale, true);
  assert.equal(count, 2); task.reject(new Error("Offline")); await refresh; controller.dispose();
});

test("focus refresh marks aged observations stale before a response arrives", async () => {
  const clock = fakeClock(); const task = deferred(); let count = 0; let now = 101;
  clock.now = () => now;
  const controller = new StackInventoryController(() => {}, () => ++count === 1 ? Promise.resolve(clone()) : task.promise, clock);
  await controller.start(); now = 200; const refresh = controller.refresh();
  assert.equal(controller.getSnapshot().stale, true); task.resolve(clone()); await refresh; controller.dispose();
});

test("refresh triggered by a subscriber still coalesces into one request", async () => {
  const task = deferred(); let count = 0; let triggered = false;
  const controller = new StackInventoryController(() => {}, () => { count++; return task.promise; }, fakeClock());
  const unsubscribe = controller.subscribe(() => { if (!triggered) { triggered = true; void controller.refresh(); } });
  const loading = controller.start(); await Promise.resolve();
  const observed = count; task.resolve(clone()); await loading; unsubscribe(); controller.dispose(); assert.equal(observed, 1);
});

test("dispose before dispatch prevents a late request from being started", async () => {
  let count = 0; const controller = new StackInventoryController(() => {}, async () => { count++; return clone(); }, fakeClock());
  const loading = controller.start(); controller.dispose(); await loading; assert.equal(count, 0);
});

test("malformed JSON yields a safe inventory error", async () => {
  await assert.rejects(readStackInventory(new AbortController().signal, async () => new Response("PRIVATE_RAW_INVALID_BODY")), error => error instanceof StackReadError && !error.message.includes("PRIVATE_RAW_INVALID_BODY"));
});

test("stack view ownership changes with principal, grants and session",()=>{
  const props={ principal:"alice",grantRevision:1,csrf:"first",expired() {} };
  const key=StackPanel(props).key;
  for(const change of [{principal:"bob"},{grantRevision:2},{csrf:"second"}]) assert.notEqual(StackPanel({...props,...change}).key,key);
  assert.equal(StackPanel({...props}).key,key);
});
test("transport stops pre-aborted requests and cancels a stalled response body",async()=>{
  const stopped=new AbortController();stopped.abort();let calls=0;
  await assert.rejects(readStackInventory(stopped.signal,async()=>{calls++;return Response.json(wire);}));assert.equal(calls,0);
  const stop=new AbortController();let cancelled=false;
  const pending=readStackInventory(stop.signal,async()=>new Response(new ReadableStream({start(c){c.enqueue(new TextEncoder().encode("{"));},cancel(){cancelled=true;}})));
  await Promise.resolve();await Promise.resolve();stop.abort();await assert.rejects(pending);assert.equal(cancelled,true);
});
test("short remaining server lifetime expires without another read",async()=>{
  const value=clone();value.catalog.valid_for_millis=500;value.engine.valid_for_millis=500;
  const clock=fakeClock();const controller=new StackInventoryController(()=>{},async()=>value,clock);
  await controller.start();assert.equal(controller.getSnapshot().stale,false);
  assert.equal([...clock.timers.values()][0].ms,501);
  clock.advance(102);assert.equal(controller.getSnapshot().stale,true);controller.dispose();
});

test("left-out containers are validated and an older core's absent fields take their defaults", () => {
  const id = n => `container:${String(n).padStart(64, "0")}`;
  const valid = clone();
  valid.omitted_containers = [{ resource: id(9), project: "media", reason: "changing" }, { resource: id(8), project: null, reason: "unsupported" }];
  assert.equal(decodeStackInventory(valid).omitted_containers.length, 2);
  for (const change of [
    v => { v.omitted_containers = {}; }, v => { v.omitted_containers = "none"; }, v => { v.omitted_containers = null; },
    v => { v.omitted_containers = Array(65).fill({ resource: id(9), project: null, reason: "changing" }); },
    v => { v.omitted_containers = [{ resource: "container:short", project: null, reason: "changing" }]; },
    v => { v.omitted_containers = [{ resource: id(9), project: "Bad Name", reason: "changing" }]; },
    v => { v.omitted_containers = [{ resource: id(9), project: null, reason: "gone" }]; },
    v => { v.omitted_containers = [{ resource: id(9), project: null, reason: "changing" }, { resource: id(9), project: null, reason: "unsupported" }]; },
    // A member cannot also be left out.
    v => { v.omitted_containers = [{ resource: v.stacks[0].services[0].members[0].container.resource, project: null, reason: "changing" }]; },
    v => { v.unattributed_containers = -1; }, v => { v.unattributed_containers = "1"; },
    v => { v.truncated_containers = null; v.unattributed_containers = 0; },
    v => { v.stacks[0].issues = ["incomplete_inventory", "incomplete_inventory"]; },
    v => { v.stacks[0].issues = ["unknown_issue"]; },
  ]) {
    const value = clone(); change(value); assert.throws(() => decodeStackInventory(value), StackReadError, String(change));
  }
  const older = clone();
  delete older.truncated_containers; delete older.omitted_containers; delete older.unattributed_containers;
  const decoded = decodeStackInventory(older);
  assert.equal(decoded.truncated_containers, null);
  assert.deepEqual(decoded.omitted_containers, []);
  assert.equal(decoded.unattributed_containers, null);
  assert.doesNotMatch(render({ value: decoded }), /not shown|could not be identified/);
});

test("an inventory with an unidentified container blocks and explains every stack", () => {
  const value = clone();
  value.unattributed_containers = 2;
  value.stacks[0].issues = ["omitted_members", "incomplete_inventory"];
  const html = render({ value: decodeStackInventory(value) });
  assert.match(html, /Compose labels could not be read/);
  assert.match(html, /2 Engine containers&#x27; Compose project could not be identified/);
});

test("a household inventory with more than 16 containers in all decodes (the 16 cap is per whole-stack action)", () => {
  // Synthetic, shaped like a real host: one stack of 14 running services, one
  // stopped stack of 3, a project outside the stacks root with 1.
  const value = clone();
  const id = (n) => `container:${n.toString(16).padStart(64, "0")}`;
  const member = (n, running) => ({ container: { resource: id(n), image: `sha256:${"a".repeat(64)}`, started_at: "2026-11-01T00:00:00Z", running }, one_off: false });
  const service = (name, n, running) => ({ name, declared: true, runtime: running ? "running" : "stopped", counts: { ordinary: 1, running: running ? 1 : 0, one_offs: 0, one_off_running: 0 }, members: [member(n, running)] });
  const stack = value.stacks[0];
  stack.services = Array.from({ length: 14 }, (_, i) => service(`svc${i}`, 100 + i, true));
  stack.counts = { ordinary: 14, running: 14, one_offs: 0, one_off_running: 0 }; stack.runtime = "running";
  value.stacks.push({ ...structuredClone(stack), stack: "chat", project: "chat", working_directory: "/opt/stacks/chat", config_files: ["/opt/stacks/chat/compose.yaml"],
    runtime: "stopped", counts: { ordinary: 3, running: 0, one_offs: 0, one_off_running: 0 },
    services: Array.from({ length: 3 }, (_, i) => service(`chat${i}`, 200 + i, false)) });
  value.other_projects = [{ project: { name: "outside", working_directory: "/srv/outside", config_files: ["/srv/outside/compose.yaml"] }, relation: "not_registered", services: [service("tool", 300, false)] }];
  assert.equal(decodeStackInventory(value).stacks[0].services.length, 14);
  // Still bounded: more than 64 Engine containers in one inventory is refused.
  value.stacks[0].services[0].members = Array.from({ length: 65 }, (_, i) => member(1000 + i, true));
  assert.throws(() => decodeStackInventory(value), StackReadError);
});

test("every stack inventory bound is the core's, reached exactly and refused one past it", () => {
  // Bounds from crates/domain/src/deployment/discovery.rs: 8 stacks, 16 declared
  // services, 64 Engine containers in all (members plus omitted); counts,
  // services and outside projects are bounded only through those.
  const id = (n) => `container:${n.toString(16).padStart(64, "0")}`;
  const member = (n, running = true) => ({ container: { resource: id(n), image: `sha256:${"a".repeat(64)}`, started_at: "2026-11-01T00:00:00Z", running }, one_off: false });
  const tally = (rows) => ({ ordinary: rows.length, running: rows.filter(m => m.container.running).length, one_offs: 0, one_off_running: 0 });
  const service = (name, rows, declared = true) => ({ name, declared, runtime: rows.length ? "running" : "no_containers", counts: tally(rows), members: rows });
  const outside = (i, rows) => ({ project: { name: `outside${i}`, working_directory: `/srv/outside${i}`, config_files: [`/srv/outside${i}/compose.yaml`] }, relation: "not_registered", services: [service("tool", rows)] });
  const accepts = (value, why) => assert.doesNotThrow(() => decodeStackInventory(value), why);
  const refuses = (value, why) => assert.throws(() => decodeStackInventory(value), StackReadError, why);
  const oneStack = (rows) => {
    const value = clone(); const stack = value.stacks.splice(1) && value.stacks[0];
    stack.services = [service("app", rows)]; stack.counts = tally(rows); stack.runtime = "running"; stack.missing_services = 0;
    value.other_projects = []; value.standalone_containers = 0; return value;
  };

  // One stack of 20 containers in one service (counts past 16).
  accepts(oneStack(Array.from({ length: 20 }, (_, i) => member(100 + i))), "20-container stack");
  // 64 members: counts at their bound.
  accepts(oneStack(Array.from({ length: 64 }, (_, i) => member(100 + i))), "64-container stack");
  const over = oneStack(Array.from({ length: 64 }, (_, i) => member(100 + i)));
  over.stacks[0].counts.ordinary = 65; over.stacks[0].counts.running = 65; refuses(over, "count past 64");

  // 17 outside projects, then 64 (one container each), then 65.
  for (const [n, ok] of [[17, true], [64, true], [65, false]]) {
    const value = oneStack([]); value.stacks[0].services = [service("app", [])]; value.stacks[0].counts = tally([]); value.stacks[0].runtime = "no_containers"; value.stacks[0].missing_services = 1;
    value.other_projects = Array.from({ length: n }, (_, i) => outside(i, [member(500 + i)]));
    (ok ? accepts : refuses)(value, `${n} outside projects`);
  }

  // A stack's services: 16 declared plus undeclared services with members, up to 16 + 64.
  const wide = oneStack([]);
  wide.stacks[0].services = [
    ...Array.from({ length: 16 }, (_, i) => service(`declared${i}`, [])),
    ...Array.from({ length: 64 }, (_, i) => service(`extra${i}`, [member(700 + i)], false)),
  ];
  wide.stacks[0].counts = { ordinary: 64, running: 64, one_offs: 0, one_off_running: 0 }; wide.stacks[0].missing_services = 16;
  wide.stacks[0].issues = ["undeclared_services"]; wide.stacks[0].runtime = "partial";
  accepts(wide, "80 services");
  wide.stacks[0].services.push(service("one-more", [])); refuses(wide, "81 services");

  // Services of one outside project: 64, then 65.
  for (const [n, ok] of [[64, true], [65, false]]) {
    const value = oneStack([]); value.stacks[0].counts = tally([]); value.stacks[0].runtime = "no_containers"; value.stacks[0].missing_services = 1;
    value.other_projects = [outside(0, [])];
    value.other_projects[0].services = Array.from({ length: n }, (_, i) => service(`svc${i}`, [member(900 + i)]));
    (ok ? accepts : refuses)(value, `${n} services in one outside project`);
  }

  // Members plus omitted containers share the 64.
  const shared = oneStack(Array.from({ length: 60 }, (_, i) => member(100 + i)));
  shared.truncated_containers = 4; shared.unattributed_containers = 0;
  shared.omitted_containers = Array.from({ length: 4 }, (_, i) => ({ resource: id(5000 + i), project: null, reason: "changing" }));
  accepts(shared, "60 members + 4 omitted");
  shared.omitted_containers.push({ resource: id(6000), project: null, reason: "changing" }); refuses(shared, "60 members + 5 omitted");

  // Stacks: 8, then 9; missing services: 16, then 17.
  const many = clone(); const base = many.stacks[0];
  many.stacks = Array.from({ length: 8 }, (_, i) => ({ ...structuredClone(base), stack: `s${i}`, project: `s${i}`, working_directory: `/opt/stacks/s${i}`, config_files: [`/opt/stacks/s${i}/compose.yaml`],
    services: base.services.map(s => ({ ...structuredClone(s), members: [] , counts: s.counts && tally([]), runtime: s.counts ? "no_containers" : s.runtime })),
    counts: base.counts && tally([]), runtime: base.counts ? "no_containers" : base.runtime }));
  many.other_projects = []; many.omitted_containers = []; many.truncated_containers = 0;
  accepts(many, "8 stacks");
  many.stacks.push({ ...structuredClone(many.stacks[0]), stack: "s8", project: "s8", working_directory: "/opt/stacks/s8", config_files: ["/opt/stacks/s8/compose.yaml"] });
  refuses(many, "9 stacks");
  const missing = oneStack([]); missing.stacks[0].missing_services = 16; accepts(missing, "16 missing services");
  missing.stacks[0].missing_services = 17; refuses(missing, "17 missing services");
});
