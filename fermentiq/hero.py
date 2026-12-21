"""The 3D picture on the landing page: a FermentIQ report taken apart in layers.

Plain HTML, CSS and a few lines of JavaScript, shown with st.iframe. It loads nothing from outside
(no fonts, scripts or images), holds only fixed sample text, and never sees an uploaded file, so the
privacy promise is untouched. People who turn on "reduce motion" get a still picture.
"""

HERO_HEIGHT = 520  # px; the iframe height on the landing page

HERO_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FermentIQ report, taken apart</title>
<style>
  html, body { margin: 0; height: 100%; background: #0b1120; color: #e6edf5;
    font-family: "Source Sans 3", "Source Sans Pro", system-ui, -apple-system, "Segoe UI", sans-serif; }
  body { border-radius: 16px; overflow: hidden; }
  .fit { position: relative; width: 100%; height: 100%; display: flex; justify-content: center; }
  .stage { position: absolute; top: 10px; width: 440px; height: 500px; transform-origin: 50% 0; }
  .view { position: absolute; left: 0; top: 0; width: 440px; height: 430px; perspective: 1300px;
    display: flex; align-items: center; justify-content: center; }
  .floor { position: absolute; left: 40px; right: 40px; bottom: 30px; height: 220px; opacity: 0.6;
    transform: rotateX(76deg); transform-origin: 50% 100%;
    background-image: repeating-linear-gradient(0deg, rgba(16,168,130,.22) 0 1px, transparent 1px 28px),
                      repeating-linear-gradient(90deg, rgba(16,168,130,.22) 0 1px, transparent 1px 28px); }
  .scene { position: relative; width: 270px; height: 340px; transform-style: preserve-3d;
    transform: rotateX(10deg) rotateY(-26deg); transition: transform .7s cubic-bezier(.2,.8,.2,1); }
  .float { position: absolute; inset: 0; transform-style: preserve-3d; animation: float 6s ease-in-out infinite; }
  .layer { position: absolute; transition: transform .8s cubic-bezier(.2,.8,.2,1); box-sizing: border-box; }
  .paper { inset: 0; background: #f4f3ef; color: #0b0b0b; border-radius: 6px; padding: 14px; overflow: hidden;
    box-shadow: 0 20px 40px rgba(0,0,0,.45); }
  .paper h4 { margin: 0; font-size: 10px; letter-spacing: .06em; color: #52514e; }
  .grid { margin-top: 10px; display: grid; grid-template-columns: repeat(4, 1fr);
    border-top: 1px solid #c3c2b7; border-left: 1px solid #c3c2b7; }
  .grid div { height: 24px; border-right: 1px solid #c3c2b7; border-bottom: 1px solid #c3c2b7; font-size: 10px;
    padding: 5px 4px; box-sizing: border-box; color: #52514e; }
  .boxed { position: absolute; left: 194px; top: 157px; width: 62px; height: 24px; border: 2px solid #d03b3b;
    border-radius: 3px; box-sizing: border-box; }
  .scan { position: absolute; left: 0; right: 0; top: 14%; height: 2px; background: #10a882;
    box-shadow: 0 0 12px 2px rgba(16,168,130,.7); animation: scan 3.2s ease-in-out infinite alternate; }
  .card { background: rgba(17,24,39,.94); border: 1px solid rgba(62,230,176,.35); border-radius: 10px;
    padding: 10px 12px; box-shadow: 0 18px 36px rgba(0,0,0,.5); }
  .label { font-size: 11px; color: #a9b6c6; }
  .row { display: flex; align-items: center; gap: 8px; font-size: 12px; margin-top: 7px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .verdict { padding: 10px 14px; background: #3a1518; border: 1px solid #ff8a8a; border-radius: 999px;
    font-size: 13px; font-weight: 700; color: #ffc9c9; white-space: nowrap; animation: pulse 2.4s ease-in-out infinite; }
  .cell { position: absolute; }
  .cell div { border-radius: 999px; animation: drift 7s ease-in-out infinite; }
  .buttons { position: absolute; left: 0; right: 0; top: 440px; display: flex; justify-content: center; gap: 10px; }
  button { height: 44px; padding: 0 18px; border-radius: 999px; font: inherit; font-size: 15px; font-weight: 600;
    color: #e6edf5; cursor: pointer; }
  button.main { border: 1px solid rgba(62,230,176,.45); background: rgba(16,168,130,.12); }
  button.plain { border: 1px solid rgba(230,237,245,.25); background: transparent; }
  button:focus-visible { outline: 2px solid #3ee6b0; outline-offset: 2px; }
  @keyframes float { 0%, 100% { transform: translateY(-8px) rotateZ(-1deg); } 50% { transform: translateY(8px) rotateZ(1deg); } }
  @keyframes scan { 0% { top: 14%; } 100% { top: 90%; } }
  @keyframes drift { 0%, 100% { transform: translate3d(0,0,0) rotate(0); } 50% { transform: translate3d(10px,-16px,0) rotate(24deg); } }
  @keyframes pulse { 0%, 100% { box-shadow: 0 0 0 0 rgba(255,120,120,0); } 50% { box-shadow: 0 0 0 6px rgba(255,120,120,.18); } }
  @media (prefers-reduced-motion: reduce) {
    .float, .scan, .verdict, .cell div { animation: none; }
    .scene, .layer { transition: none; }
  }
</style>
</head>
<body>
<div class="fit">
  <div class="stage" id="stage">
    <div class="view" id="view">
      <div class="floor" aria-hidden="true"></div>
      <div class="scene" id="scene" role="img"
           aria-label="A sample FermentIQ report in layers: a batch record page being scanned with one cell boxed in red, a growth curve, a list of findings, and a Needs review verdict">
        <div class="float">
          <div class="layer paper" data-z="-150" data-x="-36">
            <h4>BATCH RECORD · PAGE 3 · OD600</h4>
            <div class="grid">
              <div>Time</div><div>Raw</div><div>Dil.</div><div>OD</div>
              <div>0</div><div>0.08</div><div>1</div><div>0.08</div>
              <div>60</div><div>0.14</div><div>1</div><div>0.14</div>
              <div>120</div><div>0.37</div><div>1</div><div>0.37</div>
              <div>150</div><div>0.32</div><div>2</div><div>0.63</div>
              <div>180</div><div>0.19</div><div>5</div><div>0.95</div>
              <div>210</div><div>0.36</div><div>5</div><div>1.78</div>
              <div>240</div><div>0.48</div><div>5</div><div>2.42</div>
              <div>270</div><div>0.57</div><div>5</div><div>2.86</div>
            </div>
            <div class="boxed"></div>
            <div class="scan" aria-hidden="true"></div>
          </div>
          <div class="layer card" style="left:18px; top:26px; width:250px; height:150px" data-z="-50" data-x="-12">
            <div class="label">Growth curve · μmax 1.05 h⁻¹</div>
            <svg viewBox="0 0 226 100" width="226" height="100" aria-hidden="true">
              <rect x="66" y="0" width="76" height="96" fill="#10a882" opacity="0.18"></rect>
              <line x1="0" y1="96" x2="226" y2="96" stroke="#2c3a4f"></line>
              <polyline points="0,92 19,89 38,84 57,77 76,67 95,55 114,42 133,29 152,20 171,15 190,12 209,12"
                        fill="none" stroke="#3b8ef0" stroke-width="2.5" stroke-linejoin="round"></polyline>
              <circle cx="190" cy="12" r="4" fill="none" stroke="#a9b6c6" stroke-width="1.5"></circle>
            </svg>
          </div>
          <div class="layer card" style="left:30px; top:150px; width:250px" data-z="50" data-x="12">
            <div class="label">Findings · grouped by page</div>
            <div class="row"><span class="dot" style="background:#ff6b6b"></span>p.3 Diluted OD doesn't match</div>
            <div class="row"><span class="dot" style="background:#ec835a"></span>p.3 Clock time off by 20 min</div>
            <div class="row"><span class="dot" style="background:#fab219"></span>p.4 Unused row not struck</div>
          </div>
          <div class="layer verdict" style="left:60px; top:268px" data-z="150" data-x="36">Needs review · 2 critical</div>
          <div class="cell" style="left:-36px; top:40px; transform:translateZ(90px)" aria-hidden="true"><div style="width:34px; height:14px; background:#10a882; opacity:.85"></div></div>
          <div class="cell" style="left:262px; top:70px; transform:translateZ(160px)" aria-hidden="true"><div style="width:26px; height:11px; background:#3b8ef0; opacity:.85; animation-delay:-2s"></div></div>
          <div class="cell" style="left:248px; top:300px; transform:translateZ(40px)" aria-hidden="true"><div style="width:30px; height:12px; background:#d6578f; opacity:.8; animation-delay:-4s"></div></div>
          <div class="cell" style="left:-20px; top:280px; transform:translateZ(-120px)" aria-hidden="true"><div style="width:22px; height:9px; background:#10a882; opacity:.6; animation-delay:-1s"></div></div>
          <div class="cell" style="left:120px; top:-34px; transform:translateZ(-60px)" aria-hidden="true"><div style="width:24px; height:10px; background:#3b8ef0; opacity:.6; animation-delay:-3s"></div></div>
        </div>
      </div>
    </div>
    <div class="buttons">
      <button class="main" id="apart" type="button">Stack it</button>
      <button class="plain" id="turn" type="button">Turn it</button>
    </div>
  </div>
</div>
<script>
(function () {
  var stage = document.getElementById("stage"), view = document.getElementById("view"),
      scene = document.getElementById("scene"), apart = document.getElementById("apart"),
      layers = document.querySelectorAll(".layer");
  var still = window.matchMedia("(prefers-reduced-motion: reduce)");
  var open = true, turn = 0, px = 0, py = 0;

  function draw() {
    var k = open ? 1 : 0.12;
    layers.forEach(function (el) {
      el.style.transform = "translate3d(" + el.dataset.x * k + "px, 0, " + el.dataset.z * k + "px)";
    });
    scene.style.transform = "rotateX(" + (10 - py * 14) + "deg) rotateY(" + (-26 + turn * 50 + px * 36) + "deg)";
    apart.textContent = open ? "Stack it" : "Take it apart";
  }
  function fit() {  // shrink the 440 px stage to fit a phone-width frame
    var s = Math.min(1, window.innerWidth / 440, window.innerHeight / 510);
    stage.style.transform = "scale(" + s + ")";
  }
  view.addEventListener("mousemove", function (e) {
    if (still.matches) return;
    var r = view.getBoundingClientRect();
    px = (e.clientX - r.left) / r.width - 0.5;
    py = (e.clientY - r.top) / r.height - 0.5;
    draw();
  });
  view.addEventListener("mouseleave", function () { px = 0; py = 0; draw(); });
  apart.addEventListener("click", function () { open = !open; draw(); });
  document.getElementById("turn").addEventListener("click", function () { turn = (turn + 1) % 3; draw(); });
  window.addEventListener("resize", fit);
  fit();
  draw();
})();
</script>
</body>
</html>
"""


def hero_html():
    """The landing page's 3D picture as one self-contained HTML document."""
    return HERO_HTML
