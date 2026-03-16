/* ============================================
   Token Rate Limiter — Dashboard App
   ============================================ */

(() => {
  'use strict';

  // --- Constants ---
  const WS_URL = 'ws://localhost:8000/ws/dashboard';
  const MAX_DATA_POINTS = 300; // 5 min at 1/sec
  const HEATMAP_COLS = 60;
  const RECONNECT_BASE_MS = 1000;
  const RECONNECT_MAX_MS = 15000;

  // --- Color Palette ---
  const TENANT_COLORS = [
    '#3b82f6', '#10b981', '#f59e0b', '#ef4444',
    '#8b5cf6', '#ec4899', '#14b8a6', '#f97316',
    '#6366f1', '#06b6d4',
  ];

  // --- State ---
  let ws = null;
  let reconnectDelay = RECONNECT_BASE_MS;
  let reconnectTimer = null;
  let timelineChart = null;
  const tenantTimelines = {};   // tenantId -> [{ time, tpm }]
  const tenantSnapshots = {};   // tenantId -> latest snapshot
  const heatmapData = {};       // tenantId -> [rejectionRate] (length ≤ HEATMAP_COLS)
  const tenantColorMap = {};
  let colorIdx = 0;
  let expandedCards = new Set();

  // --- DOM References ---
  const $connectionStatus = document.getElementById('connectionStatus');
  const $connectionLabel = $connectionStatus.querySelector('.connection-label');
  const $connectingOverlay = document.getElementById('connectingOverlay');
  const $mascotContainer = document.getElementById('mascotContainer');
  const $gaugeGrid = document.getElementById('gaugeGrid');
  const $heatmapContainer = document.getElementById('heatmapContainer');
  const $tenantCardsGrid = document.getElementById('tenantCardsGrid');

  // Stat elements
  const $statTpm = document.querySelector('#statTpm .counter-animate');
  const $statTenants = document.querySelector('#statTenants .counter-animate');
  const $statFairness = document.querySelector('#statFairness .counter-animate');
  const $statUptime = document.querySelector('#statUptime .counter-animate');

  // =====================
  // WebSocket
  // =====================
  function connect() {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;

    ws = new WebSocket(WS_URL);

    ws.onopen = () => {
      reconnectDelay = RECONNECT_BASE_MS;
      setConnectionState('connected');
    };

    ws.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        handleMessage(data);
      } catch (e) {
        console.warn('[TRL] Bad message:', e);
      }
    };

    ws.onclose = () => {
      setConnectionState('disconnected');
      scheduleReconnect();
    };

    ws.onerror = () => {
      ws.close();
    };
  }

  function scheduleReconnect() {
    if (reconnectTimer) clearTimeout(reconnectTimer);
    reconnectTimer = setTimeout(() => {
      reconnectDelay = Math.min(reconnectDelay * 1.5, RECONNECT_MAX_MS);
      connect();
    }, reconnectDelay);
  }

  function setConnectionState(state) {
    $connectionStatus.className = `connection-status ${state}`;
    $connectionLabel.textContent = state === 'connected' ? 'Live' : 'Disconnected';
    if (state === 'connected') {
      $connectingOverlay.classList.remove('visible');
    } else {
      $connectingOverlay.classList.add('visible');
    }
  }

  // =====================
  // Message Handler
  // =====================
  function handleMessage(data) {
    /*
     * Expected message shape:
     * {
     *   timestamp: number,
     *   uptime: number,
     *   tenants: {
     *     [id]: {
     *       tpm: number,
     *       bucket_pct: number,       // 0-100
     *       requests_per_min: number,
     *       rejection_rate: number,    // 0-1
     *       tier: 'premium' | 'standard' | 'basic',
     *       name: string,
     *     }
     *   },
     *   fairness_index: number,       // 0-1
     * }
     */
    const now = data.timestamp || Date.now();
    const tenants = data.tenants || {};
    const tenantIds = Object.keys(tenants);

    // Assign colors
    tenantIds.forEach(id => {
      if (!(id in tenantColorMap)) {
        tenantColorMap[id] = TENANT_COLORS[colorIdx % TENANT_COLORS.length];
        colorIdx++;
      }
    });

    // Update snapshots and timelines
    let totalTpm = 0;
    tenantIds.forEach(id => {
      const t = tenants[id];
      tenantSnapshots[id] = t;
      totalTpm += (t.tpm || 0);

      if (!tenantTimelines[id]) tenantTimelines[id] = [];
      tenantTimelines[id].push({ time: now, tpm: t.tpm || 0 });
      if (tenantTimelines[id].length > MAX_DATA_POINTS) tenantTimelines[id].shift();

      if (!heatmapData[id]) heatmapData[id] = [];
      heatmapData[id].push(t.rejection_rate || 0);
      if (heatmapData[id].length > HEATMAP_COLS) heatmapData[id].shift();
    });

    // Hero stats
    animateCounter($statTpm, totalTpm, 0);
    animateCounter($statTenants, tenantIds.length, 0);
    animateCounter($statFairness, data.fairness_index || 0, 2);
    updateUptime(data.uptime || 0);

    // Mascot state
    const maxRejection = Math.max(0, ...tenantIds.map(id => tenants[id].rejection_rate || 0));
    if (maxRejection > 0.5) {
      setMascotState('blocking');
    } else if (maxRejection > 0.1) {
      setMascotState('alert');
    } else {
      setMascotState('calm');
    }

    // Update panels
    updateGauges(tenantIds, tenants);
    updateTimeline(tenantIds);
    updateHeatmap(tenantIds);
    updateTenantCards(tenantIds, tenants);
  }

  // =====================
  // Animated Counter
  // =====================
  function animateCounter(el, target, decimals) {
    const current = parseFloat(el.textContent.replace(/[^0-9.\-]/g, '')) || 0;
    if (Math.abs(current - target) < 0.001) return;

    const duration = 400;
    const startTime = performance.now();

    function tick(now) {
      const elapsed = now - startTime;
      const progress = Math.min(elapsed / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3); // ease-out cubic
      const val = current + (target - current) * eased;
      el.textContent = decimals > 0 ? val.toFixed(decimals) : Math.round(val).toLocaleString();
      if (progress < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  function updateUptime(seconds) {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    let str;
    if (h > 0) {
      str = `${h}h ${m}m`;
    } else if (m > 0) {
      str = `${m}m ${s}s`;
    } else {
      str = `${s}s`;
    }
    $statUptime.textContent = str;
  }

  // =====================
  // Mascot State
  // =====================
  let currentMascotState = 'calm';
  function setMascotState(state) {
    if (state === currentMascotState) return;
    currentMascotState = state;
    $mascotContainer.className = `mascot-container ${state}`;
  }

  // =====================
  // Radial Gauges
  // =====================
  const gaugeCanvases = {};

  function updateGauges(tenantIds, tenants) {
    // Add missing gauges
    tenantIds.forEach(id => {
      if (!gaugeCanvases[id]) {
        const item = document.createElement('div');
        item.className = 'gauge-item';
        item.innerHTML = `
          <canvas class="gauge-canvas" id="gauge-${id}" width="200" height="200"></canvas>
          <span class="gauge-label">${tenants[id].name || id}</span>
          <span class="gauge-value" id="gauge-val-${id}">0%</span>
        `;
        $gaugeGrid.appendChild(item);
        gaugeCanvases[id] = document.getElementById(`gauge-${id}`);
      }
    });

    // Draw each gauge
    tenantIds.forEach(id => {
      const canvas = gaugeCanvases[id];
      const pct = tenants[id].bucket_pct || 0;
      drawRadialGauge(canvas, pct, tenantColorMap[id]);
      const valEl = document.getElementById(`gauge-val-${id}`);
      if (valEl) valEl.textContent = `${Math.round(pct)}%`;
    });
  }

  function drawRadialGauge(canvas, pct, color) {
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;
    const cx = w / 2;
    const cy = h / 2;
    const r = Math.min(cx, cy) - 16;
    const lineWidth = 10;
    const startAngle = 0.75 * Math.PI;
    const endAngle = 2.25 * Math.PI;
    const span = endAngle - startAngle;

    ctx.clearRect(0, 0, w, h);

    // Track
    ctx.beginPath();
    ctx.arc(cx, cy, r, startAngle, endAngle);
    ctx.strokeStyle = 'rgba(255,255,255,0.06)';
    ctx.lineWidth = lineWidth;
    ctx.lineCap = 'round';
    ctx.stroke();

    // Fill
    const fillEnd = startAngle + (pct / 100) * span;
    const fillColor = pct > 90 ? '#ef4444' : pct > 70 ? '#f59e0b' : color;

    ctx.beginPath();
    ctx.arc(cx, cy, r, startAngle, fillEnd);
    ctx.strokeStyle = fillColor;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = 'round';
    ctx.shadowColor = fillColor;
    ctx.shadowBlur = 8;
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Center text
    ctx.fillStyle = '#f1f5f9';
    ctx.font = `700 ${w * 0.18}px 'JetBrains Mono', monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(`${Math.round(pct)}`, cx, cy);
  }

  // =====================
  // Timeline Chart
  // =====================
  function initTimeline() {
    const ctx = document.getElementById('timelineChart').getContext('2d');

    timelineChart = new Chart(ctx, {
      type: 'line',
      data: {
        labels: [],
        datasets: [],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 200 },
        interaction: {
          mode: 'index',
          intersect: false,
        },
        plugins: {
          legend: {
            display: true,
            position: 'top',
            align: 'end',
            labels: {
              color: '#94a3b8',
              font: { family: "'Inter', sans-serif", size: 11 },
              boxWidth: 12,
              boxHeight: 2,
              useBorderRadius: true,
              borderRadius: 1,
              padding: 16,
            },
          },
          tooltip: {
            backgroundColor: '#1e293b',
            titleColor: '#f1f5f9',
            bodyColor: '#94a3b8',
            borderColor: 'rgba(255,255,255,0.08)',
            borderWidth: 1,
            cornerRadius: 8,
            padding: 10,
            bodyFont: { family: "'JetBrains Mono', monospace", size: 12 },
          },
        },
        scales: {
          x: {
            display: true,
            grid: { color: 'rgba(255,255,255,0.03)' },
            ticks: {
              color: '#64748b',
              font: { family: "'JetBrains Mono', monospace", size: 10 },
              maxTicksLimit: 8,
            },
          },
          y: {
            display: true,
            beginAtZero: true,
            grid: { color: 'rgba(255,255,255,0.03)' },
            ticks: {
              color: '#64748b',
              font: { family: "'JetBrains Mono', monospace", size: 10 },
            },
          },
        },
      },
    });
  }

  function updateTimeline(tenantIds) {
    if (!timelineChart) return;

    // Use first tenant's timeline for labels
    const refId = tenantIds[0];
    if (!refId || !tenantTimelines[refId]) return;

    const labels = tenantTimelines[refId].map((d, i) => {
      if (i % 30 === 0) {
        const date = new Date(d.time);
        return date.toLocaleTimeString([], { minute: '2-digit', second: '2-digit' });
      }
      return '';
    });

    const datasets = tenantIds.map(id => {
      const color = tenantColorMap[id];
      return {
        label: tenantSnapshots[id]?.name || id,
        data: (tenantTimelines[id] || []).map(d => d.tpm),
        borderColor: color,
        backgroundColor: color + '18',
        borderWidth: 2,
        pointRadius: 0,
        pointHoverRadius: 4,
        tension: 0.35,
        fill: true,
      };
    });

    timelineChart.data.labels = labels;
    timelineChart.data.datasets = datasets;
    timelineChart.update('none');
  }

  // =====================
  // Rejection Heatmap
  // =====================
  function updateHeatmap(tenantIds) {
    let html = '';

    tenantIds.forEach(id => {
      const row = heatmapData[id] || [];
      const name = tenantSnapshots[id]?.name || id;

      html += `<div class="heatmap-row">`;
      html += `<span class="heatmap-row-label" title="${name}">${name}</span>`;
      html += `<div class="heatmap-row-cells">`;

      // Pad to HEATMAP_COLS
      const padded = new Array(Math.max(0, HEATMAP_COLS - row.length)).fill(0).concat(row);
      padded.forEach(rate => {
        const bg = heatmapColor(rate);
        html += `<div class="heatmap-cell" style="background:${bg}" title="${(rate * 100).toFixed(1)}%"></div>`;
      });

      html += `</div></div>`;
    });

    $heatmapContainer.innerHTML = html;

    // Set grid columns on row cells
    $heatmapContainer.querySelectorAll('.heatmap-row-cells').forEach(el => {
      el.style.display = 'grid';
      el.style.gridTemplateColumns = `repeat(${HEATMAP_COLS}, 1fr)`;
      el.style.gap = '2px';
    });
  }

  function heatmapColor(rate) {
    if (rate <= 0.01) return 'rgba(59, 130, 246, 0.06)';
    if (rate <= 0.1) return 'rgba(59, 130, 246, 0.25)';
    if (rate <= 0.3) return 'rgba(245, 158, 11, 0.45)';
    if (rate <= 0.6) return 'rgba(239, 68, 68, 0.6)';
    return 'rgba(239, 68, 68, 0.9)';
  }

  // =====================
  // Tenant Cards
  // =====================
  function updateTenantCards(tenantIds, tenants) {
    // Build cards if count changed
    const existingIds = new Set(
      Array.from($tenantCardsGrid.querySelectorAll('.tenant-card')).map(el => el.dataset.tenantId)
    );
    const needsRebuild = tenantIds.length !== existingIds.size || tenantIds.some(id => !existingIds.has(id));

    if (needsRebuild) {
      $tenantCardsGrid.innerHTML = '';
      tenantIds.forEach(id => {
        const t = tenants[id];
        const card = document.createElement('div');
        card.className = `card tenant-card ${expandedCards.has(id) ? 'expanded' : ''}`;
        card.dataset.tenantId = id;
        card.innerHTML = buildTenantCardHTML(id, t);
        card.addEventListener('click', () => toggleCard(id, card));
        $tenantCardsGrid.appendChild(card);
      });
    } else {
      // Update values in-place
      tenantIds.forEach(id => {
        const card = $tenantCardsGrid.querySelector(`[data-tenant-id="${id}"]`);
        if (!card) return;
        updateCardValues(card, id, tenants[id]);
      });
    }
  }

  function buildTenantCardHTML(id, t) {
    const pct = t.bucket_pct || 0;
    const barClass = pct > 90 ? 'critical' : pct > 70 ? 'high' : '';
    const tierClass = (t.tier || 'standard').toLowerCase();

    return `
      <div class="tenant-card-header">
        <span class="tenant-name">
          ${t.name || id}
          <span class="tier-badge ${tierClass}">${t.tier || 'standard'}</span>
        </span>
        <svg class="tenant-card-chevron" viewBox="0 0 20 20" fill="currentColor">
          <path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"/>
        </svg>
      </div>
      <div class="tenant-card-summary">
        <div class="tenant-metric">
          <span class="tenant-metric-label">TPM</span>
          <span class="tenant-metric-value" data-field="tpm">${(t.tpm || 0).toLocaleString()}</span>
        </div>
        <div class="tenant-metric">
          <span class="tenant-metric-label">Bucket</span>
          <span class="tenant-metric-value" data-field="bucket">${Math.round(pct)}%</span>
        </div>
        <div class="tenant-metric">
          <span class="tenant-metric-label">Req/min</span>
          <span class="tenant-metric-value" data-field="rpm">${Math.round(t.requests_per_min || 0)}</span>
        </div>
        <div class="tenant-metric">
          <span class="tenant-metric-label">Rejections</span>
          <span class="tenant-metric-value" data-field="rejection">${((t.rejection_rate || 0) * 100).toFixed(1)}%</span>
        </div>
      </div>
      <div class="usage-bar-container">
        <div class="usage-bar-header">
          <span class="usage-bar-label">TPM Usage</span>
          <span class="usage-bar-pct" data-field="bar-pct">${Math.round(pct)}%</span>
        </div>
        <div class="usage-bar-track">
          <div class="usage-bar-fill ${barClass}" style="width: ${pct}%"></div>
        </div>
      </div>
      <div class="tenant-card-details">
        <div class="detail-grid">
          <div class="detail-item">
            <span class="detail-label">Bucket Level</span>
            <span class="detail-value" data-field="detail-bucket">${Math.round(pct)}%</span>
          </div>
          <div class="detail-item">
            <span class="detail-label">Rejection Rate</span>
            <span class="detail-value" data-field="detail-rejection">${((t.rejection_rate || 0) * 100).toFixed(1)}%</span>
          </div>
          <div class="detail-item">
            <span class="detail-label">Tier</span>
            <span class="detail-value">${t.tier || 'standard'}</span>
          </div>
          <div class="detail-item">
            <span class="detail-label">Color</span>
            <span class="detail-value" style="color: ${tenantColorMap[id]}">&block; ${tenantColorMap[id]}</span>
          </div>
        </div>
      </div>
    `;
  }

  function updateCardValues(card, id, t) {
    const pct = t.bucket_pct || 0;
    const barClass = pct > 90 ? 'critical' : pct > 70 ? 'high' : '';

    const set = (field, val) => {
      const el = card.querySelector(`[data-field="${field}"]`);
      if (el) el.textContent = val;
    };

    set('tpm', (t.tpm || 0).toLocaleString());
    set('bucket', `${Math.round(pct)}%`);
    set('rpm', Math.round(t.requests_per_min || 0));
    set('rejection', `${((t.rejection_rate || 0) * 100).toFixed(1)}%`);
    set('bar-pct', `${Math.round(pct)}%`);
    set('detail-bucket', `${Math.round(pct)}%`);
    set('detail-rejection', `${((t.rejection_rate || 0) * 100).toFixed(1)}%`);

    const bar = card.querySelector('.usage-bar-fill');
    if (bar) {
      bar.style.width = `${pct}%`;
      bar.className = `usage-bar-fill ${barClass}`;
    }
  }

  function toggleCard(id, card) {
    if (expandedCards.has(id)) {
      expandedCards.delete(id);
      card.classList.remove('expanded');
    } else {
      expandedCards.add(id);
      card.classList.add('expanded');
    }
  }

  // =====================
  // Init
  // =====================
  function init() {
    initTimeline();
    connect();

    // Demo data for visual preview when no server is running
    // Remove or gate behind a flag in production
    if (location.search.includes('demo')) {
      startDemoMode();
    }
  }

  // =====================
  // Demo Mode
  // =====================
  function startDemoMode() {
    const tenants = ['acme-corp', 'globex', 'initech', 'umbrella'];
    const tiers = ['premium', 'standard', 'standard', 'basic'];
    const names = ['Acme Corp', 'Globex Inc', 'Initech', 'Umbrella Co'];
    let tick = 0;

    setConnectionState('connected');

    setInterval(() => {
      tick++;
      const msg = {
        timestamp: Date.now(),
        uptime: tick,
        fairness_index: 0.85 + Math.sin(tick * 0.05) * 0.1,
        tenants: {},
      };

      tenants.forEach((id, i) => {
        const base = 2000 + i * 1500;
        msg.tenants[id] = {
          name: names[i],
          tier: tiers[i],
          tpm: Math.round(base + Math.sin(tick * 0.1 + i) * 500 + Math.random() * 200),
          bucket_pct: Math.max(5, Math.min(98, 50 + Math.sin(tick * 0.07 + i * 2) * 40 + Math.random() * 10)),
          requests_per_min: Math.round(40 + Math.sin(tick * 0.12 + i) * 20 + Math.random() * 5),
          rejection_rate: Math.max(0, Math.sin(tick * 0.04 + i * 1.5) * 0.3 + Math.random() * 0.05),
        };
      });

      handleMessage(msg);
    }, 1000);
  }

  // Start
  document.addEventListener('DOMContentLoaded', init);
})();
