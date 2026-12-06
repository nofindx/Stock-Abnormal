/* Local design prototype. Deliberately separate from all production storage keys and APIs. */
const STORAGE_KEY = 'stock300:design:watchlist:v1';
const LIMIT = 20;
const fixtures = [
  {code:'002521',name:'齐峰新材',price:'9.62',change:'+1.48%',state:'safe',metrics:['+8.32%','1次','+24.16%','+56.83%'],tones:['base','base','base','base']},
  {code:'301502',name:'华阳智能',price:'56.28',change:'+8.16%',state:'risk',metrics:['+28.46%','2次','+82.17%','+126.35%'],tones:['warning','base','severe','base']},
  {code:'688585',name:'上纬新材',price:'43.76',change:'+5.28%',state:'regulated',regulation:'严重异动',metrics:['+12.73%','2次','+46.28%','+118.62%'],tones:['base','base','base','base']},
  {code:'301313',name:'凡拓数创',price:'36.45',change:'−2.31%',state:'regulated',regulation:'普通异动',metrics:['−4.82%','1次','+18.56%','+47.22%'],tones:['base','base','base','base']},
  {code:'600825',name:'新华传媒',price:'—',change:'—',state:'unavailable',metrics:['—','—','—','—'],tones:['unknown','unknown','unknown','unknown']},
  {code:'001219',name:'青岛食品',price:'16.35',change:'+1.62%',state:'safe',metrics:['+6.24%','1次','+18.52%','+42.68%'],tones:['base','base','base','base']},
  ...[['002674','兴业科技'],['603429','集友股份'],['002980','华盛昌'],['603176','汇通集团'],['603629','利通电子'],['002689','远大智能'],['603335','迪生力'],['603039','泛微网络'],['300964','本川智能'],['301085','亚康股份'],['688225','亚信安全'],['002213','大为股份'],['603211','晋拓股份'],['301261','恒工精密'],['002122','汇洲智能']].map(([code,name],i)=>({code,name,price:(12+i*.23).toFixed(2),change:`+${(1+i*.11).toFixed(2)}%`,state:'safe',metrics:['+6.24%','0次','+18.52%','+42.68%'],tones:['base','base','base','base']}))
];
const defaultCodes = fixtures.slice(0, 5).map(stock => stock.code);
const initials = { '002521': 'qfxc', '301502': 'hyzn', '688585': 'swxc', '301313': 'ftsc', '600825': 'xhcm', '001219': 'qdsp' };
const $ = selector => document.querySelector(selector);
const labels = { safe: '安全', risk: '风险', regulated: '监管', unavailable: '待更新' };
const metrics = [
  { label: '3日', title: '3 日偏离' },
  { label: '同向', title: '10 日同向', isCount: true },
  { label: '10日', title: '10 日偏离' },
  { label: '30日', title: '30 日偏离' }
];
const ringColors = { base: '#B9D6F2', warning: '#F5C542', severe: '#D94A45', unknown: '#DCEBFA' };
let selectedCode = '001219';
let watchlist = readWatchlist();
let historyCodes = ['002521', '301502'];
let toastTimer;

function stockByCode(code) {
  return fixtures.find(stock => stock.code === code);
}

function readWatchlist() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === null) return [...defaultCodes];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [...defaultCodes];
    return [...new Set(parsed.filter(code => typeof code === 'string' && stockByCode(code)))].slice(0, LIMIT);
  } catch {
    return [...defaultCodes];
  }
}

function persist(next) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    watchlist = next;
    return true;
  } catch {
    toast('本机存储不可用，请检查浏览器存储设置');
    return false;
  }
}

function toast(message) {
  clearTimeout(toastTimer);
  $('#toast').textContent = message;
  $('#toast').classList.add('visible');
  toastTimer = setTimeout(() => $('#toast').classList.remove('visible'), 2100);
}

function changeClass(stock) {
  if (stock.change === '—') return 'flat';
  return stock.change.startsWith('−') ? 'down' : 'up';
}

function presentMetric(stock, index) {
  const definition = metrics[index];
  const value = stock.metrics[index];
  const tone = stock.tones[index];
  const magnitude = Math.abs(Number.parseFloat(value.replace('−', '-')));
  const confirmed = tone !== 'unknown' && Number.isFinite(magnitude);
  const down = value.startsWith('−');
  const growth = /^(30|68)/.test(stock.code);
  const thresholds = [growth ? 30 : 20, growth ? 3 : 4, down ? 50 : 100, down ? 70 : 200];
  const limit = thresholds[index];
  const remaining = confirmed ? Math.max(0, limit - magnitude) : null;
  const progress = confirmed ? Math.min(100, magnitude / limit * 100) : null;
  const thresholdLabel = `${down ? '−' : '+'}${limit}${definition.isCount ? '次' : '%'}`;
  let remainingText = '数据待更新';
  let ringText = '—';
  if (confirmed) {
    ringText = remaining === 0 ? '已触及' : definition.isCount ? `${remaining}次` : `${remaining.toFixed(2)}%`;
    remainingText = remaining === 0 ? '已触及阈值' : definition.isCount ? `距阈值还差${remaining}次` : `距阈值还差${remaining.toFixed(2)}个百分点`;
  }
  return { ...definition, value, tone, magnitude, confirmed, limit, progress, thresholdLabel, remainingText, ringText };
}

function watchMetric(stock, index) {
  const metric = presentMetric(stock, index);
  const direction = metric.value.startsWith('−') ? '−' : '';
  const value = metric.isCount && metric.confirmed ? `${direction}${metric.magnitude}/${metric.limit}` : metric.value;
  const summary = metric.confirmed
    ? `${metric.title} ${metric.value}，阈值 ${metric.thresholdLabel}，${metric.remainingText}`
    : `${metric.title} ${metric.remainingText}`;
  const track = metric.isCount && metric.confirmed
    ? `<span class="metric-track segments">${Array.from({ length: metric.limit }, (_, step) => `<span class="metric-segment${step < metric.magnitude ? ' filled' : ''}"></span>`).join('')}</span>`
    : `<span class="metric-track">${metric.confirmed ? `<span class="metric-fill" style="--progress:${metric.progress}%"></span>` : ''}</span>`;
  return `<span class="watch-metric metric-${metric.tone}" title="${summary}">
    <span class="watch-metric-caption" aria-hidden="true"><span class="metric-name">${metric.label}</span><span class="metric-value${value.length > 7 ? ' metric-value-long' : ''}">${value}</span></span>
    <span aria-hidden="true">${track}</span><span class="sr-only">${summary}</span>
  </span>`;
}

function watchCard(stock) {
  const status = labels[stock.state];
  return `<button class="watch-card" data-open="${stock.code}" aria-labelledby="stock-${stock.code}" aria-describedby="metrics-${stock.code}">
    <span class="watch-top">
      <span class="stock-line" id="stock-${stock.code}"><span class="stock-name">${stock.name}</span><span class="stock-code">${stock.code}</span><span class="state-pill state-${stock.state}">${status}</span></span>
      <span class="quote"><span class="quote-label">当前涨跌</span><span class="quote-value ${changeClass(stock)}">${stock.change}</span></span>
    </span>
    <span class="watch-metrics" id="metrics-${stock.code}">${metrics.map((_, index) => watchMetric(stock, index)).join('')}</span>
  </button>`;
}

function renderHome() {
  $('#watchlist-home').innerHTML = watchlist.length ? `
    <div class="watchlist-head">
      <div class="watchlist-title"><h3>自选股</h3><span>${watchlist.length} / ${LIMIT}</span></div>
      <button class="snapshot-refresh" id="refresh-watchlist" aria-label="刷新自选股行情" aria-busy="false"><img class="snapshot-refresh-icon" src="assets/refresh.svg" width="14" height="14" alt=""></button>
    </div>
    <div class="watchlist-cards">${watchlist.map(code => watchCard(stockByCode(code))).join('')}</div>` : `
    <div class="guide-card card">
      <div class="guide-target" aria-hidden="true"><div class="guide-ring guide-ring-outer"><div class="guide-ring guide-ring-middle"><div class="guide-ring guide-ring-inner"><div class="guide-pointer"></div></div></div></div></div>
      <h3 class="guide-line guide-line-primary">搜索你想查询的股票</h3>
      <div class="guide-lines"><span class="guide-line guide-line-secondary">按交易所最新规则计算</span>${['当前异动状态', '四项预警阈值', '未来十日偏离'].map(label => `<span class="guide-line guide-line-item"><span class="guide-bullet">·</span>${label}</span>`).join('')}</div>
    </div>`;
  updateWatchToggle();
}

function updateWatchToggle() {
  const toggle = $('#watch-toggle');
  const selected = watchlist.includes(selectedCode);
  toggle.textContent = selected ? '−自选' : '+自选';
  toggle.classList.toggle('limit', !selected && watchlist.length >= LIMIT);
  toggle.setAttribute('aria-label', `${selected ? '移出' : '加入'}自选：${stockByCode(selectedCode).name}`);
  toggle.setAttribute('aria-pressed', String(selected));
}

function detailMetric(stock, index) {
  const metric = presentMetric(stock, index);
  const value = metric.confirmed && !metric.isCount ? metric.value.slice(0, -1) : metric.value;
  return `<div class="card metric-card metric-card-${metric.tone}">
    <div class="metric-copy">
      <span class="metric-label metric-label-${metric.tone}">${metric.title}</span>
      <div class="metric-current${metric.isCount ? ' metric-current-count' : ''}"><span class="metric-current-number${!metric.confirmed ? ' unknown-number' : value.length > 6 ? ' long-number' : ''}">${value}</span>${metric.confirmed && !metric.isCount ? '<span class="metric-current-unit">%</span>' : ''}</div>
      <span class="metric-target">${metric.confirmed ? `阈值 ${metric.thresholdLabel}` : '数据待更新'}</span>
    </div>
    <div class="metric-ring" style="background:conic-gradient(${ringColors[metric.tone]} ${metric.progress ?? 0}%, #E5E7EB 0)"><span class="metric-ring-inner"><span class="metric-ring-value metric-ring-value-percent">${metric.ringText}</span></span></div>
  </div>`;
}

function simulationPreview(stock) {
  if (stock.state === 'unavailable') return '<div class="simulation-loading">模拟数据暂不可用</div>';
  const rows = [
    ['3 日偏离', '—', '—'],
    ['10 日偏离', '—', '—'],
    ['30 日偏离', '—', '—'],
    ['距最近阈值', '—', '—']
  ];
  return `<div class="matrix-card matrix-count-2">
    <div class="matrix-head"><span class="matrix-label">指标</span><span class="matrix-column"><span class="day-badge">T+1</span><span class="table-date">11-30</span></span><span class="matrix-column"><span class="day-badge">T+2</span><span class="table-date">12-01</span></span></div>
    ${['股票涨幅', '指数涨幅'].map(label => `<div class="matrix-row"><span class="matrix-label">${label}</span>${[1, 2].map(() => '<span class="matrix-cell"><span class="matrix-input-wrap"><span class="matrix-value">0.00</span><span class="matrix-suffix">%</span></span></span>').join('')}</div>`).join('')}
    ${rows.map(([label, first, second]) => `<div class="matrix-row"><span class="matrix-label">${label}</span><span class="matrix-cell"><span class="matrix-value">${first}</span></span><span class="matrix-cell"><span class="matrix-value">${second}</span></span></div>`).join('')}
  </div>`;
}

function renderDetail() {
  const stock = stockByCode(selectedCode);
  const regulated = stock.state === 'regulated';
  const risk = stock.state === 'risk';
  const unknown = stock.state === 'unavailable';
  const banner = regulated ? 'monitoring' : risk ? 'risk' : unknown ? 'neutral' : 'safe';
  const tone = risk ? 'risk' : unknown ? 'unknown' : 'safe';
  const summary = risk ? '存在异动风险' : unknown ? '未知状态' : '暂无异动风险';
  const forecast = risk ? '次日可能触发：10 日偏离' : unknown ? '次日预测暂不可用' : '未发现下一交易日可触发的异动规则';
  $('#stock-detail').innerHTML = `
    <div class="status-banner card status-${banner}">
      <div class="summary-top">
        <div class="stock-identity"><span class="status-name" title="${stock.name}">${stock.name}</span><span class="status-symbol">${stock.code}</span><button id="watch-toggle" class="watch-toggle" type="button"></button></div>
        <div class="quote-line"><span class="status-price change ${changeClass(stock)}">${stock.price}</span><span class="change ${changeClass(stock)}">${stock.change}</span></div>
      </div>
      <div class="status-label-divider"></div>
      <div class="status-stock-line">
        <span class="status-pill status-pill-${tone}">${summary}</span>
        <div class="next-day-forecast">${unknown ? '' : '<span class="next-day-forecast-date">按 2026-11-27 收盘数据预测 2026-11-30</span>'}<span class="next-day-forecast-result">${forecast}</span></div>
        ${regulated ? `<div class="monitoring-summary"><div class="monitoring-divider"></div><span class="monitoring-badge">${stock.regulation}</span><span class="monitoring-meta">监管日期：11-25 至 12-01 · 剩余 <strong class="monitoring-emphasis">02</strong> 天</span><span class="monitoring-reason">监管原因：${stock.regulation}公告</span></div>` : ''}
      </div>
    </div>
    <div class="metric-grid">${metrics.map((_, index) => detailMetric(stock, index)).join('')}</div>
    <div class="simulation-section">
      <div class="simulation-head"><div class="simulation-heading"><h3 class="simulation-title">模拟计算</h3><p class="simulation-note">填入股票与指数涨幅后自动重算</p></div><div class="days-picker"><button class="day-option" data-preserved="十日模拟计算">10日计算</button><button class="simulation-clear" data-preserved="清空模拟输入" aria-label="清空模拟输入"><img class="history-trash" src="assets/clear-history.svg" width="16" height="16" alt=""></button></div></div>
      ${simulationPreview(stock)}
    </div>
    <div class="stock-share-card card">
      <div class="simulation-heading"><h3 class="simulation-title">分享一下</h3><p class="simulation-note">保存当前股票状态与异动计算结果</p></div>
      <div class="share-actions"><button class="share-btn share-btn--primary" data-preserved="微信分享"><img class="share-btn-icon" src="assets/friend.svg" width="16" height="16" alt="">发给朋友</button><button class="share-btn share-btn--ghost" data-preserved="保存图片"><img class="share-btn-icon" src="assets/save.svg" width="16" height="16" alt="">保存图片</button></div>
    </div>`;
  updateWatchToggle();
  document.querySelector('[data-search="detail"] input').value = `${stock.name} ${stock.code}`;
  closeSearchResults(document.querySelector('[data-search="detail"]'));
}

function renderSearchShell() {
  for (const region of document.querySelectorAll('.search-region')) {
    const id = `stock-search-${region.dataset.search}`;
    region.innerHTML = `<div class="search-wrap">
      <div class="search-box"><span class="search-icon" aria-hidden="true"></span><label class="sr-only" for="${id}">搜索股票名称或代码</label><input class="search-input" id="${id}" autocomplete="off" placeholder="输入股票名称、代码或首字母"><button class="clear-icon" data-clear-search aria-label="清除搜索" hidden>×</button></div>
      <div class="suggestions card" hidden></div>
    </div><div class="history-row">
      <span class="history-title-wrap"><span class="history-clock" aria-hidden="true"><span class="clock-hand clock-hand-hour"></span><span class="clock-hand clock-hand-minute"></span></span><span class="history-label">历史:</span></span>
      <span class="history-items"></span><button class="history-clear" data-clear-history aria-label="清空搜索历史"><img class="history-trash" src="assets/clear-history.svg" width="16" height="16" alt=""></button>
    </div>`;
    const input = region.querySelector('input');
    input.addEventListener('input', () => renderSearch(region));
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter') region.querySelector('.suggestions:not([hidden]) [data-open]')?.click();
      if (event.key === 'Escape') closeSearchResults(region);
    });
  }
  renderHistory();
}

function renderHistory() {
  for (const list of document.querySelectorAll('.history-items')) {
    list.innerHTML = historyCodes.length ? historyCodes.map(code => `<button class="history-chip" data-open="${code}"><span class="history-chip-name">${stockByCode(code).name}</span><span class="history-chip-arrow" aria-hidden="true">›</span></button>`).join('') : '<span class="history-empty">暂无搜索记录</span>';
  }
}

function closeSearchResults(region) {
  region.querySelector('.suggestions').hidden = true;
  region.querySelector('[data-clear-search]').hidden = !region.querySelector('input').value;
}

function renderSearch(region) {
  const query = region.querySelector('input').value.trim().toLowerCase();
  if (!query) {
    closeSearchResults(region);
    return;
  }
  region.querySelector('[data-clear-search]').hidden = false;
  const results = region.querySelector('.suggestions');
  const matching = fixtures.filter(stock => stock.code.includes(query) || stock.name.includes(query) || (initials[stock.code] || '').includes(query)).slice(0, 5);
  results.innerHTML = matching.length ? matching.map(stock => `<button class="suggestion" data-open="${stock.code}"><span class="suggestion-identity"><span class="suggestion-name">${stock.name}</span><span class="suggestion-code">${stock.code}</span></span></button>`).join('') : '<div class="search-empty">演示库中暂无匹配股票</div>';
  results.hidden = false;
}

function switchView(view) {
  $('.workspace').classList.toggle('show-detail', view === 'detail');
  document.querySelectorAll('.mobile-switch button').forEach(button => {
    const active = button.dataset.view === view;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
}

function openStock(code) {
  if (!stockByCode(code)) return;
  selectedCode = code;
  historyCodes = [code, ...historyCodes.filter(previous => previous !== code)].slice(0, 5);
  const homeSearch = $('[data-search="home"]');
  homeSearch.querySelector('input').value = '';
  closeSearchResults(homeSearch);
  renderHistory();
  renderDetail();
  switchView('detail');
  $('#detail-scroll').scrollTop = 0;
}

function toggleWatch() {
  const selected = watchlist.includes(selectedCode);
  if (!selected && watchlist.length >= LIMIT) {
    toast('最多添加 20 只自选股，请先移除一只');
    return;
  }
  const next = selected ? watchlist.filter(code => code !== selectedCode) : [...watchlist, selectedCode];
  if (!persist(next)) return;
  renderHome();
  markScenario(null);
  toast(selected ? '已移出自选' : '已加入自选');
}

function markScenario(name) {
  document.querySelectorAll('[data-scenario]').forEach(button => {
    const active = button.dataset.scenario === name;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
}

function setScenario(name) {
  const next = name === 'empty' ? [] : name === 'full' ? fixtures.filter(stock => stock.code !== '001219').slice(0, LIMIT).map(stock => stock.code) : [...defaultCodes];
  if (!persist(next)) return;
  selectedCode = '001219';
  markScenario(name);
  renderDetail();
  renderHome();
  switchView('home');
  $('#home-scroll').scrollTop = 0;
  const homeSearch = $('[data-search="home"]');
  homeSearch.querySelector('input').value = '';
  closeSearchResults(homeSearch);
}

function refreshPreview(button) {
  if (button.getAttribute('aria-busy') === 'true') return;
  button.setAttribute('aria-busy', 'true');
  window.setTimeout(() => {
    if (!button.isConnected) return;
    button.setAttribute('aria-busy', 'false');
    toast('演示数据已刷新');
  }, 540);
}

function showLegalInformation(kind) {
  $('#dialog-title').textContent = kind === 'privacy' ? '隐私与用户协议' : '规则说明';
  $('#dialog-content').textContent = kind === 'privacy'
    ? '新增的自选名单仅保存在本机。清除小程序数据或更换设备后，名单不会自动恢复。'
    : '自选卡与详情使用同一份四项预警结果。条形显示达阈值的进度，次数刻度按详情阈值分段。';
  $('#info-dialog').showModal();
}

document.addEventListener('click', event => {
  const target = event.target.closest('button');
  if (!target) return;
  if (target.dataset.open) openStock(target.dataset.open);
  if (target.dataset.scenario) setScenario(target.dataset.scenario);
  if (target.dataset.view) switchView(target.dataset.view);
  if (target.dataset.placeholder) toast('当前预览展示首页与个股详情');
  if (target.dataset.preserved) toast(`${target.dataset.preserved}在小程序内使用`);
  if (target.id === 'watch-toggle') toggleWatch();
  if (target.id === 'refresh-watchlist') refreshPreview(target);
  if (target.hasAttribute('data-clear-search')) {
    const region = target.closest('.search-region');
    const input = region.querySelector('input');
    input.value = '';
    closeSearchResults(region);
    if (region.dataset.search === 'detail') {
      switchView('home');
      $('[data-search="home"] input').focus();
    } else {
      input.focus();
    }
  }
  if (target.hasAttribute('data-clear-history')) {
    historyCodes = [];
    renderHistory();
    toast('已清空搜索历史');
  }
  if (target.dataset.legal) showLegalInformation(target.dataset.legal);
  if (target.id === 'close-dialog') $('#info-dialog').close();
});

window.addEventListener('storage', event => {
  if (event.key !== STORAGE_KEY) return;
  watchlist = readWatchlist();
  renderHome();
});

renderSearchShell();
renderDetail();
renderHome();
markScenario(!watchlist.length ? 'empty' : watchlist.length === LIMIT ? 'full' : watchlist.join(',') === defaultCodes.join(',') ? 'populated' : null);
