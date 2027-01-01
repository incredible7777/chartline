"use strict";
const $ = (id) => document.getElementById(id),
  canvas = $("chart"),
  ctx = canvas.getContext("2d");
const layers = {
  runways: ["Runways", "#f1f6fc", "Runway"],
  taxiways: ["Taxiways", "#f8c65b", "Taxiway"],
  buildings: ["Buildings", "#b09aff", "Building"],
  stands: ["Stands", "#43dcdb", "Stand"],
  hotSpots: ["Hotspots", "#ff7566", "Hotspot"],
  lights: ["Lights", "#baff67", "Light"],
};
let data,
  features = [],
  visible = new Set(Object.keys(layers)),
  selected,
  origin = [0, 0],
  sx = 1,
  sy = 1;
let W = 1,
  H = 1,
  zoom = 1,
  cx = 0,
  cy = 0,
  drag = null,
  highlight = null,
  noticeTimer;
const project = ([lat, lon]) => [
  (lon - origin[1]) * sx,
  (origin[0] - lat) * sy,
];
const screen = ([x, y]) => [(x - cx) * zoom + W / 2, (y - cy) * zoom + H / 2];
const world = (x, y) => [(x - W / 2) / zoom + cx, (y - H / 2) / zoom + cy];
function el(tag, str, parent, cls = "") {
  let e = document.createElement(tag);
  e.textContent = str;
  e.className = cls;
  parent.append(e);
  return e;
}
function notify(message) {
  $("notice").textContent = message;
  $("notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($("notice").hidden = true), 6500);
}
function display(json, source) {
  data = json;
  selected = null;
  features = [];
  visible = new Set(Object.keys(layers));
  $("detail").hidden = true;
  const points = data.runways.flatMap((r) => r.ends.map((e) => e.threshold));
  origin = [0, 1].map(
    (i) => points.reduce((s, p) => s + p[i], 0) / points.length,
  );
  const phi = (origin[0] * Math.PI) / 180,
    w = Math.sqrt(1 - 0.00669438 * Math.sin(phi) ** 2);
  sx = (111319.49 * Math.cos(phi)) / w;
  sy = 110574.28 / w ** 3;
  for (const [key, items] of Object.entries(layers)) {
    if (key === "taxiways") {
      for (const [id, lines] of Object.entries(data[key]))
        for (const line of lines) {
          features.push({ key, id, pts: line.map(project), line });
        }
    } else
      for (const item of data[key]) {
        const pts =
          key === "runways"
            ? item.ends.map((e) => project(e.threshold))
            : [project(item.point)];
        features.push({ key, id: item.id ?? "Unlabelled", pts, item });
      }
  }
  $("source").textContent = source;
  $("icao").textContent = data.icao || "Chart";
  $("stats").textContent =
    points.length +
    " thresholds · " +
    data.review.length +
    " page" +
    (data.review.length === 1 ? "" : "s");
  $("empty").hidden = true;
  $("save").disabled = false;
  $("search").value = "";
  $("quality").textContent =
    "Review extraction (" + data.review.flatMap((r) => r.warnings).length + ")";
  $("json").textContent = JSON.stringify(data, null, 2);
  showJSON(false);
  makeLayers();
  search();
  fit();
}
function makeLayers() {
  const box = $("layers");
  box.replaceChildren();
  for (const [key, [name, color]] of Object.entries(layers)) {
    let row = el("label", "", box, "layer"),
      cb = el("input", "", row);
    cb.type = "checkbox";
    cb.checked = visible.has(key);
    cb.setAttribute("aria-label", name);
    el("span", "", row, "swatch").style.setProperty("--sw", color);
    el("span", name, row, "grow");
    el("b", Object.keys(data[key]).length.toLocaleString(), row);
    cb.onchange = () => {
      if (cb.checked) visible.add(key);
      else visible.delete(key);
      syncLayers();
    };
  }
  $("all").textContent = visible.size ? "Hide all" : "Show all";
}
function syncLayers() {
  if (selected && !visible.has(selected.key)) {
    selected = null;
    $("detail").hidden = true;
  }
  $("all").textContent = visible.size ? "Hide all" : "Show all";
  draw();
}
$("all").onclick = () => {
  if (!data) return;
  visible = visible.size ? new Set() : new Set(Object.keys(layers));
  makeLayers();
  syncLayers();
};
function search() {
  let q = $("search").value.toLowerCase().trim(),
    b = $("results");
  b.replaceChildren();
  const seen = new Set();
  for (const f of features) {
    const text = layers[f.key][2] + " " + f.id;
    if (!text.toLowerCase().includes(q) || seen.has(text)) continue;
    seen.add(text);
    let btn = el("button", "", b);
    el("span", f.id, btn);
    el("small", layers[f.key][2], btn);
    btn.onclick = () => {
      showJSON(false);
      visible.add(f.key);
      makeLayers();
      focusOn(f.pts, f.pts.length === 1 ? 550 : 250);
      select(f);
      if (innerWidth < 650) $("map").scrollIntoView();
    };
    if (seen.size >= 10) break;
  }
  if (!seen.size) el("small", "No matching features", b);
}
$("search").oninput = search;
function focusOn(pts, pad = 0) {
  if (!pts.length) return;
  let x = pts.map((p) => p[0]),
    y = pts.map((p) => p[1]),
    a = Math.min(...x),
    b = Math.max(...x),
    c = Math.min(...y),
    d = Math.max(...y);
  cx = (a + b) / 2;
  cy = (c + d) / 2;
  zoom = Math.min(
    (W - 65) / Math.max(b - a + pad, 100),
    (H - 106) / Math.max(d - c + pad, 100),
  );
  draw();
}
function fit() {
  focusOn(
    features.flatMap((f) => f.pts),
    230,
  );
}
function resize() {
  let dpr = window.devicePixelRatio || 1;
  W = canvas.clientWidth;
  H = canvas.clientHeight;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  fit();
}
function path(pts, stroke, width, dash = []) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.strokeStyle = stroke;
  ctx.lineWidth = width;
  ctx.setLineDash(dash);
  ctx.stroke();
  ctx.setLineDash([]);
}
function circle(x, y, r, fill, edge = null) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
  if (edge) {
    ctx.strokeStyle = edge;
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
}
function tag(label, x, y, color) {
  ctx.font = "bold 11px Consolas,monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const w = ctx.measureText(label).width + 10;
  ctx.fillStyle = "#0d1d2ae8";
  ctx.fillRect(x - w / 2, y - 8, w, 16);
  ctx.fillStyle = color;
  ctx.fillText(label, x, y);
}
function draw() {
  if (W < 70 || H < 110 || !(zoom > 0) || !Number.isFinite(zoom)) return;
  ctx.clearRect(0, 0, W, H);
  if (!data) return;
  const step =
    [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000].find(
      (s) => s * zoom >= 55,
    ) || 20000;
  const [ox, oy] = screen([0, 0]),
    delta = step * zoom;
  for (let x = ox % delta; x < W; x += delta)
    path(
      [
        [x, 0],
        [x, H],
      ],
      "#192938",
      1,
    );
  for (let y = oy % delta; y < H; y += delta)
    path(
      [
        [0, y],
        [W, y],
      ],
      "#192938",
      1,
    );
  $("scale").style.width = delta + "px";
  $("scale").textContent = step >= 1000 ? step / 1000 + " km" : step + " m";
  const tags = [];
  for (const key of [
    "taxiways",
    "runways",
    "stands",
    "buildings",
    "lights",
    "hotSpots",
  ]) {
    if (!visible.has(key)) continue;
    for (const f of features) {
      if (f.key !== key) continue;
      const pts = f.pts.map(screen),
        [x, y] = pts[0],
        active = f === selected;
      const color = active ? "#fff" : layers[key][1];
      if (pts.length === 1 && (x < -20 || x > W + 20 || y < -20 || y > H + 20))
        continue;
      if (key === "runways") {
        const width = Math.max(8, (f.item.widthM || 25) * zoom);
        path(pts, active ? "#baff67" : "#b9c9d8", width + 2);
        path(pts, "#394c61", width);
        path(pts, "#fff", 1.2, [8, 7]);
        pts.forEach(([u, v], i) => {
          circle(u, v, 3, "#fff");
          tags.push([f.item.ends[i].id, u, v - 14, "#fff"]);
        });
      } else if (key === "taxiways") {
        path(
          pts,
          active ? "#fff" : color,
          active ? 4 : Math.min(6, Math.max(1.6, zoom * 9)),
        );
        if (zoom > 0.4 && Math.hypot(x - pts.at(-1)[0], y - pts.at(-1)[1]) > 75)
          tags.push([f.id, x, y - 7, color]);
      } else if (key === "hotSpots") {
        circle(x, y, Math.max(6, Math.min(20, zoom * 46)), "#ff654735", color);
        circle(x, y, 2.4, color);
        if (zoom > 0.2) tags.push([f.id, x, y - 16, color]);
      } else if (key === "buildings") {
        ctx.fillStyle = color;
        ctx.fillRect(x - 4, y - 4, 8, 8);
        if (zoom > 0.28 || /^T-\d|^Terminal /.test(f.id))
          tags.push([f.id, x, y + 14, color]);
      } else {
        circle(
          x,
          y,
          key === "stands"
            ? Math.min(5, Math.max(1.8, zoom * 6))
            : Math.min(3, Math.max(0.95, zoom * 2.5)),
          color,
        );
        if (zoom > 1 && key === "stands") tags.push([f.id, x, y + 12, color]);
      }
      if (active) circle(x, y, 12, "#ffffff11", "#fff");
    }
  }
  const placed = [];
  for (const args of tags) {
    const [text, x, y] = args,
      r = text.length * 3.6 + 6;
    if (
      placed.some(
        ([a, b, c]) => Math.abs(x - a) < r + c && Math.abs(y - b) < 17,
      )
    )
      continue;
    tag(...args);
    placed.push([x, y, r]);
  }
}
function near(x, y) {
  let best = 11,
    hit;
  for (const f of features) {
    if (!visible.has(f.key)) continue;
    let prev = screen(f.pts[0]);
    for (const q of f.pts) {
      let [a, b] = prev,
        [u, v] = screen(q),
        dx = u - a,
        dy = v - b;
      let t = Math.min(
        1,
        Math.max(0, ((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy || 1)),
      );
      let d = Math.hypot(x - a - t * dx, y - b - t * dy);
      if (d < best) {
        best = d;
        hit = f;
      }
      prev = [u, v];
    }
  }
  return hit;
}
function select(f) {
  selected = f;
  draw();
  const d = $("detail");
  d.hidden = !f;
  if (!f) return;
  d.replaceChildren();
  el("button", "×", d).onclick = () => select(null);
  el("div", layers[f.key][2], d, "small");
  el("h2", f.id, d);
  const row = (s) => el("p", s, d),
    fmt = (p) => p.map((x) => x.toFixed(7)).join(", ");
  if (f.key === "runways") {
    row((f.item.lengthM ?? "—") + " × " + (f.item.widthM ?? "—") + " m");
    for (const e of f.item.ends) {
      row(
        e.id +
          " · " +
          (e.heading ?? "—") +
          "° · offset " +
          (e.displacedM ?? "—") +
          " m",
      );
      row(fmt(e.threshold));
    }
  } else if (f.line) {
    row(f.line.length + " points on this segment");
    row(fmt(f.line[0]));
    row("→ " + fmt(f.line.at(-1)));
  } else {
    if (f.key === "stands") row(f.item.apron || "Apron unknown");
    row(fmt(f.item.point));
    row("PDF · " + f.item.page.join(", ") + " pt");
  }
  if (f.item?.pageNumber) row("Page " + f.item.pageNumber);
}
function magnify(factor, x = W / 2, y = H / 2) {
  const [u, v] = world(x, y);
  zoom = Math.min(12, Math.max(0.008, zoom * factor));
  cx = u - (x - W / 2) / zoom;
  cy = v - (y - H / 2) / zoom;
  draw();
}
canvas.onwheel = (e) => {
  e.preventDefault();
  magnify(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.offsetX, e.offsetY);
};
canvas.onpointerdown = (e) => {
  canvas.setPointerCapture(e.pointerId);
  drag = [e.offsetX, e.offsetY, cx, cy];
  $("hover").hidden = true;
};
canvas.onpointermove = (e) => {
  const x = e.offsetX,
    y = e.offsetY;
  if (drag) {
    cx = drag[2] - (x - drag[0]) / zoom;
    cy = drag[3] - (y - drag[1]) / zoom;
    draw();
    return;
  }
  const [a, b] = world(x, y);
  $("coord").textContent =
    (origin[0] - b / sy).toFixed(6) + ", " + (origin[1] + a / sx).toFixed(6);
  const f = near(x, y),
    tip = $("hover");
  tip.hidden = !f;
  canvas.style.cursor = f ? "pointer" : "grab";
  if (f) {
    tip.textContent = layers[f.key][2] + " · " + f.id;
    tip.style.left = Math.max(0, Math.min(x + 12, W - 190)) + "px";
    tip.style.top = Math.max(0, y - 36) + "px";
  }
};
canvas.onpointerup = (e) => {
  if (drag && Math.hypot(e.offsetX - drag[0], e.offsetY - drag[1]) < 5)
    select(near(e.offsetX, e.offsetY));
  drag = null;
};
canvas.onpointercancel = () => (drag = null);
canvas.onpointerleave = () => ($("hover").hidden = true);
$("plus").onclick = () => magnify(1.5);
$("minus").onclick = () => magnify(1 / 1.5);
$("reset").onclick = () => {
  select(null);
  fit();
};
function showJSON(flag) {
  $("json").hidden = !flag;
  $("visual").classList.toggle("chosen", !flag);
  $("raw").classList.toggle("chosen", flag);
}
$("visual").onclick = () => showJSON(false);
$("raw").onclick = () => showJSON(true);
$("review").onclick = () => {
  if (!data) return;
  const r = $("report");
  r.replaceChildren();
  el("h2", "Extraction review", r);
  for (const p of data.review) {
    el("h3", "Page " + p.pageNumber, r);
    if (p.thresholdErrorsM) {
      el("p", "Threshold residuals after fitting the chart", r);
      el(
        "p",
        Object.entries(p.thresholdErrorsM)
          .map(([k, v]) => k + " · " + v + " m")
          .join("   /   "),
        r,
      );
      el(
        "p",
        p.metresPerPoint.toFixed(3) +
          " m per PDF point · rotation " +
          p.rotationDeg +
          "°",
        r,
      );
    }
    const ul = el("ul", "", r);
    p.warnings.forEach((w) => el("li", w, ul));
  }
  $("checks").showModal();
};
$("save").onclick = () => {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2) + "\n"], {
      type: "application/json",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = (data.icao || "airport") + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
};
async function upload(file) {
  if (!file) return;
  $("loading").hidden = false;
  try {
    const fd = new FormData();
    fd.append("file", file);
    const r = await fetch("/api/extract", { method: "POST", body: fd }),
      j = await r.json();
    if (!r.ok) throw new Error(j.detail || "Could not read PDF");
    display(j, file.name);
    $("airports").value = "";
    notify("Chart processed. Check the review notes before exporting.");
  } catch (e) {
    notify(e.message);
  } finally {
    $("loading").hidden = true;
    $("file").value = "";
  }
}
$("upload").onclick = () => $("file").click();
$("file").onchange = (e) => upload(e.target.files[0]);
document.ondragover = (e) => e.preventDefault();
document.ondrop = (e) => {
  e.preventDefault();
  if ($("loading").hidden) upload(e.dataTransfer.files[0]);
};
async function sample(code) {
  if (code)
    display(
      await (
        await fetch("/examples/" + encodeURIComponent(code) + ".json")
      ).json(),
      "Sample chart · " + code,
    );
}
$("airports").onchange = (e) => sample(e.target.value);
resize();
new ResizeObserver(resize).observe(canvas);
fetch("/api/examples")
  .then((r) => r.json())
  .then((list) => {
    list.forEach((code) => $("airports").add(new Option(code, code)));
    if (list.length) {
      $("airports").value = list.at(-1);
      return sample(list.at(-1));
    }
    $("empty").hidden = false;
  })
  .catch(() => notify("Start the local server to load samples."));
