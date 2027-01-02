"use strict";
const drawings = [...document.querySelectorAll(".plan svg")];
const [x, y, width, height] = drawings[0].getAttribute("viewBox").split(" ").map(Number);
const plus = document.getElementById("plus");
const minus = document.getElementById("minus");
const reset = document.getElementById("reset");
let zoom = 1, dx = 0, dy = 0;
function update() {
    const bounded = (d, extent) => Math.sign(d) * Math.min(Math.abs(d), extent * (1 - 1/zoom) / 2);
    dx = bounded(dx, width);
    dy = bounded(dy, height);
    const w = width / zoom, h = height / zoom;
    const view = [x + (width-w)/2 + dx, y + (height-h)/2 + dy, w, h];
    drawings.forEach(svg => svg.setAttribute("viewBox", view.join(" ")));
    reset.textContent = Math.round(100 * zoom) + "%";
    document.body.classList.toggle("zoom", zoom > 1);
    minus.disabled = zoom <= 1;
    plus.disabled = zoom >= 4;
}
plus.onclick = () => { zoom = Math.min(4, zoom + .5); update(); };
minus.onclick = () => { zoom = Math.max(1, zoom - .5); update(); };
reset.onclick = () => { zoom = 1; update(); };
document.querySelectorAll("[data-layer]").forEach(control => {
    control.onchange = () => document.body.classList.toggle("hide-" + control.dataset.layer, !control.checked);
    control.onchange();
});
for (const svg of drawings) {
    let start;
    svg.onpointerdown = event => {
        if (zoom === 1 || event.button !== 0) return;
        svg.setPointerCapture(event.pointerId);
        start = {x:event.clientX, y:event.clientY, dx, dy};
    };
    svg.onpointermove = event => {
        if (!start || !svg.hasPointerCapture(event.pointerId)) return;
        const scale = svg.getScreenCTM().a;
        dx = start.dx - (event.clientX - start.x) / scale;
        dy = start.dy - (event.clientY - start.y) / scale;
        update();
    };
    svg.onlostpointercapture = () => { start = null; };
}
document.querySelector("header a").onclick = () => { document.getElementById("records").open = true; };
update();
