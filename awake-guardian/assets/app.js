// 防瞌睡守護者 — 瀏覽器端
// 1. Mac 鏡頭 + MediaPipe Face Landmarker 找出臉部特徵點
// 2. 只把眼睛、嘴巴的 16 個點和頭部角度傳給 UNO Q
// 3. 顯示 UNO Q 回傳的狀態、分數與統計，瞌睡時發出警報聲
import { FilesetResolver, FaceLandmarker } from './libs/mediapipe/vision_bundle.mjs';

const socket = io({ transports: ['websocket', 'polling'] });
const $ = (id) => document.getElementById(id);

// 要傳給 UNO Q 的點（和 python/fatigue.py 的 POINT_ORDER 相同）
let POINTS = [33, 160, 158, 133, 153, 144, 362, 385, 387, 263, 373, 380, 13, 14, 78, 308];

const video = $('video');
const overlay = $('overlay');
const octx = overlay.getContext('2d');
let landmarker = null;
let running = false;
let connected = false;
let inflight = false;
let lastSent = 0;
let sentAt = 0;
let muted = false;

// ---------------------------------------------------------------- 連線
socket.on('connect', () => { connected = true; setConn('已連上 UNO Q', 'ok'); });
socket.on('disconnect', () => { connected = false; setConn('與 UNO Q 斷線，重新連線中…', 'bad'); });
socket.on('hello', (h) => { if (h.points && h.points.length) POINTS = h.points; });

function setConn(text, cls) { const el = $('conn'); el.textContent = text; el.className = 'conn ' + (cls || ''); }

// ---------------------------------------------------------------- 開始
$('start').onclick = async () => {
  initAudio();
  $('start').disabled = true;
  $('start').textContent = '載入中…';
  try {
    const vision = await FilesetResolver.forVisionTasks(new URL('libs/mediapipe/wasm', location.href).href);
    const opts = (delegate) => ({
      baseOptions: { modelAssetPath: 'models/face_landmarker.task', delegate },
      runningMode: 'VIDEO',
      numFaces: 1,
      outputFacialTransformationMatrixes: true,
    });
    try { landmarker = await FaceLandmarker.createFromOptions(vision, opts('GPU')); }
    catch (e) { landmarker = await FaceLandmarker.createFromOptions(vision, opts('CPU')); }

    const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
    video.srcObject = stream;
    await video.play();
    $('start-layer').style.display = 'none';
    running = true;
    socket.emit('reset', {});
    requestAnimationFrame(loop);
  } catch (e) {
    console.error(e);
    $('start').disabled = false;
    $('start').textContent = '開始守護';
    setConn('無法開啟鏡頭或模型：' + (e.name || e), 'bad');
  }
};

$('recal').onclick = () => socket.emit('recalibrate', {});
$('reset').onclick = () => { socket.emit('reset', {}); $('log').innerHTML = ''; earHist.length = 0; };
$('mute').onclick = () => { muted = !muted; $('mute').textContent = muted ? '🔕 警報聲：關' : '🔔 警報聲：開'; };

// ---------------------------------------------------------------- 偵測迴圈
function loop() {
  if (!running) return;
  if (video.readyState >= 2) {
    const now = performance.now();
    const res = landmarker.detectForVideo(video, now);
    const face = res.faceLandmarks && res.faceLandmarks.length ? res.faceLandmarks[0] : null;
    drawFace(face);

    // 每 66ms（約 15 次/秒）傳一次給 UNO Q
    if (connected && !inflight && now - lastSent > 66) {
      lastSent = now;
      inflight = true;
      sentAt = now;
      const msg = { face: !!face, aspect: (video.videoWidth / video.videoHeight) || 4 / 3 };
      if (face) {
        msg.points = POINTS.map((i) => [+face[i].x.toFixed(4), +face[i].y.toFixed(4)]);
        msg.pitch = headPitch(res);
      }
      socket.emit('face', msg);
      setTimeout(() => { inflight = false; }, 1000);
    }
  }
  requestAnimationFrame(loop);
}

// 從臉部姿態矩陣算出頭部俯仰角（度）
function headPitch(res) {
  const m = res.facialTransformationMatrixes && res.facialTransformationMatrixes[0];
  if (!m) return 0;
  const d = m.data; // column-major 4x4
  return +(Math.atan2(d[6], d[10]) * 180 / Math.PI).toFixed(1);
}

const EYE_LOOP_L = [33, 160, 158, 133, 153, 144, 33];
const EYE_LOOP_R = [362, 385, 387, 263, 373, 380, 362];
const MOUTH_LOOP = [78, 13, 308, 14, 78];

function drawFace(face) {
  overlay.width = overlay.clientWidth; overlay.height = overlay.clientHeight;
  octx.clearRect(0, 0, overlay.width, overlay.height);
  if (!face) return;
  const W = overlay.width, H = overlay.height;
  octx.fillStyle = 'rgba(127,166,255,0.35)';
  for (let i = 0; i < face.length; i += 4) {
    octx.fillRect(face[i].x * W - 1, face[i].y * H - 1, 2, 2);
  }
  octx.lineWidth = 3;
  for (const [loopPts, color] of [[EYE_LOOP_L, '#3fb950'], [EYE_LOOP_R, '#3fb950'], [MOUTH_LOOP, '#ff9a52']]) {
    octx.strokeStyle = color;
    octx.beginPath();
    loopPts.forEach((idx, k) => {
      const p = face[idx];
      k ? octx.lineTo(p.x * W, p.y * H) : octx.moveTo(p.x * W, p.y * H);
    });
    octx.stroke();
  }
}

// ---------------------------------------------------------------- UNO Q 回傳的狀態
const earHist = [];

socket.on('face_response', (s) => {
  inflight = false;
  $('n-latency').textContent = `來回延遲 ${Math.round(performance.now() - sentAt)} ms（瀏覽器 → UNO Q 判斷 → 回傳）`;

  const st = $('status');
  st.className = 'status ' + s.state;
  $('status-text').textContent = s.text;
  $('closed-fill').style.width = Math.min(100, (s.closed_for / 1.5) * 100) + '%';

  $('score').textContent = s.base ? s.score : '—';
  $('s-blink').textContent = s.blinks_per_min;
  $('s-yawn').textContent = s.counts.yawn;
  $('s-drowsy').textContent = s.counts.drowsy;
  $('s-head').textContent = s.counts.head_down;
  $('s-away').textContent = s.counts.away;
  $('s-time').textContent = `${Math.floor(s.elapsed / 60)}:${String(s.elapsed % 60).padStart(2, '0')}`;

  $('n-ear').textContent = s.ear.toFixed(3);
  $('n-thr').textContent = s.ear_thr ? s.ear_thr.toFixed(3) : '校正中';
  $('n-mar').textContent = s.mar.toFixed(2);
  $('n-pitch').textContent = s.base ? (s.pitch - s.base.pitch).toFixed(0) : '—';

  earHist.push([s.ear, s.ear_thr]);
  if (earHist.length > 300) earHist.shift();
  drawChart();

  setAlarm(s.state === 'drowsy');
});

socket.on('event', (e) => {
  const li = document.createElement('li');
  li.className = e.name;
  li.innerHTML = `<span>${e.time}</span>${e.text}`;
  $('log').prepend(li);
  while ($('log').children.length > 30) $('log').lastChild.remove();
  if (['yawn', 'head_down', 'away'].includes(e.name)) chime();
});

function drawChart() {
  const c = $('chart');
  const g = c.getContext('2d');
  g.clearRect(0, 0, c.width, c.height);
  const maxV = 0.45;
  const y = (v) => c.height - (v / maxV) * c.height;
  const x = (i) => (i / 299) * c.width;
  g.lineWidth = 2;
  g.strokeStyle = '#ff9a52';
  g.beginPath();
  earHist.forEach(([, t], i) => { if (t) { i ? g.lineTo(x(i), y(t)) : g.moveTo(x(i), y(t)); } });
  g.stroke();
  g.strokeStyle = '#7fa6ff';
  g.lineWidth = 3;
  g.beginPath();
  earHist.forEach(([e], i) => { i ? g.lineTo(x(i), y(e)) : g.moveTo(x(i), y(e)); });
  g.stroke();
}

// ---------------------------------------------------------------- 聲音
let audio = null;
let alarmTimer = null;

function initAudio() {
  try { audio = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { audio = null; }
}

function beep(freq, ms, vol = 0.25) {
  if (!audio || muted) return;
  const o = audio.createOscillator();
  const g = audio.createGain();
  o.type = 'square';
  o.frequency.value = freq;
  g.gain.value = vol;
  o.connect(g).connect(audio.destination);
  o.start();
  o.stop(audio.currentTime + ms / 1000);
}

function setAlarm(on) {
  if (on && !alarmTimer) {
    beep(880, 180);
    alarmTimer = setInterval(() => beep(880, 180), 500);
  } else if (!on && alarmTimer) {
    clearInterval(alarmTimer);
    alarmTimer = null;
  }
}

function chime() { beep(660, 120, 0.12); setTimeout(() => beep(990, 160, 0.12), 140); }
