# -*- coding: utf-8 -*-
"""
adobe-ai-mcp · Illustrator COM 桥（零依赖）

通过系统自带的 Windows PowerShell 连接 Adobe Illustrator，
把 ExtendScript 送进 app.DoJavaScript 执行，再把 JSON 结果带回来。
不依赖 pywin32，任何装了 Python 3.8+ 的 Windows 都能跑。

工作原理：
  1. 把 JSX 脚本写到临时文件（UTF-8）
  2. 复用 scripts/com_bridge.ps1 的后台进程与 Illustrator COM 连接
  3. DoJavaScript(jsx) 执行，结果写回临时文件
  4. Python 读回结果并解析 JSON
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PS1_PATH = os.path.join(HERE, "scripts", "com_bridge.ps1")
POWERSHELL = os.environ.get("AMI_AI_POWERSHELL", "powershell.exe")
DEFAULT_TIMEOUT = int(os.environ.get("AMI_AI_TIMEOUT", "300"))


class BridgeError(RuntimeError):
    """桥接层错误（PowerShell / COM / 脚本执行失败等）。"""


class AppNotRunning(BridgeError):
    """Illustrator 没在运行，且本次调用不允许自动启动。"""


class AppNotInstalled(BridgeError):
    """这台机器上没有装 Adobe Illustrator。"""


class _BridgeWorker:
    """Keep the COM connection warm and serialize calls into Illustrator."""

    def __init__(self):
        self._process = None
        self._replies = None
        self._lock = threading.Lock()

    @staticmethod
    def _read_replies(process, replies):
        try:
            for line in process.stdout:
                replies.put(line.strip())
        finally:
            replies.put(None)

    def _start(self):
        self._replies = queue.Queue()
        self._process = subprocess.Popen(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", PS1_PATH, "-Persistent"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="ascii", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(
            target=self._read_replies, args=(self._process, self._replies),
            daemon=True,
        ).start()

    def _stop(self, force=False):
        process, self._process = self._process, None
        if process is None:
            return
        if force and process.poll() is None:
            process.kill()
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()

    def close(self):
        with self._lock:
            self._stop()

    def run(self, jsx_path, out_path, auto_launch, timeout):
        job = json.dumps({"source": jsx_path, "output": out_path, "launch": auto_launch})
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self._stop()
                try:
                    self._start()
                except OSError as exc:
                    raise BridgeError("无法启动 PowerShell 桥：" + str(exc)) from exc
            try:
                self._process.stdin.write(job + "\n")
                self._process.stdin.flush()
                reply = self._replies.get(timeout=timeout)
            except queue.Empty as exc:
                self._stop(force=True)
                raise BridgeError(
                    "调用 Illustrator 超时（%ss）。如果 Illustrator 正在启动或弹窗，等它就绪后再试。" % timeout
                ) from exc
            except OSError as exc:
                self._stop(force=True)
                raise BridgeError("PowerShell 桥连接中断：" + str(exc)) from exc
            if reply != "done":
                self._stop(force=True)
                raise BridgeError("PowerShell 桥未完成任务（%s）" % (reply or "进程退出"))


_WORKER = _BridgeWorker()
atexit.register(_WORKER.close)


# ---------------------------------------------------------------------------
# JSX 前置库：JSON 序列化 + 颜色 + 样式 + 图层 + SVG 路径解析
# （ExtendScript 是 ES3，没有 JSON.stringify，所以自带一个小序列化器）
# ---------------------------------------------------------------------------
PREAMBLE = r"""
var __AMI = (function () {

  // 注意：in 是 ES3 保留字，键必须带引号
  var UNIT = { "pt": 1, "px": 1, "mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72 };

  function toPt(v, unit) {
    return Number(v) * (UNIT[String(unit || "pt").toLowerCase()] || 1);
  }

  function esc(s) {
    var out = "", i, ch, code;
    s = String(s);
    for (i = 0; i < s.length; i++) {
      ch = s.charAt(i);
      code = s.charCodeAt(i);
      if (ch === '"') { out += '\\"'; }
      else if (ch === '\\') { out += '\\\\'; }
      else if (ch === '\n') { out += '\\n'; }
      else if (ch === '\r') { out += '\\r'; }
      else if (ch === '\t') { out += '\\t'; }
      else if (code < 32) { out += '\\u' + ('000' + code.toString(16)).slice(-4); }
      else { out += ch; }
    }
    return out;
  }

  function ser(v, depth) {
    depth = depth || 0;
    if (depth > 10) { return '"..."'; }
    if (v === null || v === undefined) { return 'null'; }
    var t = typeof v, parts = [], i, k;
    if (t === 'number') { return isFinite(v) ? String(v) : 'null'; }
    if (t === 'boolean') { return v ? 'true' : 'false'; }
    if (t === 'string') { return '"' + esc(v) + '"'; }
    if (t === 'function') { return 'null'; }
    if (t === 'object' && v.length !== undefined && v.join !== undefined) {
      for (i = 0; i < v.length; i++) { parts.push(ser(v[i], depth + 1)); }
      return '[' + parts.join(',') + ']';
    }
    if (t === 'object') {
      for (k in v) {
        if (Object.prototype.hasOwnProperty.call(v, k)) {
          parts.push('"' + esc(String(k)) + '":' + ser(v[k], depth + 1));
        }
      }
      return '{' + parts.join(',') + '}';
    }
    return '"' + esc(String(v)) + '"';
  }

  function hexToRGB(c) {
    c = String(c).replace(/^\s*#/, '');
    if (c.length === 3) {
      c = c.charAt(0) + c.charAt(0) + c.charAt(1) + c.charAt(1) + c.charAt(2) + c.charAt(2);
    }
    var r = parseInt(c.substring(0, 2), 16);
    var g = parseInt(c.substring(2, 4), 16);
    var b = parseInt(c.substring(4, 6), 16);
    return { r: isNaN(r) ? 0 : r, g: isNaN(g) ? 0 : g, b: isNaN(b) ? 0 : b };
  }

  function color(spec) {
    if (spec === null || spec === undefined) { return null; }
    if (typeof spec === 'string') {
      var s = spec.replace(/^\s+|\s+$/g, '').toLowerCase();
      if (s === '' || s === 'none' || s === 'transparent') { return null; }
      if (s === 'black') { s = '#000000'; }
      if (s === 'white') { s = '#ffffff'; }
      var h = hexToRGB(s), c1 = new RGBColor();
      c1.red = h.r; c1.green = h.g; c1.blue = h.b;
      return c1;
    }
    if (typeof spec === 'object') {
      if (spec.swatch !== undefined) {
        var sc = doc().swatches.getByName(String(spec.swatch)).color;
        if (spec.tint !== undefined) {
          if (sc.typename !== 'SpotColor' || typeof spec.tint !== 'number' ||
              !isFinite(spec.tint) || spec.tint < 0 || spec.tint > 100) {
            throw new Error('tint 只适用于全局色板或专色，取值 0 至 100');
          }
          var tint = new SpotColor();
          tint.spot = sc.spot;
          tint.tint = spec.tint;
          return tint;
        }
        return sc;
      }
      if (spec.gradient !== undefined) {
        var grad = new GradientColor();
        grad.gradient = doc().gradients.getByName(String(spec.gradient));
        return grad;
      }
      if (spec.hex !== undefined) { return color(spec.hex); }
      if (spec.c !== undefined) {
        var cm = new CMYKColor();
        cm.cyan = Number(spec.c); cm.magenta = Number(spec.m);
        cm.yellow = Number(spec.y); cm.black = Number(spec.k);
        return cm;
      }
      if (spec.gray !== undefined) {
        var gc = new GrayColor(); gc.gray = Number(spec.gray); return gc;
      }
      var c2 = new RGBColor();
      c2.red = Number(spec.r); c2.green = Number(spec.g); c2.blue = Number(spec.b);
      return c2;
    }
    return null;
  }

  function style(item, st) {
    st = st || {};
    if (st.fill !== undefined) {
      var fc = color(st.fill);
      if (fc === null) { item.filled = false; }
      else { item.filled = true; item.fillColor = fc; }
    }
    if (st.stroke !== undefined) {
      var sc = color(st.stroke);
      if (sc === null) { item.stroked = false; }
      else {
        item.stroked = true;
        item.strokeColor = sc;
        item.strokeWidth = (st.stroke_width === undefined) ? 1 : Number(st.stroke_width);
      }
    } else if (st.stroke_width !== undefined && item.stroked) {
      item.strokeWidth = Number(st.stroke_width);
    }
    if (st.opacity !== undefined) { item.opacity = Number(st.opacity); }
    return item;
  }

  function doc() {
    if (app.documents.length === 0) {
      throw new Error('没有打开的文档：请先调用 ai_new_document 新建，或 ai_open 打开现有文件');
    }
    return app.activeDocument;
  }

  function itemByName(name) {
    var d = doc();
    try {
      return d.pageItems.getByName(String(name));
    } catch (e) {
      throw new Error('找不到名为 "' + name + '" 的对象');
    }
  }

  // Illustrator 脚本原生坐标系：原点在画板左下角、y 向上。
  // 对外统一用"画板左上角原点、y 向下"（和 CSS/SVG 直觉一致），在这里换算。
  function ab(d) { return d.artboards[d.artboards.getActiveArtboardIndex()].artboardRect; }
  function X(d, x) { return ab(d)[0] + Number(x); }
  function Y(d, y) { return ab(d)[1] - Number(y); }

  function boundsOf(d, it, bounds) {
    var b = bounds || null;
    if (!b) {
      try { b = it.geometricBounds; } catch (e) { b = null; }
    }
    if (!b) { return null; }
    var L = ab(d)[0], T = ab(d)[1];
    return {
      left: b[0] - L,
      top: T - b[1],
      right: b[2] - L,
      bottom: T - b[3],
      width: b[2] - b[0],
      height: b[1] - b[3]
    };
  }

  function layer(d, name, createIfMissing) {
    if (!name) { return d.activeLayer; }
    function find(layers) {
      var i, child;
      for (i = 0; i < layers.length; i++) {
        if (layers[i].name === String(name)) { return layers[i]; }
      }
      for (i = 0; i < layers.length; i++) {
        child = find(layers[i].layers);
        if (child) { return child; }
      }
      return null;
    }
    var existing = find(d.layers);
    if (existing) { return existing; }
    if (createIfMissing) {
      var L = d.layers.add();
      L.name = String(name);
      return L;
    }
    throw new Error('图层不存在: ' + name);
  }

  function withLayer(d, name, fn) {
    var prev = d.activeLayer;
    var target = layer(d, name, true);
    d.activeLayer = target;
    try {
      return fn();
    } finally {
      d.activeLayer = prev;
    }
  }

  // SVG 2 endpoint-to-center conversion, followed by cubic Bézier segments
  // spanning at most a quarter turn. Illustrator stores the Bézier handles.
  function arcToCurves(x, y, rx, ry, rotation, largeArc, sweep, nx, ny, curveTo) {
    rx = Math.abs(rx);
    ry = Math.abs(ry);
    var phi = (rotation % 360) * Math.PI / 180;
    var cosPhi = Math.cos(phi), sinPhi = Math.sin(phi);
    var halfX = (x - nx) / 2, halfY = (y - ny) / 2;
    var u = (cosPhi * halfX + sinPhi * halfY) / rx;
    var v = (-sinPhi * halfX + cosPhi * halfY) / ry;
    var radiusScale = Math.sqrt(u * u + v * v);
    if (radiusScale > 1) {
      rx *= radiusScale;
      ry *= radiusScale;
      u /= radiusScale;
      v /= radiusScale;
      radiusScale = 1;
    }

    var sign = largeArc === sweep ? -1 : 1;
    var centerOffset = sign * Math.sqrt(Math.max(0, 1 - radiusScale * radiusScale));
    var centerU = centerOffset * (v / radiusScale);
    var centerV = -centerOffset * (u / radiusScale);
    var axisUx = cosPhi * rx, axisUy = sinPhi * rx;
    var axisVx = -sinPhi * ry, axisVy = cosPhi * ry;
    var cx = nx + halfX + axisUx * centerU + axisVx * centerV;
    var cy = ny + halfY + axisUy * centerU + axisVy * centerV;
    var startU = u - centerU, startV = v - centerV;
    var endU = -u - centerU, endV = -v - centerV;
    var theta = Math.atan2(startV, startU);
    var delta = Math.atan2(startU * endV - startV * endU, startU * endU + startV * endV);
    if (sweep && delta < 0) { delta += 2 * Math.PI; }
    if (!sweep && delta > 0) { delta -= 2 * Math.PI; }

    var turns = Math.abs(delta) / (Math.PI / 2);
    var count = Math.max(1, Math.ceil(turns - 1e-12));
    var step = delta / count;
    var handle = 4 / 3 * Math.tan(step / 4);
    for (var k = 0; k < count; k++) {
      var nextTheta = theta + step;
      var cosStart = Math.cos(theta), sinStart = Math.sin(theta);
      var cosEnd = Math.cos(nextTheta), sinEnd = Math.sin(nextTheta);
      var ex = k === count - 1 ? nx : cx + axisUx * cosEnd + axisVx * sinEnd;
      var ey = k === count - 1 ? ny : cy + axisUy * cosEnd + axisVy * sinEnd;
      curveTo(
        x + handle * (-axisUx * sinStart + axisVx * cosStart),
        y + handle * (-axisUy * sinStart + axisVy * cosStart),
        ex - handle * (-axisUx * sinEnd + axisVx * cosEnd),
        ey - handle * (-axisUy * sinEnd + axisVy * cosEnd),
        ex, ey
      );
      x = ex; y = ey; theta = nextTheta;
    }
  }

  function parsePathData(str) {
    var number = /[+-]?(?:\d*\.\d+|\d+\.?)(?:[eE][+-]?\d+)?/g;
    var i = 0, cmd = null, cur = null, subs = [];
    var x = 0, y = 0, sx = 0, sy = 0, prevType = '', prevC = null, prevQ = null;

    function skipSeparators() {
      while (i < str.length && /[\s,]/.test(str.charAt(i))) { i += 1; }
    }
    function num() {
      skipSeparators();
      number.lastIndex = i;
      var match = number.exec(str);
      if (!match || match.index !== i || !isFinite(Number(match[0]))) {
        throw new Error('路径数据缺少有效数字（位置 ' + i + '）');
      }
      i = number.lastIndex;
      return Number(match[0]);
    }
    function flag() {
      skipSeparators();
      var f = str.charAt(i);
      if (f !== '0' && f !== '1') {
        throw new Error('SVG 圆弧标志必须为 0 或 1（位置 ' + i + '）');
      }
      i += 1;
      return f === '1';
    }
    function node(px, py) {
      return { x: px, y: py, inx: null, iny: null, outx: null, outy: null };
    }
    function ensureSub() {
      if (!cur) {
        sx = x; sy = y;
        cur = { nodes: [node(x, y)], closed: false };
        subs.push(cur);
      }
    }
    function lineTo(nx, ny) {
      ensureSub();
      cur.nodes.push(node(nx, ny));
    }
    function curveTo(c1x, c1y, c2x, c2y, nx, ny) {
      ensureSub();
      var last = cur.nodes[cur.nodes.length - 1];
      last.outx = c1x; last.outy = c1y;
      var n = node(nx, ny);
      n.inx = c2x; n.iny = c2y;
      cur.nodes.push(n);
    }
    function closeSub() {
      if (!cur) { return; }
      cur.closed = true;
      var first = cur.nodes[0], last = cur.nodes[cur.nodes.length - 1];
      if (cur.nodes.length > 1 && Math.abs(first.x - last.x) < 1e-6 && Math.abs(first.y - last.y) < 1e-6) {
        first.inx = last.inx; first.iny = last.iny;
        cur.nodes.pop();
      }
      cur = null;
    }

    while (true) {
      skipSeparators();
      if (i >= str.length) { break; }
      var next = str.charAt(i);
      if (/[a-z]/i.test(next)) {
        cmd = next; i += 1;
      } else {
        if (!cmd) { throw new Error('SVG 路径必须以命令字母开头（M/m）'); }
        if (cmd === 'Z' || cmd === 'z') { throw new Error('路径数据错误：Z 后面不能直接跟数字'); }
        if (cmd === 'M') { cmd = 'L'; } else if (cmd === 'm') { cmd = 'l'; }
      }
      var rel = (cmd === cmd.toLowerCase());
      var C = cmd.toUpperCase();
      if (C === 'M') {
        var mx = num(), my = num();
        if (rel) { mx += x; my += y; }
        x = mx; y = my; sx = x; sy = y;
        cur = { nodes: [node(x, y)], closed: false };
        subs.push(cur);
        prevType = 'M'; prevC = null; prevQ = null;
      } else if (C === 'L') {
        var lx = num(), ly = num();
        if (rel) { lx += x; ly += y; }
        lineTo(lx, ly); x = lx; y = ly;
        prevType = 'L'; prevC = null; prevQ = null;
      } else if (C === 'H') {
        var hx = num();
        if (rel) { hx += x; }
        lineTo(hx, y); x = hx;
        prevType = 'L'; prevC = null; prevQ = null;
      } else if (C === 'V') {
        var vy = num();
        if (rel) { vy += y; }
        lineTo(x, vy); y = vy;
        prevType = 'L'; prevC = null; prevQ = null;
      } else if (C === 'C') {
        var c1x = num(), c1y = num(), c2x = num(), c2y = num(), ex = num(), ey = num();
        if (rel) { c1x += x; c1y += y; c2x += x; c2y += y; ex += x; ey += y; }
        curveTo(c1x, c1y, c2x, c2y, ex, ey);
        prevC = [c2x, c2y];
        prevType = 'C'; prevQ = null;
        x = ex; y = ey;
      } else if (C === 'S') {
        var s2x = num(), s2y = num(), sex = num(), sey = num();
        if (rel) { s2x += x; s2y += y; sex += x; sey += y; }
        var r1x = x, r1y = y;
        if (prevType === 'C' || prevType === 'S') { r1x = 2 * x - prevC[0]; r1y = 2 * y - prevC[1]; }
        curveTo(r1x, r1y, s2x, s2y, sex, sey);
        prevC = [s2x, s2y];
        prevType = 'S'; prevQ = null;
        x = sex; y = sey;
      } else if (C === 'Q') {
        var qx = num(), qy = num(), qex = num(), qey = num();
        if (rel) { qx += x; qy += y; qex += x; qey += y; }
        var q1x = x + (qx - x) * 2 / 3, q1y = y + (qy - y) * 2 / 3;
        var q2x = qex + (qx - qex) * 2 / 3, q2y = qey + (qy - qey) * 2 / 3;
        curveTo(q1x, q1y, q2x, q2y, qex, qey);
        prevQ = [qx, qy];
        prevType = 'Q'; prevC = null;
        x = qex; y = qey;
      } else if (C === 'T') {
        var tex = num(), tey = num();
        if (rel) { tex += x; tey += y; }
        var tqx = x, tqy = y;
        if (prevType === 'Q' || prevType === 'T') { tqx = 2 * x - prevQ[0]; tqy = 2 * y - prevQ[1]; }
        var t1x = x + (tqx - x) * 2 / 3, t1y = y + (tqy - y) * 2 / 3;
        var t2x = tex + (tqx - tex) * 2 / 3, t2y = tey + (tqy - tey) * 2 / 3;
        curveTo(t1x, t1y, t2x, t2y, tex, tey);
        prevQ = [tqx, tqy];
        prevType = 'T'; prevC = null;
        x = tex; y = tey;
      } else if (C === 'A') {
        var arx = num(), ary = num(), arot = num(), alaf = flag(), asf = flag(), aex = num(), aey = num();
        if (rel) { aex += x; aey += y; }
        if (x !== aex || y !== aey) {
          if (arx === 0 || ary === 0) { lineTo(aex, aey); }
          else { arcToCurves(x, y, arx, ary, arot, alaf, asf, aex, aey, curveTo); }
        }
        x = aex; y = aey;
        prevType = 'A'; prevC = null; prevQ = null;
      } else if (C === 'Z') {
        closeSub();
        x = sx; y = sy;
        prevType = 'Z'; prevC = null; prevQ = null;
      } else {
        throw new Error('不支持的路径命令: ' + cmd);
      }
    }
    return { subs: subs, warnings: [] };
  }

  function drawPath(d, str, layerName, st, name) {
    var parsed = parsePathData(str);
    var made = [], k, j, sub, nodes, pi, p, n, smooth;
    var L = ab(d)[0], T = ab(d)[1];
    for (k = 0; k < parsed.subs.length; k++) {
      sub = parsed.subs[k];
      nodes = sub.nodes;
      if (!nodes || nodes.length < 2) { continue; }
      pi = withLayer(d, layerName, function () { return d.pathItems.add(); });
      for (j = 0; j < nodes.length; j++) {
        p = pi.pathPoints.add();
        p.anchor = [L + nodes[j].x, T - nodes[j].y];
      }
      for (j = 0; j < nodes.length; j++) {
        n = nodes[j];
        p = pi.pathPoints[j];
        if (n.inx !== null) { p.leftDirection = [L + n.inx, T - n.iny]; }
        else { p.leftDirection = [L + n.x, T - n.y]; }
        if (n.outx !== null) { p.rightDirection = [L + n.outx, T - n.outy]; }
        else { p.rightDirection = [L + n.x, T - n.y]; }
        smooth = false;
        if (n.inx !== null && n.outx !== null) {
          var d1x = n.x - n.inx, d1y = n.y - n.iny;
          var d2x = n.outx - n.x, d2y = n.outy - n.y;
          var l1 = Math.sqrt(d1x * d1x + d1y * d1y);
          var l2 = Math.sqrt(d2x * d2x + d2y * d2y);
          if (l1 < 1e-6 || l2 < 1e-6 || Math.abs(d1x * d2y - d1y * d2x) < 1e-4 * l1 * l2) { smooth = true; }
        }
        p.pointType = smooth ? PointType.SMOOTH : PointType.CORNER;
      }
      pi.closed = !!sub.closed;
      style(pi, st);
      if (name) {
        pi.name = (parsed.subs.length > 1) ? (String(name) + ' ' + (k + 1)) : String(name);
      }
      made.push(pi);
    }
    var bb = null, i, b;
    for (i = 0; i < made.length; i++) {
      b = boundsOf(d, made[i]);
      if (!b) { continue; }
      if (!bb) {
        bb = { left: b.left, top: b.top, right: b.right, bottom: b.bottom };
      } else {
        bb.left = Math.min(bb.left, b.left); bb.top = Math.min(bb.top, b.top);
        bb.right = Math.max(bb.right, b.right); bb.bottom = Math.max(bb.bottom, b.bottom);
      }
    }
    if (bb) { bb.width = bb.right - bb.left; bb.height = bb.bottom - bb.top; }
    return { count: made.length, bounds: bb, warnings: parsed.warnings };
  }

  return {
    s: ser,
    toPt: toPt,
    color: color,
    style: style,
    doc: doc,
    itemByName: itemByName,
    bounds: boundsOf,
    ab: ab,
    X: X,
    Y: Y,
    layer: layer,
    withLayer: withLayer,
    drawPath: drawPath,
    parsePathData: parsePathData
  };
})();
"""


def run_jsx(body: str, auto_launch: bool = True, timeout: int | None = None):
    """
    执行一段 JSX（脚本里可以自由用 return），返回 (解析后的字典, 元信息字典)。

    auto_launch=False 时，如果 Illustrator 没在运行会抛 AppNotRunning。
    """
    timeout = timeout or DEFAULT_TIMEOUT
    jsx = PREAMBLE + "\n(function () {\n" + body + "\n})();\n"
    tmpdir = tempfile.mkdtemp(prefix="ami_ai_")
    jsx_path = os.path.join(tmpdir, "job.jsx")
    out_path = os.path.join(tmpdir, "out.json")
    try:
        with open(jsx_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(jsx)
        _WORKER.run(jsx_path, out_path, auto_launch, timeout)
        if not os.path.exists(out_path):
            raise BridgeError("PowerShell 桥执行失败（无结果文件）")
        with open(out_path, "r", encoding="utf-8") as f:
            payload = json.loads(f.read())
        if not payload.get("ok"):
            msg = payload.get("error") or "未知错误"
            code = payload.get("code")
            if code == "not_running":
                raise AppNotRunning(msg)
            if code == "not_installed":
                raise AppNotInstalled(msg)
            raise BridgeError(msg)
        raw = (payload.get("result") or "").strip()
        if not raw:
            raise BridgeError("JSX 没有返回值（脚本可能没走到 return）。")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise BridgeError("JSX 返回值不是 JSON：%s" % raw[:300])
        meta = {
            "was_running": bool(payload.get("wasRunning")),
            "retries": payload.get("retries", 0),
        }
        return data, meta
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
