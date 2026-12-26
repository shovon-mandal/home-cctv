/* Drawn sample camera pictures for the user guide: no real footage. drawScene(canvas, kind, seconds, night) */
window.drawScene = (cv, kind, t = 0, night = false) => {
  const W = cv.width, H = cv.height, g = cv.getContext("2d"), X = v => v * W / 160, Y = v => v * H / 90;
  const R = (c, x, y, w, h) => { g.fillStyle = c; g.fillRect(X(x), Y(y), X(w) + .5, Y(h) + .5); };
  const P = (c, ...p) => { g.fillStyle = c; g.beginPath(); for (let i = 0; i < p.length; i += 2) g.lineTo(X(p[i]), Y(p[i + 1])); g.fill(); };
  const O = (c, x, y, r) => { g.fillStyle = c; g.beginPath(); g.arc(X(x), Y(y), X(r), 0, 7); g.fill(); };
  const person = (x, y, s, shirt) => {
    const w = Math.sin(t * 5) * 1.6 * s;
    g.lineCap = "round"; g.lineWidth = X(1.7 * s); g.strokeStyle = "#27303d";
    for (const d of [w, -w]) { g.beginPath(); g.moveTo(X(x), Y(y - 7 * s)); g.lineTo(X(x + d), Y(y)); g.stroke(); }
    g.lineWidth = X(4 * s); g.strokeStyle = shirt; g.beginPath(); g.moveTo(X(x), Y(y - 14 * s)); g.lineTo(X(x), Y(y - 9 * s)); g.stroke();
    O("#a9754f", x, y - 19 * s, 2 * s); g.fillStyle = "#1d1a18"; g.beginPath(); g.arc(X(x), Y(y - 19.6 * s), X(2 * s), Math.PI, 0); g.fill();
  };
  const tree = (x, y, s) => { R("#6b4a32", x - s * .7, y - 12 * s, 1.4 * s, 12 * s); for (const [a, b, r] of [[0, -18, 7], [-5, -14, 5], [5, -14, 5]]) O("#3f7d4a", x + a * s, y + b * s, r * s); };
  const sky = g.createLinearGradient(0, 0, 0, H * .6); sky.addColorStop(0, "#9cc4dd"); sky.addColorStop(1, "#e4eef0"); g.fillStyle = sky; g.fillRect(0, 0, W, H);
  if (kind === "gate") {
    tree(16, 50, 1.2); tree(146, 48, 1);
    R("#c9b18f", 0, 34, 160, 26); R("#b49a76", 0, 34, 160, 2); R("#8d9296", 0, 60, 160, 30); P("#a7abad", 52, 60, 108, 60, 146, 90, 14, 90);
    R("#9b7f5e", 46, 26, 6, 34); R("#9b7f5e", 108, 26, 6, 34); R("#7a6248", 45, 24, 8, 3); R("#7a6248", 107, 24, 8, 3);
    for (let i = 0; i < 14; i++) R("#22343c", 53 + i * 4, 32, 1.2, 28); R("#22343c", 52, 36, 56, 1.4); R("#22343c", 52, 54, 56, 1.4);
    person(70 + (t * 4) % 40, 78, 1.35, "#2d7f8f");
  } else if (kind === "garage") {
    R("#d6d2c8", 0, 0, 160, 58); R("#8c8f90", 0, 58, 160, 32); R("#6f7880", 26, 14, 108, 44);
    for (let i = 0; i < 8; i++) R("#5f6870", 26, 14 + i * 5.5, 108, .8);
    g.fillStyle = "#b8433b"; g.beginPath(); g.roundRect(X(42), Y(48), X(62), Y(18), X(4)); g.fill(); P("#b8433b", 52, 49, 60, 36, 86, 36, 97, 49); P("#cfe0e6", 56, 48, 62, 38.5, 72, 38.5, 72, 48); P("#cfe0e6", 74, 48, 74, 38.5, 85, 38.5, 92, 48);
    for (const x of [55, 91]) { O("#1c2125", x, 66, 5.5); O("#aab2b6", x, 66, 2.4); } O("#fff3c4", 103, 54, 1.8); R("#4f6b57", 138, 40, 12, 18);
  } else if (kind === "garden") {
    R("#b9c9b2", 0, 30, 160, 14); R("#6aa35c", 0, 42, 160, 48); P("#cdbf9f", 70, 42, 82, 42, 110, 90, 44, 90);
    for (let i = 0; i < 27; i++) R("#e9e4d8", i * 6, 28, 3.6, 15); R("#e9e4d8", 0, 32, 160, 1.6);
    tree(24, 66, 1.6); tree(132, 60, 1.4); for (let i = 0; i < 12; i++) O(["#d9566b", "#e9b949", "#a66ac0"][i % 3], 100 + (i * 17) % 52, 70 + (i * 7) % 15, 1.3);
    g.fillStyle = "#3b3431"; const c = 60 + (t * 3) % 30; g.beginPath(); g.ellipse(X(c), Y(76), X(5), Y(3), 0, 0, 7); g.fill(); O("#3b3431", c + 5.5, 73.5, 2); R("#3b3431", c - 3.5, 77, 1.1, 5); R("#3b3431", c + 2.6, 77, 1.1, 5);
  } else {
    for (const [x, h, w] of [[6, 20, 18], [30, 28, 14], [54, 16, 22], [92, 26, 16], [120, 20, 24]]) { R("#a9b8bf", x, 46 - h, w, h); for (let i = 0; i < 6; i++) R("#8398a2", x + 2 + (i % 2) * w * .5, 49 - h + (i >> 1) * 6, w * .25, 3); }
    R("#b7aea0", 0, 46, 160, 44); R("#ddd6c9", 0, 42, 160, 6); O("#2c5a78", 128, 60, 9); R("#2c5a78", 119, 46, 18, 14); R("#24495f", 119, 45, 18, 2.4);
    for (const x of [18, 32, 46]) { P("#a85f3d", x - 4, 66, x + 4, 66, x + 3, 74, x - 3, 74); O("#3f7d4a", x, 62, 5); }
    g.strokeStyle = "#555"; g.lineWidth = X(.4); g.beginPath(); g.moveTo(X(60), Y(52)); g.lineTo(X(112), Y(52)); g.stroke(); R("#e9e4d8", 68, 52, 10, 11); R("#5b8fb9", 82, 52, 8, 13); R("#d98a4e", 94, 52, 10, 9);
  }
  if (night) { g.globalCompositeOperation = "multiply"; g.fillStyle = "#5c6a86"; g.fillRect(0, 0, W, H); g.globalCompositeOperation = "source-over"; const l = g.createRadialGradient(W * .5, H * .3, 0, W * .5, H * .5, W * .6); l.addColorStop(0, "rgba(255,226,160,.30)"); l.addColorStop(1, "rgba(255,226,160,0)"); g.fillStyle = l; g.fillRect(0, 0, W, H); }
};
