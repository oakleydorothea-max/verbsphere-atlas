/* ══════════════════════════════════════════════════════════
   VerbSphere Control Panel v4.1 — Frontend Logic
   i18next-powered, Profiles + Generate architecture
   ══════════════════════════════════════════════════════════ */

// ── Base path (handles deployment behind nginx sub-path) ─
const BASE = (() => {
  const script = document.querySelector('script[data-base]');
  if (script && script.dataset.base) return script.dataset.base;
  // Fallback: detect from current URL path
  const path = window.location.pathname;
  if (path.includes('/verbsphere')) return '/verbsphere';
  return '';
})();

function apiPath(p) { return BASE + p; }

// ── i18n Init ────────────────────────────────────────────
const savedLang = localStorage.getItem('verbsphere_lang') || 'en';
i18next.init({
  lng: savedLang,
  fallbackLng: 'en',
  resources: {
    en: { translation: window.VS_I18N_EN },
    zh: { translation: window.VS_I18N_ZH },
  },
}, () => {
  applyI18n();
  document.documentElement.lang = savedLang === 'zh' ? 'zh-CN' : 'en';
});

function t(key) { return i18next.t(key); }

function applyI18n() {
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.dataset.i18n;
    if (key) el.textContent = t(key);
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    const key = el.dataset.i18nPlaceholder;
    if (key) el.placeholder = t(key);
  });
}

// ── Auth ─────────────────────────────────────────────────
let AUTH_TOKEN = sessionStorage.getItem('verbsphere_token') || '';

function getHeaders() {
  const h = { 'Content-Type': 'application/json' };
  if (AUTH_TOKEN) h['Authorization'] = `Bearer ${AUTH_TOKEN}`;
  return h;
}

function saveToken(token) {
  AUTH_TOKEN = token;
  sessionStorage.setItem('verbsphere_token', token);
}

function handle401() {
  clearToken();
  document.getElementById('loginOverlay').style.display = 'flex';
  document.getElementById('mainLayout').style.display = 'none';
}

function clearToken() {
  AUTH_TOKEN = '';
  sessionStorage.removeItem('verbsphere_token');
}

const API = {
  async get(url) {
    const r = await fetch(url, { headers: getHeaders() });
    if (r.status === 401) { handle401(); throw new Error('Unauthorized'); }
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, { method: 'POST', headers: getHeaders(), body: JSON.stringify(body) });
    if (r.status === 401) { handle401(); throw new Error('Unauthorized'); }
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || JSON.stringify(data));
    return data;
  },
  async put(url, body) {
    const r = await fetch(url, { method: 'PUT', headers: getHeaders(), body: JSON.stringify(body) });
    if (r.status === 401) { handle401(); throw new Error('Unauthorized'); }
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || JSON.stringify(data));
    return data;
  },
  async del(url) {
    const r = await fetch(url, { method: 'DELETE', headers: getHeaders() });
    if (r.status === 401) { handle401(); throw new Error('Unauthorized'); }
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
};

// ── State ────────────────────────────────────────────────
let profiles = [];
let providers = {};
let roots = [];
let editingProfileId = null;

// ── DOM ──────────────────────────────────────────────────
const $ = (id) => document.getElementById(id);

// ── Status ───────────────────────────────────────────────
function setStatus(textKey, dotClass = 'idle') {
  $('statusText').textContent = t(textKey);
  const dot = $('statusDot');
  dot.className = 'status-dot ' + dotClass;
}

// ── Navigation ───────────────────────────────────────────
document.querySelectorAll('.nav-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    const pageId = 'page' + btn.dataset.page.charAt(0).toUpperCase() + btn.dataset.page.slice(1);
    $(pageId).classList.add('active');
    if (btn.dataset.page === 'profiles') loadProfiles();
    if (btn.dataset.page === 'generate') loadGeneratePage();
  });
});

// ── Language Switch ──────────────────────────────────────
$('btnLang').addEventListener('click', () => {
  const newLang = i18next.language === 'en' ? 'zh' : 'en';
  i18next.changeLanguage(newLang, () => {
    localStorage.setItem('verbsphere_lang', newLang);
    document.documentElement.lang = newLang === 'zh' ? 'zh-CN' : 'en';
    applyI18n();
    loadProfiles(); // re-render
  });
});

// ═══════════════ Login ═══════════════
$('btnLogin').addEventListener('click', async () => {
  const token = $('loginToken').value.trim();
  if (!token) return;
  try {
    saveToken(token);
    await API.post(apiPath('/api/auth/verify'));
    $('loginOverlay').style.display = 'none';
    $('mainLayout').style.display = 'block';
    await initApp();
  } catch (e) {
    clearToken();
    $('loginError').style.display = 'block';
    $('loginError').textContent = t('login.error');
  }
});

$('loginToken').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') $('btnLogin').click();
});

// ═══════════════ Init ═══════════════
async function initApp() {
  setStatus('status.ready');
  try {
    [providers, roots] = await Promise.all([
      API.get(apiPath('/api/providers')),
      API.get(apiPath('/api/roots')),
    ]);
  } catch (e) { /* non-critical */ }
  await loadProfiles();
}

// If already authed from previous session, auto-login
if (AUTH_TOKEN) {
  (async () => {
    try {
      await API.post(apiPath('/api/auth/verify'));
      $('loginOverlay').style.display = 'none';
      $('mainLayout').style.display = 'block';
      await initApp();
    } catch (e) {
      handle401();
    }
  })();
}

// ═══════════════ PROFILES PAGE ═══════════════
async function loadProfiles() {
  try {
    profiles = await API.get(apiPath('/api/profiles'));
  } catch (e) {
    profiles = [];
  }
  renderProfiles();
  renderPresetDropdown();
}

function renderProfiles() {
  const list = $('profilesList');
  if (profiles.length === 0) {
    list.innerHTML = `<p class="empty-hint">${t('profiles.empty')}</p>`;
    return;
  }
  list.innerHTML = profiles.map(p => `
    <div class="profile-card">
      <div class="profile-card-header">
        <strong>${escapeHtml(p.name)}</strong>
        <span class="profile-model">${escapeHtml(p.model_id)}</span>
      </div>
      <div class="profile-card-body">
        <span class="profile-url">${escapeHtml(p.base_url)}</span>
        <span class="profile-key">${p.api_key_masked ? t('profiles.key_set') : t('profiles.key_not_set')}</span>
      </div>
      <div class="profile-card-actions">
        <button class="btn btn-sm" onclick="editProfile('${p.id}')">${t('profiles.edit')}</button>
        <button class="btn btn-sm btn-danger" onclick="deleteProfile('${p.id}')">${t('profiles.delete')}</button>
      </div>
    </div>
  `).join('');
}

function renderPresetDropdown() {
  const menu = $('presetMenu');
  menu.innerHTML = Object.entries(providers).map(([key, p]) => `
    <div class="dropdown-item" onclick="createFromPreset('${key}')">
      <strong>${escapeHtml(p.name)}</strong>
      <small>${escapeHtml(p.models?.[0]?.id || '')}</small>
    </div>
  `).join('');
}

// Toggle dropdown
$('presetDropdown').addEventListener('click', (e) => {
  $('presetMenu').classList.toggle('show');
});
document.addEventListener('click', (e) => {
  if (!$('presetDropdown').contains(e.target)) {
    $('presetMenu').classList.remove('show');
  }
});

$('btnNewProfile').addEventListener('click', () => openEditPanel(null));

async function createFromPreset(providerKey) {
  const pdata = providers[providerKey];
  if (!pdata) return;
  $('presetMenu').classList.remove('show');

  // Open edit panel pre-filled
  openEditPanel(null, {
    name: pdata.name,
    model_id: pdata.models?.[0]?.id || '',
    base_url: pdata.base_url || '',
    models_url: pdata.models_url || '',
  });
}

// ═══════════════ PROFILE EDIT OVERLAY ═══════════════
function openEditPanel(profileId, defaults = {}) {
  editingProfileId = profileId;
  $('editOverlay').style.display = 'flex';

  if (profileId) {
    const p = profiles.find(x => x.id === profileId);
    if (p) {
      $('editTitle').textContent = t('profile.edit_title');
      $('editName').value = p.name;
      $('editModelId').value = p.model_id;
      $('editBaseUrl').value = p.base_url;
      $('editThinking').value = p.thinking || 'off';
      $('editTemperature').value = p.temperature || 0.3;
      $('editTempVal').textContent = p.temperature || 0.3;
      $('editKeyStatus').textContent = p.api_key_masked || t('profiles.key_not_set');
      $('editNewKey').value = '';
    }
  } else {
    $('editTitle').textContent = t('profile.new_title');
    $('editName').value = defaults.name || '';
    $('editModelId').value = defaults.model_id || '';
    $('editBaseUrl').value = defaults.base_url || '';
    $('editModelsUrl').value = defaults.models_url || '';
    $('editThinking').value = 'off';
    $('editTemperature').value = 0.3;
    $('editTempVal').textContent = '0.3';
    $('editKeyStatus').textContent = t('profiles.key_not_set');
    $('editNewKey').value = '';
  }
  $('fetchedModels').style.display = 'none';
}

function closeEditPanel() {
  $('editOverlay').style.display = 'none';
  editingProfileId = null;
}

$('btnEditClose').addEventListener('click', closeEditPanel);
$('btnEditCancel').addEventListener('click', closeEditPanel);
$('editOverlay').addEventListener('click', (e) => {
  if (e.target === $('editOverlay')) closeEditPanel();
});

// Temperature slider
$('editTemperature').addEventListener('input', () => {
  $('editTempVal').textContent = $('editTemperature').value;
});

// Fetch models
$('btnFetchModels').addEventListener('click', async () => {
  const url = $('editModelsUrl').value.trim();
  if (!url) return;
  const btn = $('btnFetchModels');
  btn.textContent = t('profile.fetching');
  btn.disabled = true;
  try {
    const body = { base_url: url.replace('/models', '').replace(/\/$/, '') };
    if (editingProfileId) body.profile_id = editingProfileId;
    const result = await API.post(apiPath('/api/profiles/fetch-models'), body);
    $('fetchedModels').style.display = 'block';
    if (result.ok && result.models.length > 0) {
      $('fetchedModels').innerHTML = `
        <small>${t('profile.select_model')}:</small>
        ${result.models.map(m => `
          <span class="model-chip" onclick="$('editModelId').value='${escapeHtml(m.id)}'">${escapeHtml(m.id)}</span>
        `).join('')}
      `;
    } else {
      $('fetchedModels').innerHTML = `<small class="error-msg">${result.error || t('misc.fetch_error')}</small>`;
    }
  } catch (e) {
    $('fetchedModels').style.display = 'block';
    $('fetchedModels').innerHTML = `<small class="error-msg">${e.message}</small>`;
  }
  btn.textContent = t('profile.fetch');
  btn.disabled = false;
});

// Save profile
$('btnEditSave').addEventListener('click', async () => {
  const data = {
    name: $('editName').value.trim(),
    model_id: $('editModelId').value.trim(),
    base_url: $('editBaseUrl').value.trim(),
    thinking: $('editThinking').value,
    temperature: parseFloat($('editTemperature').value),
  };
  const newKey = $('editNewKey').value.trim();
  if (newKey) data.api_key = newKey;

  try {
    setStatus('status.saving', 'generating');
    if (editingProfileId) {
      await API.put(apiPath('/api/profiles/') + editingProfileId, data);
    } else {
      await API.post(apiPath('/api/profiles'), data);
    }
    $('editNewKey').value = ''; // Clear immediately
    await loadProfiles();
    closeEditPanel();
    setStatus('status.ready');
    // Refresh generate page profile list
    if ($('pageGenerate').classList.contains('active')) await loadGeneratePage();
  } catch (e) {
    setStatus('misc.error', 'error');
    alert(e.message);
  }
});

// Update key only
$('btnUpdateKey').addEventListener('click', async () => {
  const newKey = $('editNewKey').value.trim();
  if (!newKey) return;
  if (!editingProfileId) {
    alert('Save profile first before setting a key.');
    return;
  }
  try {
    await API.put(apiPath('/api/profiles/') + editingProfileId, { api_key: newKey });
    $('editNewKey').value = '';
    $('editKeyStatus').textContent = '••••••••';
    setStatus('status.ready');
  } catch (e) {
    alert(e.message);
  }
});

// Delete profile from within edit panel
$('btnEditDelete').addEventListener('click', async () => {
  if (!editingProfileId) return;
  await deleteProfile(editingProfileId);
  closeEditPanel();
});

// ═══════════════ Profile actions ═══════════════
async function editProfile(id) {
  openEditPanel(id);
}

async function deleteProfile(id) {
  if (!confirm(t('profiles.confirm_delete'))) return;
  try {
    await API.del(apiPath('/api/profiles/') + id);
    await loadProfiles();
  } catch (e) {
    alert(e.message);
  }
}

// ═══════════════ GENERATE PAGE ═══════════════
async function loadGeneratePage() {
  // Load profiles
  try { profiles = await API.get(apiPath('/api/profiles')); } catch (e) { profiles = []; }
  // Load roots
  try { roots = await API.get(apiPath('/api/roots')); } catch (e) { roots = []; }

  // Populate profile dropdown
  const sel = $('genProfile');
  sel.innerHTML = `<option value="">-- ${t('generate.select_profile')} --</option>` +
    profiles.map(p => `<option value="${p.id}">${escapeHtml(p.name)} (${escapeHtml(p.model_id)})</option>`).join('');

  // Populate root dropdown
  const rsel = $('genRoot');
  rsel.innerHTML = `<option value="">-- ${t('generate.select_root')} --</option>` +
    roots.map(r => `<option value="${r.root_id}">${escapeHtml(r.root_id)} — ${escapeHtml(r.root_form)} (${escapeHtml(r.root_gloss)})</option>`).join('');

  // Show empty state if no profiles
  if (profiles.length === 0) {
    $('genEmpty').style.display = 'block';
    $('genResult').style.display = 'none';
  }

  // Root info on select
  $('genRoot').addEventListener('change', () => {
    const root = roots.find(r => r.root_id === $('genRoot').value);
    if (root) {
      $('genRootInfo').innerHTML = `
        <strong>${escapeHtml(root.root_language)}</strong> ${escapeHtml(root.root_form)}
        — ${escapeHtml(root.root_gloss)}
        ${root.root_pie ? `<br>PIE: ${escapeHtml(root.root_pie)} (${escapeHtml(root.root_pie_gloss)})` : ''}
      `;
    } else {
      $('genRootInfo').textContent = t('generate.root_info');
    }
  });
}

// Generate
$('btnGenerate').addEventListener('click', () => doGenerate(false));
$('btnDryRun').addEventListener('click', () => doGenerate(true));

async function doGenerate(dryRun) {
  const profileId = $('genProfile').value;
  const wordId = $('genWordId').value.trim();
  const rootId = $('genRoot').value;
  const spelling = $('genSpelling').value.trim();
  const disamb = $('genDisamb').value.trim();

  if (!wordId) { alert('Enter a Word ID'); return; }
  if (!rootId) { alert('Select a root node'); return; }
  if (!dryRun && !profileId) { alert('Select a profile'); return; }

  setStatus('status.generating', 'generating');
  $('genProgress').style.display = 'block';
  $('btnGenerate').disabled = true;
  $('btnDryRun').disabled = true;
  $('genEmpty').style.display = 'none';
  $('genResult').style.display = 'none';

  try {
    const body = {
      word_id: wordId,
      root_id: rootId,
      profile_id: profileId,
      spelling: spelling || undefined,
      disamb: disamb || undefined,
      max_tokens: parseInt($('genMaxTokens').value) || 16384,
      dry_run: dryRun,
    };
    const result = await API.post(apiPath('/api/generate'), body);
    displayResult(result, dryRun);
    setStatus('status.ready');
  } catch (e) {
    setStatus('misc.error', 'error');
    $('genEmpty').style.display = 'block';
    $('genEmpty').innerHTML = `<p class="error-msg">${escapeHtml(e.message)}</p>`;
  }
  $('genProgress').style.display = 'none';
  $('btnGenerate').disabled = false;
  $('btnDryRun').disabled = false;
}

function displayResult(result, dryRun) {
  if (dryRun) {
    $('genResult').style.display = 'block';
    $('resultSummary').innerHTML = `<p>Prompt preview (${result.prompt_chars} chars)</p>`;
    $('resultRaw').textContent = result.prompt_preview || '(no preview)';
    return;
  }

  $('genResult').style.display = 'block';
  $('resultSummary').innerHTML = `
    <div class="result-stats">
      <span><strong>${t('result.tokens')}:</strong> ${result.tokens?.total || '-'}</span>
      <span><strong>${t('result.cost')}:</strong> ¥${result.cost != null ? result.cost.toFixed(4) : '-'}</span>
      <span><strong>${t('result.elapsed')}:</strong> ${result.elapsed_s}s</span>
      <span><strong>${t('result.schema_ok')}:</strong> ${result.schema_ok ? '✅' : '❌'}</span>
      <span><strong>${t('result.level')}:</strong> ${escapeHtml(result.word_level || '-')}</span>
      <span><strong>${t('result.cards')}:</strong> ${result.card_count || 0}</span>
    </div>
    ${result.schema_errors?.length ? `<div class="error-msg">${result.schema_errors.join('<br>')}</div>` : ''}
  `;
  $('resultRaw').textContent = JSON.stringify(result.full_result || result, null, 2);

  // Store for copy/download
  $('btnCopyResult').onclick = () => {
    navigator.clipboard.writeText($('resultRaw').textContent);
    $('btnCopyResult').textContent = '✅';
    setTimeout(() => { $('btnCopyResult').textContent = t('result.copy'); }, 2000);
  };
  $('btnDownloadResult').onclick = () => {
    if (result.output_filename) {
      window.open(apiPath('/api/download/') + result.output_filename + '?token=' + AUTH_TOKEN, '_blank');
    }
  };
}

// ── Escape ───────────────────────────────────────────────
function escapeHtml(str) {
  if (!str) return '';
  return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
