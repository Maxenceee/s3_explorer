import './style.css';
import { getIcon } from './icons';
import * as App from '../wailsjs/go/main/App';
import { models, config } from '../wailsjs/go/models';
import { EventsOn } from '../wailsjs/runtime/runtime';

// ============================================================================
// State
// ============================================================================

interface NavHistoryItem {
  bucket: string;
  prefix: string;
}

let storeData: config.StoreData = new config.StoreData();
let currentProfileName: string | null = null;
let currentBucket: string | null = null;
let currentPrefix: string = '';
let navHistory: NavHistoryItem[] = [];
let navIndex: number = -1;

let currentItems: models.Item[] = [];
let filteredItems: models.Item[] = [];
let selectedKeys: Set<string> = new Set();
let lastSelectedIndex: number = -1;

let sortColumn: 'name' | 'date' | 'size' | 'type' = 'name';
let sortAsc: boolean = true;
let searchQuery: string = '';

let activeTasks: models.TaskInfo[] = [];
let lastDropTargetPrefix: string | null = null;
let lastDropTime: number = 0;

// ============================================================================
// DOM Elements
// ============================================================================

const sidebarEl = document.getElementById('sidebar')!;
const inspectorEl = document.getElementById('inspector')!;
const fileListEl = document.getElementById('file-list')!;
const profileListEl = document.getElementById('profile-list')!;
const bucketListEl = document.getElementById('bucket-list')!;
const breadcrumbListEl = document.getElementById('breadcrumb-list')!;
const searchInput = document.getElementById('search-input') as HTMLInputElement;
const btnClearSearch = document.getElementById('btn-clear-search')!;

const connectionDot = document.getElementById('connection-dot')!;
const connectionStatusText = document.getElementById('connection-status-text')!;
const sslBadge = document.getElementById('ssl-badge')!;

const statusItemCount = document.getElementById('status-item-count')!;
const statusSelectionInfo = document.getElementById('status-selection-info')!;
const tasksBadge = document.getElementById('tasks-badge')!;
const tasksPanel = document.getElementById('tasks-panel')!;
const tasksListEl = document.getElementById('tasks-list')!;

const dropOverlay = document.getElementById('drop-overlay')!;
const ctxMenu = document.getElementById('ctx-menu')!;
const toastContainer = document.getElementById('toast-container')!;

// Navigation buttons
const btnToggleSidebar = document.getElementById('btn-toggle-sidebar')!;
const btnToggleInspector = document.getElementById('btn-toggle-inspector')!;
const btnToggleTheme = document.getElementById('btn-toggle-theme')!;
const btnToggleTasks = document.getElementById('btn-toggle-tasks')!;
const btnHistoryBack = document.getElementById('btn-history-back') as HTMLButtonElement;
const btnHistoryForward = document.getElementById('btn-history-forward') as HTMLButtonElement;
const btnHistoryUp = document.getElementById('btn-history-up') as HTMLButtonElement;
const btnRefresh = document.getElementById('btn-refresh')!;
const btnCopyUri = document.getElementById('btn-copy-uri')!;
const btnNewFolder = document.getElementById('btn-new-folder') as HTMLButtonElement;
const btnUpload = document.getElementById('btn-upload') as HTMLButtonElement;
const btnAddProfile = document.getElementById('btn-add-profile')!;
const btnAddBucket = document.getElementById('btn-add-bucket') as HTMLButtonElement;

// Inspector Elements
const inspectorBody = document.getElementById('inspector-body')!;
const btnCloseInspector = document.getElementById('btn-close-inspector')!;

// Resizers
const sidebarResizer = document.getElementById('sidebar-resizer')!;
const inspectorResizer = document.getElementById('inspector-resizer')!;

// Modals
const modalAccount = document.getElementById('modal-account')!;
const modalFolder = document.getElementById('modal-folder')!;
const modalBucket = document.getElementById('modal-bucket')!;
const modalRename = document.getElementById('modal-rename')!;
const modalDelete = document.getElementById('modal-delete')!;
const modalQuicklook = document.getElementById('modal-quicklook')!;

// ============================================================================
// Initialization & Icon Hydration
// ============================================================================

function hydrateIcons(root: HTMLElement = document.body) {
  root.querySelectorAll<HTMLElement>('[data-icon]').forEach(el => {
    const iconName = el.getAttribute('data-icon');
    if (iconName) {
      el.innerHTML = getIcon(iconName);
    }
  });
}

async function init() {
  hydrateIcons();
  setupEventListeners();
  setupKeyboardShortcuts();
  setupResizers();
  setupColumnResizers();
  setupDragAndDrop();

  try {
    storeData = await App.GetStoreData();
    applyUIState(storeData.ui);
    renderProfiles();

    if (storeData.last_profile && storeData.profiles[storeData.last_profile]) {
      await switchProfile(storeData.last_profile);
    }
  } catch (err: any) {
    showToast(`Erreur d'initialisation: ${err}`, 'error');
  }

  // Listen to background task updates from Go
  EventsOn('tasks:update', (tasks: models.TaskInfo[]) => {
    const prevRunning = (activeTasks || []).filter(t => t.status === 'running');
    updateTasks(tasks);
    const nowRunning = (tasks || []).filter(t => t.status === 'running');
    // Si un ou plusieurs transferts viennent de se terminer, rafraîchir l'affichage du dossier courant
    if (prevRunning.length > 0 && nowRunning.length === 0 && currentBucket) {
      refreshCurrentView();
    }
  });

  EventsOn('tasks:toast', (data: { message: string; level: string }) => {
    showToast(data.message, data.level as any);
  });

  EventsOn('app:filedrop', (data: any) => {
    let paths: string[] = [];
    let x = -1;
    let y = -1;

    if (Array.isArray(data)) {
      paths = data;
    } else if (data && Array.isArray(data.paths)) {
      paths = data.paths;
      x = data.x ?? -1;
      y = data.y ?? -1;
    }

    if (paths.length === 0) return;

    if (!currentBucket) {
      showToast("Veuillez d'abord sélectionner un bucket pour importer des fichiers", 'warning');
      return;
    }

    // Détection du dossier cible :
    // 1. Priorité au dossier identifié par le drag/drop DOM
    let targetPrefix = currentPrefix;
    if (lastDropTargetPrefix && (Date.now() - lastDropTime < 2500)) {
      targetPrefix = lastDropTargetPrefix;
      lastDropTargetPrefix = null;
    } else if (x >= 0 && y >= 0) {
      // 2. Coordonnées de drop fournies par Wails
      const el = document.elementFromPoint(x, y);
      const row = el?.closest('.file-row.is-folder') as HTMLElement | null;
      if (row && row.dataset.key) {
        targetPrefix = row.dataset.key;
      }
    }

    handleUploadPathsTo(paths, targetPrefix);
  });
}

// ============================================================================
// UI State & Theme
// ============================================================================

function applyUIState(ui?: config.UIState) {
  if (!ui) return;

  if (ui.sidebar === false) {
    sidebarEl.classList.add('collapsed');
  } else {
    sidebarEl.classList.remove('collapsed');
  }
  if (ui.sidebar_w && ui.sidebar_w >= 160) {
    sidebarEl.style.width = `${ui.sidebar_w}px`;
  }

  if (ui.inspector === true) {
    inspectorEl.classList.remove('collapsed');
  } else {
    inspectorEl.classList.add('collapsed');
  }
  if (ui.inspector_w && ui.inspector_w >= 200) {
    inspectorEl.style.width = `${ui.inspector_w}px`;
  }

  updatePanelVisibility();
  applyStoredColumnWidths();
  setTheme(ui.theme || 'system');
}

function syncHeaderScroll() {
  const fileTableHeader = document.getElementById('file-table-header');
  if (fileTableHeader && fileListEl) {
    fileTableHeader.style.transform = `translateX(-${fileListEl.scrollLeft}px)`;
  }
}

function updatePanelVisibility() {
  const isSidebarCollapsed = sidebarEl.classList.contains('collapsed');
  const isInspectorCollapsed = inspectorEl.classList.contains('collapsed');
  sidebarResizer.classList.toggle('hidden', isSidebarCollapsed);
  inspectorResizer.classList.toggle('hidden', isInspectorCollapsed);
  btnToggleSidebar.classList.toggle('active', !isSidebarCollapsed);
  btnToggleInspector.classList.toggle('active', !isInspectorCollapsed);
  syncHeaderScroll();
}

function setTheme(theme: string) {
  document.body.classList.remove('theme-light', 'theme-dark', 'theme-system');
  const themeIcon = document.getElementById('theme-icon');

  if (theme === 'dark') {
    document.body.classList.add('theme-dark');
    if (themeIcon) themeIcon.setAttribute('data-icon', 'sun');
  } else if (theme === 'light') {
    document.body.classList.add('theme-light');
    if (themeIcon) themeIcon.setAttribute('data-icon', 'moon');
  } else {
    document.body.classList.add('theme-system');
    const isDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    if (themeIcon) themeIcon.setAttribute('data-icon', isDark ? 'sun' : 'moon');
  }
  hydrateIcons();
}

function toggleTheme() {
  const currentTheme = storeData.ui?.theme || 'system';
  let nextTheme = 'dark';
  if (currentTheme === 'dark') {
    nextTheme = 'light';
  } else if (currentTheme === 'light') {
    nextTheme = 'dark';
  } else {
    // If system, switch to opposite of system
    const isDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    nextTheme = isDark ? 'light' : 'dark';
  }

  setTheme(nextTheme);
  if (!storeData.ui) storeData.ui = new config.UIState();
  storeData.ui.theme = nextTheme;
  App.SaveUIState(storeData.ui).catch(console.error);
}

// ============================================================================
// Profiles & Buckets
// ============================================================================

function renderProfiles() {
  profileListEl.innerHTML = '';
  const profiles = storeData.profiles || {};
  const names = Object.keys(profiles).sort();

  if (names.length === 0) {
    profileListEl.innerHTML = '<div class="sidebar-item" style="color:var(--text-muted); cursor:default;">Aucun compte</div>';
    return;
  }

  names.forEach(name => {
    const item = document.createElement('div');
    item.className = `sidebar-item ${name === currentProfileName ? 'active' : ''}`;
    item.innerHTML = `
      <span class="icon" data-icon="server"></span>
      <span class="item-label">${escapeHtml(name)}</span>
    `;
    item.addEventListener('click', () => switchProfile(name));
    item.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      showProfileContextMenu(e.clientX, e.clientY, name);
    });
    profileListEl.appendChild(item);
  });

  hydrateIcons(profileListEl);
}

async function switchProfile(name: string) {
  try {
    currentProfileName = name;
    renderProfiles();

    connectionDot.className = 'dot dot-disconnected';
    connectionStatusText.textContent = `Connexion à ${name}...`;

    await App.SelectProfile(name);

    const profile = storeData.profiles[name];
    if (profile && profile.verify_ssl === false) {
      sslBadge.classList.remove('hidden');
    } else {
      sslBadge.classList.add('hidden');
    }

    // Load buckets
    await loadBuckets(profile?.last_bucket);

    connectionDot.className = 'dot dot-connected';
    connectionStatusText.textContent = name;
    btnAddBucket.disabled = false;
  } catch (err: any) {
    connectionDot.className = 'dot dot-error';
    connectionStatusText.textContent = `Erreur: ${err}`;
    showToast(`Échec de connexion (${name}): ${err}`, 'error');
  }
}

async function loadBuckets(selectBucketName?: string) {
  bucketListEl.innerHTML = '<div class="sidebar-item" style="color:var(--text-muted); cursor:default;"><span class="icon spin" data-icon="spinner"></span> Chargement...</div>';
  hydrateIcons(bucketListEl);

  try {
    const buckets = await App.ListBuckets();
    bucketListEl.innerHTML = '';

    if (!buckets || buckets.length === 0) {
      bucketListEl.innerHTML = '<div class="sidebar-item" style="color:var(--text-muted); cursor:default;">Aucun bucket</div>';
      if (selectBucketName) {
        navigateTo(selectBucketName, '');
      }
      return;
    }

    buckets.forEach(b => {
      const item = document.createElement('div');
      item.className = `sidebar-item ${b.name === currentBucket ? 'active' : ''}`;
      item.innerHTML = `
        <span class="icon" data-icon="bucket"></span>
        <span class="item-label" title="${escapeHtml(b.name)}">${escapeHtml(b.name)}</span>
      `;
      item.addEventListener('click', () => navigateTo(b.name, ''));
      item.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        showBucketContextMenu(e.clientX, e.clientY, b.name);
      });
      bucketListEl.appendChild(item);
    });

    hydrateIcons(bucketListEl);

    if (selectBucketName && buckets.some(b => b.name === selectBucketName)) {
      navigateTo(selectBucketName, '');
    } else if (selectBucketName) {
      navigateTo(selectBucketName, '');
    }
  } catch (err: any) {
    bucketListEl.innerHTML = `<div class="sidebar-item" style="color:var(--danger-color); cursor:default;">Erreur de chargement</div>`;
    showToast(`Erreur chargement buckets: ${err}`, 'error');
    throw err;
  }
}

// ============================================================================
// Navigation & File Listing
// ============================================================================

async function navigateTo(bucket: string, prefix: string, addToHistory: boolean = true) {
  currentBucket = bucket;
  currentPrefix = prefix;

  // Enable/disable toolbar buttons
  btnNewFolder.disabled = !currentBucket;
  btnUpload.disabled = !currentBucket;

  // Update bucket active state in sidebar
  bucketListEl.querySelectorAll('.sidebar-item').forEach(el => {
    const label = el.querySelector('.item-label')?.textContent;
    if (label === bucket) {
      el.classList.add('active');
    } else {
      el.classList.remove('active');
    }
  });

  // History tracking
  if (addToHistory) {
    if (navIndex < navHistory.length - 1) {
      navHistory = navHistory.slice(0, navIndex + 1);
    }
    navHistory.push({ bucket, prefix });
    navIndex = navHistory.length - 1;
  }

  updateNavButtons();
  updateBreadcrumb();

  // Clear selections & search
  selectedKeys.clear();
  lastSelectedIndex = -1;
  updateSelectionUI();
  updateInspector();

  // Load items
  await refreshCurrentView();
}

function updateNavButtons() {
  btnHistoryBack.disabled = navIndex <= 0;
  btnHistoryForward.disabled = navIndex >= navHistory.length - 1;
  btnHistoryUp.disabled = !currentBucket || currentPrefix === '';
}

function updateBreadcrumb() {
  breadcrumbListEl.innerHTML = '';

  const rootItem = document.createElement('span');
  rootItem.className = `breadcrumb-item root ${!currentBucket ? 'active' : ''}`;
  rootItem.textContent = 's3://';
  rootItem.title = 'Racine S3';
  rootItem.addEventListener('click', () => {
    if (currentBucket) {
      navigateTo(currentBucket, '');
    }
  });
  breadcrumbListEl.appendChild(rootItem);

  if (!currentBucket) return;

  const sep1 = document.createElement('span');
  sep1.className = 'breadcrumb-sep';
  sep1.textContent = '›';
  breadcrumbListEl.appendChild(sep1);

  const bucketItem = document.createElement('span');
  bucketItem.className = `breadcrumb-item ${currentPrefix === '' ? 'active' : ''}`;
  bucketItem.textContent = currentBucket;
  bucketItem.title = `Bucket: ${currentBucket}`;
  bucketItem.addEventListener('click', () => navigateTo(currentBucket!, ''));
  breadcrumbListEl.appendChild(bucketItem);

  if (currentPrefix !== '') {
    const parts = currentPrefix.replace(/\/$/, '').split('/');
    let cumulative = '';
    parts.forEach((part, idx) => {
      cumulative += part + '/';
      const thisPrefix = cumulative;
      const isLast = idx === parts.length - 1;

      const sep = document.createElement('span');
      sep.className = 'breadcrumb-sep';
      sep.textContent = '›';
      breadcrumbListEl.appendChild(sep);

      const partItem = document.createElement('span');
      partItem.className = `breadcrumb-item ${isLast ? 'active' : ''}`;
      partItem.textContent = part;
      partItem.title = `Dossier: ${part}`;
      if (!isLast) {
        partItem.addEventListener('click', () => navigateTo(currentBucket!, thisPrefix));
      }
      breadcrumbListEl.appendChild(partItem);
    });
  }

  // Auto-scroll breadcrumb to right
  breadcrumbListEl.scrollLeft = breadcrumbListEl.scrollWidth;
}

async function refreshCurrentView() {
  if (!currentBucket) {
    fileListEl.innerHTML = `
      <div class="empty-state">
        <span class="icon empty-icon" data-icon="server"></span>
        <p>Sélectionnez un bucket dans la barre latérale pour commencer</p>
      </div>`;
    hydrateIcons(fileListEl);
    statusItemCount.textContent = '0 élément';
    return;
  }

  fileListEl.innerHTML = `
    <div class="empty-state">
      <span class="icon empty-icon spin" data-icon="spinner"></span>
      <p>Chargement des fichiers...</p>
    </div>`;
  hydrateIcons(fileListEl);

  try {
    const res = await App.ListObjects(currentBucket, currentPrefix);
    currentItems = Array.isArray(res) ? res : [];
    applyFilterAndSort();
  } catch (err: any) {
    fileListEl.innerHTML = `
      <div class="empty-state">
        <span class="icon empty-icon" data-icon="alert"></span>
        <p style="color:var(--danger-color)">Erreur: ${escapeHtml(String(err))}</p>
      </div>`;
    hydrateIcons(fileListEl);
    showToast(`Erreur chargement: ${err}`, 'error');
  }
}

// ============================================================================
// Natural Sorting & Filtering
// ============================================================================

function isFolder(item?: models.Item | null): boolean {
  if (!item) return false;
  return item.type === 'folder' || item.type === 'directory';
}

function parseDateMs(item: models.Item): number {
  const anyItem = item as any;
  if (typeof anyItem.timestamp === 'number') return anyItem.timestamp;
  if (anyItem.modified) {
    const t = Date.parse(anyItem.modified);
    if (!isNaN(t)) return t;
  }
  const s = item.date_str || '';
  const m = s.match(/^(\d{2})\/(\d{2})\/(\d{4})(?:\s+(\d{2}):(\d{2}))?/);
  if (m) {
    return new Date(+m[3], +m[2] - 1, +m[1], +(m[4] || 0), +(m[5] || 0)).getTime();
  }
  return 0;
}

function applyFilterAndSort() {
  let list = Array.isArray(currentItems) ? [...currentItems] : [];

  if (searchQuery.trim() !== '') {
    const q = searchQuery.toLowerCase().trim();
    list = list.filter(item => item.name.toLowerCase().includes(q));
  }

  // Natural sort: directories always first
  list.sort((a, b) => {
    const isDirA = isFolder(a);
    const isDirB = isFolder(b);

    if (isDirA && !isDirB) return -1;
    if (!isDirA && isDirB) return 1;

    let comp = 0;
    if (sortColumn === 'name') {
      comp = a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
    } else if (sortColumn === 'date') {
      comp = parseDateMs(a) - parseDateMs(b);
    } else if (sortColumn === 'size') {
      comp = a.size - b.size;
    } else if (sortColumn === 'type') {
      comp = (a.ext || '').localeCompare(b.ext || '');
    }

    return sortAsc ? comp : -comp;
  });

  filteredItems = list;
  renderFileList();
}

function renderFileList() {
  fileListEl.innerHTML = '';

  if (filteredItems.length === 0) {
    fileListEl.innerHTML = `
      <div class="empty-state">
        <span class="icon empty-icon" data-icon="folder"></span>
        <p>${searchQuery ? 'Aucun fichier correspondant' : 'Dossier vide'}</p>
      </div>`;
    hydrateIcons(fileListEl);
    statusItemCount.textContent = '0 élément';
    return;
  }

  filteredItems.forEach((item, index) => {
    const row = document.createElement('div');
    const isDir = isFolder(item);
    row.className = `file-row ${selectedKeys.has(item.key) ? 'selected' : ''} ${isDir ? 'is-folder' : ''}`;
    row.dataset.key = item.key;
    row.dataset.index = String(index);

    const sizeDisplay = isDir ? '--' : formatSize(item.size);
    const dateDisplay = item.date_str || '--';
    const typeDisplay = isDir ? 'Dossier' : (item.ext ? item.ext.toUpperCase() : 'Fichier');

    row.innerHTML = `
      <div class="file-col-name" title="${escapeHtml(item.name)}">
        <span class="icon" data-icon="${item.icon}"></span>
        <span>${escapeHtml(item.name)}</span>
      </div>
      <div class="file-col-date">${escapeHtml(dateDisplay)}</div>
      <div class="file-col-size">${escapeHtml(sizeDisplay)}</div>
      <div class="file-col-type">${escapeHtml(typeDisplay)}</div>
    `;

    // Click selection handling
    row.addEventListener('click', (e) => handleRowClick(e, item, index));
    row.addEventListener('dblclick', () => handleRowDblClick(item));
    row.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!selectedKeys.has(item.key)) {
        selectedKeys.clear();
        selectedKeys.add(item.key);
        lastSelectedIndex = index;
        updateSelectionUI();
        updateInspector();
      }
      showFileContextMenu(e.clientX, e.clientY);
    });

    fileListEl.appendChild(row);
  });

  hydrateIcons(fileListEl);
  statusItemCount.textContent = `${filteredItems.length} élément${filteredItems.length > 1 ? 's' : ''}`;
}

// ============================================================================
// Selection Handling
// ============================================================================

function handleRowClick(e: MouseEvent, item: models.Item, index: number) {
  fileListEl.focus({ preventScroll: true });

  if (e.metaKey || e.ctrlKey) {
    // Multi-select toggle
    if (selectedKeys.has(item.key)) {
      selectedKeys.delete(item.key);
    } else {
      selectedKeys.add(item.key);
    }
    lastSelectedIndex = index;
  } else if (e.shiftKey && lastSelectedIndex >= 0) {
    // Range select
    selectedKeys.clear();
    const start = Math.min(lastSelectedIndex, index);
    const end = Math.max(lastSelectedIndex, index);
    for (let i = start; i <= end; i++) {
      if (filteredItems[i]) selectedKeys.add(filteredItems[i].key);
    }
  } else {
    // Single select
    selectedKeys.clear();
    selectedKeys.add(item.key);
    lastSelectedIndex = index;
  }

  updateSelectionUI();
  updateInspector();
}

function handleRowDblClick(item: models.Item) {
  if (isFolder(item)) {
    navigateTo(currentBucket!, item.key);
  } else {
    openItemPreview(item);
  }
}

function updateSelectionUI() {
  fileListEl.querySelectorAll('.file-row').forEach((el) => {
    const key = (el as HTMLElement).dataset.key;
    if (key && selectedKeys.has(key)) {
      el.classList.add('selected');
    } else {
      el.classList.remove('selected');
    }
  });

  const count = selectedKeys.size;
  if (count === 0) {
    statusSelectionInfo.textContent = '';
  } else if (count === 1) {
    const item = getSingleSelectedItem();
    if (item && !isFolder(item)) {
      statusSelectionInfo.textContent = `1 sélectionné (${formatSize(item.size)})`;
    } else {
      statusSelectionInfo.textContent = '1 sélectionné';
    }
  } else {
    let totalSize = 0;
    let fileCount = 0;
    getSelectedItems().forEach(it => {
      if (!isFolder(it)) {
        totalSize += it.size;
        fileCount++;
      }
    });
    statusSelectionInfo.textContent = `${count} sélectionnés (${fileCount} fichier${fileCount > 1 ? 's' : ''}, ${formatSize(totalSize)})`;
  }
}

function getSelectedItems(): models.Item[] {
  return filteredItems.filter(i => selectedKeys.has(i.key));
}

function getSingleSelectedItem(): models.Item | null {
  const items = getSelectedItems();
  return items.length === 1 ? items[0] : null;
}

// ============================================================================
// Inspector Panel
// ============================================================================

async function updateInspector() {
  const item = getSingleSelectedItem();

  if (!item) {
    const selCount = selectedKeys.size;
    if (selCount > 1) {
      inspectorBody.innerHTML = `
        <div class="inspector-empty">
          <span class="icon" data-icon="copy"></span>
          <p>${selCount} éléments sélectionnés</p>
        </div>`;
    } else {
      inspectorBody.innerHTML = `
        <div class="inspector-empty">
          <span class="icon" data-icon="eye"></span>
          <p>Aucun élément sélectionné</p>
        </div>`;
    }
    hydrateIcons(inspectorBody);
    return;
  }

  // Populate preview skeleton
  inspectorBody.innerHTML = `
    <div class="inspector-preview-box" id="inspector-preview-container">
      <span class="icon spin" data-icon="spinner"></span>
    </div>

    <div class="inspector-meta">
      <div class="meta-row">
        <span class="meta-label">Nom</span>
        <span class="meta-val">${escapeHtml(item.name)}</span>
      </div>
      <div class="meta-row">
        <span class="meta-label">Type</span>
        <span class="meta-val">${isFolder(item) ? 'Dossier' : (item.ext ? item.ext.toUpperCase() : 'Fichier')}</span>
      </div>
      <div class="meta-row">
        <span class="meta-label">Taille</span>
        <span class="meta-val" id="inspector-size-val">
          ${isFolder(item) ? '<button class="btn btn-secondary btn-sm" id="btn-calc-size">Calculer</button>' : formatSize(item.size)}
        </span>
      </div>
      <div class="meta-row">
        <span class="meta-label">Modifié le</span>
        <span class="meta-val code">${item.date_str || '--'}</span>
      </div>
      <div class="meta-row">
        <span class="meta-label">Chemin S3</span>
        <span class="meta-val code" title="s3://${currentBucket}/${item.key}">s3://${currentBucket}/${item.key}</span>
      </div>
    </div>

    <div class="inspector-actions">
      <button class="btn btn-secondary btn-block" id="btn-inspector-quicklook">
        <span class="icon" data-icon="eye"></span> Coup d'œil (Espace)
      </button>
      ${!isFolder(item) ? `
        <button class="btn btn-secondary btn-block" id="btn-inspector-share">
          <span class="icon" data-icon="link"></span> Copier lien présigné (7j)
        </button>
        <button class="btn btn-secondary btn-block" id="btn-inspector-download">
          <span class="icon" data-icon="download"></span> Télécharger...
        </button>
        <button class="btn btn-secondary btn-block" id="btn-inspector-open">
          <span class="icon" data-icon="open"></span> Ouvrir en local (temp)
        </button>
      ` : ''}
      <button class="btn btn-secondary btn-block" id="btn-inspector-rename">
        <span class="icon" data-icon="pencil"></span> Renommer...
      </button>
      <button class="btn btn-danger btn-block" id="btn-inspector-delete">
        <span class="icon" data-icon="trash"></span> Supprimer
      </button>
    </div>
  `;

  hydrateIcons(inspectorBody);

  // Bind inspector action buttons
  document.getElementById('btn-inspector-quicklook')?.addEventListener('click', () => openQuickLook(item));
  document.getElementById('btn-inspector-share')?.addEventListener('click', () => copyPresignedURL(item.key));
  document.getElementById('btn-inspector-download')?.addEventListener('click', () => triggerDownload([item]));
  document.getElementById('btn-inspector-open')?.addEventListener('click', () => openTempFile(item));
  document.getElementById('btn-inspector-rename')?.addEventListener('click', () => triggerRename(item));
  document.getElementById('btn-inspector-delete')?.addEventListener('click', () => triggerDelete([item]));

  const btnCalc = document.getElementById('btn-calc-size');
  if (btnCalc && isFolder(item)) {
    btnCalc.addEventListener('click', async () => {
      btnCalc.innerHTML = '<span class="icon spin" data-icon="spinner"></span>';
      hydrateIcons(btnCalc);
      try {
        const stats = await App.CalculateFolderSize(currentBucket!, item.key);
        const sizeVal = document.getElementById('inspector-size-val');
        if (sizeVal) {
          sizeVal.textContent = `${formatSize(stats.total_size)} (${stats.file_count} objets)`;
        }
      } catch (err: any) {
        showToast(`Erreur calcul: ${err}`, 'error');
      }
    });
  }

  // Load thumbnail preview
  loadInspectorThumbnail(item);
}

async function loadInspectorThumbnail(item: models.Item) {
  const container = document.getElementById('inspector-preview-container');
  if (!container) return;

  if (isFolder(item)) {
    container.innerHTML = `<span class="icon" style="transform:scale(2.5)" data-icon="folder"></span>`;
    hydrateIcons(container);
    return;
  }

  try {
    const preview = await App.GetPreview(currentBucket!, item);
    if (preview.kind === 'image' && (preview.url || preview.data_url)) {
      container.innerHTML = `<img src="${preview.url || preview.data_url}" class="inspector-preview-img" alt="${escapeHtml(item.name)}" />`;
    } else if (preview.kind === 'video' && preview.url) {
      container.innerHTML = `
        <video src="${preview.url}" controls preload="metadata" playsinline class="inspector-preview-video">
          Votre navigateur ne prend pas en charge la lecture vidéo.
        </video>`;
    } else if (preview.kind === 'audio' && preview.url) {
      container.innerHTML = `
        <div class="inspector-preview-audio-wrapper">
          <span class="icon" style="transform:scale(2.0); margin-bottom:8px;" data-icon="music"></span>
          <audio src="${preview.url}" controls preload="metadata" class="inspector-preview-audio"></audio>
        </div>`;
      hydrateIcons(container);
    } else if (preview.kind === 'pdf' && preview.url) {
      container.innerHTML = `
        <div class="inspector-preview-pdf-wrapper">
          <span class="icon" style="transform:scale(2.2); color:var(--danger-color); margin-bottom:6px;" data-icon="file_pdf"></span>
          <span class="inspector-preview-pdf-label">${escapeHtml(item.name)}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-inspector-pdf-quicklook" style="margin-top:8px;">
            <span class="icon" data-icon="eye"></span> Aperçu complet
          </button>
        </div>`;
      hydrateIcons(container);
      document.getElementById('btn-inspector-pdf-quicklook')?.addEventListener('click', () => openQuickLook(item));
    } else if (preview.kind === 'text' && preview.text) {
      container.innerHTML = `<pre class="inspector-preview-text">${escapeHtml(preview.text.slice(0, 500))}</pre>`;
    } else {
      container.innerHTML = `<span class="icon" style="transform:scale(2.5)" data-icon="${item.icon}"></span>`;
      hydrateIcons(container);
    }
  } catch (err) {
    container.innerHTML = `<span class="icon" style="transform:scale(2.5)" data-icon="${item.icon}"></span>`;
    hydrateIcons(container);
  }
}

// ============================================================================
// Quick Look (Spacebar Modal)
// ============================================================================

function closeQuickLook() {
  const bodyEl = document.getElementById('quicklook-content');
  if (bodyEl) {
    // Mettre en pause et détacher toute vidéo ou audio en cours de lecture
    bodyEl.querySelectorAll('video, audio').forEach(media => {
      try {
        const el = media as HTMLMediaElement;
        el.pause();
        el.removeAttribute('src');
        el.load();
      } catch (_) {}
    });
    bodyEl.innerHTML = '';
  }
  modalQuicklook.classList.add('hidden');
}

async function openQuickLook(item?: models.Item) {
  const target = item || getSingleSelectedItem();
  if (!target) return;

  const titleEl = document.getElementById('quicklook-title')!;
  const bodyEl = document.getElementById('quicklook-content')!;

  titleEl.textContent = target.name;

  if (isFolder(target)) {
    bodyEl.innerHTML = `
      <div class="empty-state">
        <span class="icon empty-icon" data-icon="folder" style="transform:scale(2.5)"></span>
        <p style="margin-top:16px;font-weight:600;font-size:15px;">Dossier : ${escapeHtml(target.name)}</p>
        <p style="font-size:12px;color:var(--text-muted);margin-top:6px;">s3://${currentBucket}/${target.key}</p>
      </div>`;
    hydrateIcons(bodyEl);
    modalQuicklook.classList.remove('hidden');
    return;
  }

  bodyEl.innerHTML = `<div class="empty-state"><span class="icon empty-icon spin" data-icon="spinner"></span><p>Chargement de l'aperçu...</p></div>`;
  hydrateIcons(bodyEl);
  modalQuicklook.classList.remove('hidden');

  try {
    const preview = await App.GetPreview(currentBucket!, target);
    if (preview.kind === 'image' && (preview.url || preview.data_url)) {
      bodyEl.innerHTML = `<img src="${preview.url || preview.data_url}" alt="${escapeHtml(target.name)}" />`;
    } else if (preview.kind === 'video' && preview.url) {
      bodyEl.innerHTML = `
        <video controls autoplay playsinline class="quicklook-video" src="${preview.url}">
          Votre navigateur ne prend pas en charge la lecture de cette vidéo.
        </video>`;
      const videoEl = bodyEl.querySelector('video');
      videoEl?.addEventListener('error', () => {
        bodyEl.innerHTML = `
          <div class="empty-state">
            <span class="icon empty-icon" data-icon="file_video"></span>
            <p>Ce format vidéo ne peut pas être lu directement dans l'aperçu.</p>
            <p style="font-size:11px;color:var(--text-muted);margin-bottom:12px;">${formatSize(target.size)}</p>
            <button class="btn btn-primary btn-sm" id="btn-quicklook-open-temp">
              <span class="icon" data-icon="external"></span> Ouvrir avec le lecteur par défaut
            </button>
          </div>`;
        hydrateIcons(bodyEl);
        document.getElementById('btn-quicklook-open-temp')?.addEventListener('click', () => openTempFile(target));
      });
    } else if (preview.kind === 'audio' && preview.url) {
      bodyEl.innerHTML = `
        <div class="quicklook-audio-wrapper">
          <span class="icon" style="transform:scale(3); margin-bottom:24px;" data-icon="music"></span>
          <p style="font-size:16px; font-weight:600; margin-bottom:16px;">${escapeHtml(target.name)}</p>
          <audio controls autoplay class="quicklook-audio" src="${preview.url}"></audio>
        </div>`;
      hydrateIcons(bodyEl);
    } else if (preview.kind === 'pdf' && preview.url) {
      bodyEl.innerHTML = `
        <iframe src="${preview.url}" class="quicklook-pdf-frame" title="${escapeHtml(target.name)}"></iframe>`;
    } else if (preview.kind === 'text' && preview.text !== undefined) {
      bodyEl.innerHTML = `<pre>${escapeHtml(preview.text)}</pre>`;
    } else {
      bodyEl.innerHTML = `
        <div class="empty-state">
          <span class="icon empty-icon" data-icon="${target.icon}"></span>
          <p>${escapeHtml(preview.message || 'Aperçu non disponible pour ce type de fichier')}</p>
          <p style="font-size:11px;color:var(--text-muted);margin-bottom:12px;">${formatSize(target.size)}</p>
          <button class="btn btn-secondary btn-sm" id="btn-quicklook-open-temp">
            <span class="icon" data-icon="external"></span> Ouvrir avec l'application par défaut
          </button>
        </div>`;
      hydrateIcons(bodyEl);
      document.getElementById('btn-quicklook-open-temp')?.addEventListener('click', () => openTempFile(target));
    }
  } catch (err: any) {
    bodyEl.innerHTML = `<div class="empty-state"><p style="color:var(--danger-color)">Erreur: ${escapeHtml(String(err))}</p></div>`;
  }
}

function openItemPreview(item: models.Item) {
  openQuickLook(item);
}

async function openTempFile(item: models.Item) {
  try {
    showToast(`Téléchargement et ouverture de ${item.name}...`, 'info');
    await App.OpenTemp(currentBucket!, item);
  } catch (err: any) {
    showToast(`Erreur ouverture locale: ${err}`, 'error');
  }
}

async function copyPresignedURL(key: string) {
  try {
    const url = await App.GetPresignedURL(currentBucket!, key);
    await navigator.clipboard.writeText(url);
    showToast('Lien présigné (valable 7 jours) copié dans le presse-papiers !', 'success');
  } catch (err: any) {
    showToast(`Erreur génération de lien: ${err}`, 'error');
  }
}

// ============================================================================
// Actions: Upload, Download, Delete, Rename, Folder, Bucket
// ============================================================================

async function triggerUploadFiles() {
  if (!currentBucket) return;
  try {
    const paths = await App.SelectFilesDialog();
    if (paths && paths.length > 0) {
      handleUploadPaths(paths);
    }
  } catch (err: any) {
    showToast(`Erreur sélection fichiers: ${err}`, 'error');
  }
}

async function triggerUploadFolder() {
  if (!currentBucket) return;
  try {
    const folderPath = await App.SelectFolderDialog();
    if (folderPath) {
      handleUploadPaths([folderPath]);
    }
  } catch (err: any) {
    showToast(`Erreur sélection dossier: ${err}`, 'error');
  }
}

async function handleUploadPathsTo(paths: string[], targetPrefix: string) {
  if (!currentBucket || paths.length === 0) return;
  try {
    const isCurrent = targetPrefix === currentPrefix;
    const destName = isCurrent
      ? (currentPrefix ? `« ${currentPrefix.replace(/\/$/, '').split('/').pop()} »` : 'la racine')
      : `« ${targetPrefix.replace(/\/$/, '').split('/').pop()} »`;
    showToast(`Ajout de ${paths.length} élément(s) à destination de ${destName}...`, 'info');
    await App.UploadPaths(currentBucket, targetPrefix, paths);
    openTasksPanel();
  } catch (err: any) {
    showToast(`Erreur envoi: ${err}`, 'error');
  }
}

async function handleUploadPaths(paths: string[]) {
  return handleUploadPathsTo(paths, currentPrefix);
}

async function triggerDownload(items?: models.Item[]) {
  const toDownload = items || getSelectedItems();
  if (toDownload.length === 0 || !currentBucket) return;

  try {
    const destDir = await App.SelectDestinationDialog();
    if (!destDir) return;

    showToast(`Téléchargement de ${toDownload.length} élément(s) vers ${destDir}...`, 'info');
    await App.DownloadItems(currentBucket, toDownload, destDir);
    openTasksPanel();
  } catch (err: any) {
    showToast(`Erreur téléchargement: ${err}`, 'error');
  }
}

function triggerDelete(items?: models.Item[]) {
  const toDelete = items || getSelectedItems();
  if (toDelete.length === 0 || !currentBucket) return;

  const promptText = document.getElementById('delete-prompt-text')!;
  if (toDelete.length === 1) {
    promptText.textContent = `Êtes-vous sûr de vouloir supprimer "${toDelete[0].name}" ?`;
  } else {
    promptText.textContent = `Êtes-vous sûr de vouloir supprimer ces ${toDelete.length} éléments ?`;
  }

  modalDelete.classList.remove('hidden');

  const btnConfirm = document.getElementById('btn-confirm-delete')!;
  const onConfirm = async () => {
    btnConfirm.removeEventListener('click', onConfirm);
    modalDelete.classList.add('hidden');
    try {
      showToast(`Suppression en cours...`, 'info');
      await App.DeleteItems(currentBucket!, toDelete);
      showToast('Élément(s) supprimé(s) avec succès', 'success');
      await refreshCurrentView();
    } catch (err: any) {
      showToast(`Erreur suppression: ${err}`, 'error');
    }
  };
  btnConfirm.addEventListener('click', onConfirm);
}

function triggerRename(item?: models.Item) {
  const target = item || getSingleSelectedItem();
  if (!target || !currentBucket) return;

  const input = document.getElementById('rename-input') as HTMLInputElement;
  input.value = target.name;
  modalRename.classList.remove('hidden');
  input.focus();
  input.select();

  const btnConfirm = document.getElementById('btn-confirm-rename')!;
  let submitted = false;

  const cleanup = () => {
    btnConfirm.removeEventListener('click', onConfirm);
    input.removeEventListener('keydown', onKeyDown);
  };

  const onConfirm = async () => {
    if (submitted) return;
    submitted = true;
    cleanup();

    const cleanName = input.value.trim().replace(/^\/+|\/+$/g, '');
    modalRename.classList.add('hidden');

    if (!cleanName || cleanName === target.name) return;

    if (cleanName.includes('/')) {
      showToast("Le nom ne peut pas contenir '/'", 'error');
      return;
    }

    try {
      showToast(`Renommage de « ${target.name} »…`, 'info');
      await App.RenameObject(currentBucket!, target.key, cleanName);
      showToast('Élément renommé avec succès', 'success');
      await refreshCurrentView();
    } catch (err: any) {
      showToast(`Erreur renommage: ${err}`, 'error');
    }
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      onConfirm();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cleanup();
      modalRename.classList.add('hidden');
    }
  };

  btnConfirm.addEventListener('click', onConfirm);
  input.addEventListener('keydown', onKeyDown);
}

function openNewFolderModal() {
  if (!currentBucket) return;
  const input = document.getElementById('folder-name') as HTMLInputElement;
  input.value = '';
  modalFolder.classList.remove('hidden');
  input.focus();

  const btnConfirm = document.getElementById('btn-confirm-new-folder')!;
  let submitted = false;

  const cleanup = () => {
    btnConfirm.removeEventListener('click', onConfirm);
    input.removeEventListener('keydown', onKeyDown);
  };

  const onConfirm = async () => {
    if (submitted) return;
    submitted = true;
    cleanup();

    const name = input.value.trim();
    modalFolder.classList.add('hidden');

    if (!name) return;

    try {
      await App.CreateFolder(currentBucket!, currentPrefix, name);
      showToast(`Dossier "${name}" créé`, 'success');
      await refreshCurrentView();
    } catch (err: any) {
      showToast(`Erreur création dossier: ${err}`, 'error');
    }
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      onConfirm();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cleanup();
      modalFolder.classList.add('hidden');
    }
  };

  btnConfirm.addEventListener('click', onConfirm);
  input.addEventListener('keydown', onKeyDown);
}

function openNewBucketModal() {
  const input = document.getElementById('bucket-name') as HTMLInputElement;
  input.value = '';
  modalBucket.classList.remove('hidden');
  input.focus();

  const btnConfirm = document.getElementById('btn-confirm-new-bucket')!;
  const onConfirm = async () => {
    btnConfirm.removeEventListener('click', onConfirm);
    const name = input.value.trim().toLowerCase();
    modalBucket.classList.add('hidden');

    if (!name) return;

    try {
      await App.CreateBucket(name);
      showToast(`Bucket "${name}" créé`, 'success');
      await loadBuckets(name);
    } catch (err: any) {
      showToast(`Erreur création bucket: ${err}`, 'error');
    }
  };
  btnConfirm.addEventListener('click', onConfirm);
}

// ============================================================================
// Account / Profile Modal
// ============================================================================

function openAccountModal(profileName?: string) {
  const isEdit = Boolean(profileName && storeData.profiles[profileName]);
  const titleEl = document.getElementById('modal-account-title')!;
  const accNameInput = document.getElementById('acc-name') as HTMLInputElement;
  const accKeyInput = document.getElementById('acc-access-key') as HTMLInputElement;
  const accSecretInput = document.getElementById('acc-secret-key') as HTMLInputElement;
  const accEndpointInput = document.getElementById('acc-endpoint') as HTMLInputElement;
  const accRegionInput = document.getElementById('acc-region') as HTMLInputElement;
  const accSslCheck = document.getElementById('acc-ssl') as HTMLInputElement;
  const accRawTextarea = document.getElementById('acc-raw-cfg') as HTMLTextAreaElement;
  const testBanner = document.getElementById('test-connection-status')!;

  testBanner.className = 'status-banner hidden';
  testBanner.textContent = '';

  titleEl.textContent = isEdit ? `Modifier le compte « ${profileName} »` : 'Ajouter un compte S3';
  accNameInput.disabled = false;

  if (isEdit && profileName) {
    const prof = storeData.profiles[profileName];
    accNameInput.value = profileName;
    accSslCheck.checked = prof.verify_ssl !== false;
    accRawTextarea.value = prof.raw_cfg || '';

    // Parse raw_cfg to populate form
    App.ParseS3Cfg(prof.raw_cfg || '').then(creds => {
      accKeyInput.value = creds.aws_access_key_id || '';
      accSecretInput.value = creds.aws_secret_access_key || '';
      accEndpointInput.value = creds.endpoint_url || '';
      accRegionInput.value = creds.region_name || '';
    }).catch(console.error);
  } else {
    accNameInput.value = '';
    accKeyInput.value = '';
    accSecretInput.value = '';
    accEndpointInput.value = '';
    accRegionInput.value = '';
    accSslCheck.checked = true;
    accRawTextarea.value = '';
  }

  // Switch to Form tab by default
  switchAccountTab('tab-form');
  modalAccount.classList.remove('hidden');

  // Test Connection Handler
  const btnTest = document.getElementById('btn-test-connection')!;
  btnTest.onclick = async () => {
    testBanner.className = 'status-banner hidden';
    const spinner = btnTest.querySelector('.btn-spinner')!;
    spinner.classList.remove('hidden');
    (btnTest as HTMLButtonElement).disabled = true;

    try {
      const rawCfg = await getModalS3Cfg();
      await App.TestConnection(rawCfg, accSslCheck.checked);
      testBanner.className = 'status-banner success';
      testBanner.textContent = 'Connexion réussie ! Les identifiants sont valides.';
    } catch (err: any) {
      testBanner.className = 'status-banner error';
      testBanner.textContent = `Échec de connexion : ${err}`;
    } finally {
      spinner.classList.add('hidden');
      (btnTest as HTMLButtonElement).disabled = false;
    }
  };

  // Save Profile Handler
  const btnSave = document.getElementById('btn-save-profile')!;
  btnSave.onclick = async () => {
    const newName = accNameInput.value.trim();
    if (!newName) {
      showToast('Veuillez renseigner un nom de compte', 'error');
      return;
    }

    if (isEdit && profileName && newName !== profileName && storeData.profiles[newName]) {
      showToast(`Un compte nommé "${newName}" existe déjà`, 'error');
      return;
    }
    if (!isEdit && storeData.profiles[newName]) {
      showToast(`Un compte nommé "${newName}" existe déjà`, 'error');
      return;
    }

    try {
      const rawCfg = await getModalS3Cfg();

      // Si le compte a été renommé, supprimer l'ancien profil
      if (isEdit && profileName && newName !== profileName) {
        await App.DeleteProfile(profileName);
      }

      await App.SaveProfile(newName, rawCfg, accSslCheck.checked);
      modalAccount.classList.add('hidden');
      showToast(isEdit ? `Compte "${newName}" modifié` : `Compte "${newName}" enregistré`, 'success');

      storeData = await App.GetStoreData();
      renderProfiles();

      // Si c'était le profil actuellement actif ou un nouveau profil créé, basculer dessus
      const wasCurrent = isEdit && profileName === currentProfileName;
      if (!isEdit || wasCurrent) {
        await switchProfile(newName);
      }
    } catch (err: any) {
      showToast(`Erreur sauvegarde: ${err}`, 'error');
    }
  };
}

async function getModalS3Cfg(): Promise<string> {
  const activeTab = modalAccount.querySelector('.tab-btn.active')?.getAttribute('data-tab');
  const accRawTextarea = document.getElementById('acc-raw-cfg') as HTMLTextAreaElement;

  if (activeTab === 'tab-raw' && accRawTextarea.value.trim() !== '') {
    return accRawTextarea.value.trim();
  }

  const creds = new config.Credentials({
    aws_access_key_id: (document.getElementById('acc-access-key') as HTMLInputElement).value.trim(),
    aws_secret_access_key: (document.getElementById('acc-secret-key') as HTMLInputElement).value.trim(),
    endpoint_url: (document.getElementById('acc-endpoint') as HTMLInputElement).value.trim(),
    region_name: (document.getElementById('acc-region') as HTMLInputElement).value.trim(),
  });

  return await App.BuildS3Cfg(creds);
}

function switchAccountTab(tabId: string) {
  modalAccount.querySelectorAll('.tab-btn').forEach(btn => {
    btn.classList.toggle('active', btn.getAttribute('data-tab') === tabId);
  });
  modalAccount.querySelectorAll('.tab-content').forEach(content => {
    content.classList.toggle('active', content.id === tabId);
  });

  // Sync contents if switching to raw
  if (tabId === 'tab-raw') {
    getModalS3Cfg().then(cfg => {
      (document.getElementById('acc-raw-cfg') as HTMLTextAreaElement).value = cfg;
    }).catch(console.error);
  } else if (tabId === 'tab-form') {
    const rawVal = (document.getElementById('acc-raw-cfg') as HTMLTextAreaElement).value.trim();
    if (rawVal) {
      App.ParseS3Cfg(rawVal).then(creds => {
        (document.getElementById('acc-access-key') as HTMLInputElement).value = creds.aws_access_key_id || '';
        (document.getElementById('acc-secret-key') as HTMLInputElement).value = creds.aws_secret_access_key || '';
        (document.getElementById('acc-endpoint') as HTMLInputElement).value = creds.endpoint_url || '';
        (document.getElementById('acc-region') as HTMLInputElement).value = creds.region_name || '';
      }).catch(console.error);
    }
  }
}

async function disconnectProfile() {
  try {
    await (App as any).Disconnect();
  } catch (err: any) {
    console.error('Erreur déconnexion:', err);
  }
  currentProfileName = null;
  currentBucket = null;
  currentPrefix = '';
  currentItems = [];
  selectedKeys.clear();
  navHistory = [];
  navIndex = -1;

  connectionDot.className = 'dot dot-disconnected';
  connectionStatusText.textContent = 'Non connecté';
  btnAddBucket.disabled = true;
  sslBadge.classList.add('hidden');

  bucketListEl.innerHTML = '<div class="sidebar-item" style="color:var(--text-muted); cursor:default;">Aucun compte sélectionné</div>';
  fileListEl.innerHTML = '';
  renderProfiles();
  updateBreadcrumb();
  updateSelectionUI();
  updateInspector();
  updateNavButtons();
  showToast('Compte déconnecté', 'info');
}

// ============================================================================
// Context Menus
// ============================================================================

function showProfileContextMenu(x: number, y: number, profileName: string) {
  const isConnected = profileName === currentProfileName && connectionDot.classList.contains('dot-connected');

  ctxMenu.innerHTML = `
    ${isConnected ? `
      <div class="ctx-item" id="ctx-prof-refresh"><span class="icon" data-icon="refresh"></span> Actualiser les buckets</div>
      <div class="ctx-item" id="ctx-prof-disconnect"><span class="icon" data-icon="power"></span> Se déconnecter</div>
    ` : `
      <div class="ctx-item" id="ctx-prof-connect"><span class="icon" data-icon="server"></span> Se connecter</div>
    `}
    <div class="ctx-sep"></div>
    <div class="ctx-item" id="ctx-prof-edit"><span class="icon" data-icon="pencil"></span> Modifier...</div>
    <div class="ctx-sep"></div>
    <div class="ctx-item danger" id="ctx-prof-delete"><span class="icon" data-icon="trash"></span> Supprimer...</div>
  `;
  hydrateIcons(ctxMenu);

  document.getElementById('ctx-prof-connect')?.addEventListener('click', () => {
    closeContextMenu();
    switchProfile(profileName);
  });

  document.getElementById('ctx-prof-refresh')?.addEventListener('click', () => {
    closeContextMenu();
    loadBuckets(currentBucket || undefined);
  });

  document.getElementById('ctx-prof-disconnect')?.addEventListener('click', () => {
    closeContextMenu();
    disconnectProfile();
  });

  document.getElementById('ctx-prof-edit')?.addEventListener('click', () => {
    closeContextMenu();
    openAccountModal(profileName);
  });

  document.getElementById('ctx-prof-delete')?.addEventListener('click', () => {
    closeContextMenu();
    if (confirm(`Supprimer le compte "${profileName}" ?\n\nSeule la configuration enregistrée dans l'application est supprimée. Les données sur le serveur ne sont pas touchées.`)) {
      App.DeleteProfile(profileName).then(async () => {
        showToast(`Compte "${profileName}" supprimé`, 'info');
        storeData = await App.GetStoreData();
        renderProfiles();
        if (currentProfileName === profileName) {
          disconnectProfile();
        }
      }).catch(err => showToast(`Erreur: ${err}`, 'error'));
    }
  });

  positionContextMenu(x, y);
}

function showBucketContextMenu(x: number, y: number, bucketName: string) {
  ctxMenu.innerHTML = `
    <div class="ctx-item" id="ctx-bkt-open"><span class="icon" data-icon="bucket"></span> Ouvrir</div>
    <div class="ctx-sep"></div>
    <div class="ctx-item danger" id="ctx-bkt-delete"><span class="icon" data-icon="trash"></span> Supprimer le bucket...</div>
  `;
  hydrateIcons(ctxMenu);

  document.getElementById('ctx-bkt-open')?.addEventListener('click', () => {
    closeContextMenu();
    navigateTo(bucketName, '');
  });

  document.getElementById('ctx-bkt-delete')?.addEventListener('click', () => {
    closeContextMenu();
    if (confirm(`Êtes-vous sûr de vouloir supprimer le bucket "${bucketName}" ? Il doit être vide.`)) {
      App.DeleteBucket(bucketName).then(() => {
        showToast(`Bucket "${bucketName}" supprimé`, 'success');
        loadBuckets();
      }).catch(err => showToast(`Erreur suppression bucket: ${err}`, 'error'));
    }
  });

  positionContextMenu(x, y);
}

function showFileContextMenu(x: number, y: number) {
  const selected = getSelectedItems();
  if (selected.length === 0) return;

  const isSingle = selected.length === 1;
  const single = selected[0];

  ctxMenu.innerHTML = `
    ${isSingle && isFolder(single) ? `
      <div class="ctx-item" id="ctx-open"><span class="icon" data-icon="folder"></span> Ouvrir le dossier</div>
    ` : ''}
    ${isSingle && !isFolder(single) ? `
      <div class="ctx-item" id="ctx-quicklook"><span class="icon" data-icon="eye"></span> Coup d'œil</div>
      <div class="ctx-item" id="ctx-open-temp"><span class="icon" data-icon="open"></span> Ouvrir en local (temp)</div>
      <div class="ctx-item" id="ctx-share"><span class="icon" data-icon="link"></span> Copier lien présigné (7j)</div>
    ` : ''}
    <div class="ctx-item" id="ctx-download"><span class="icon" data-icon="download"></span> Télécharger...</div>
    <div class="ctx-sep"></div>
    ${isSingle ? `
      <div class="ctx-item" id="ctx-rename"><span class="icon" data-icon="pencil"></span> Renommer...</div>
    ` : ''}
    <div class="ctx-item danger" id="ctx-delete"><span class="icon" data-icon="trash"></span> Supprimer</div>
  `;
  hydrateIcons(ctxMenu);

  document.getElementById('ctx-open')?.addEventListener('click', () => {
    closeContextMenu();
    navigateTo(currentBucket!, single.key);
  });

  document.getElementById('ctx-quicklook')?.addEventListener('click', () => {
    closeContextMenu();
    openQuickLook(single);
  });

  document.getElementById('ctx-open-temp')?.addEventListener('click', () => {
    closeContextMenu();
    openTempFile(single);
  });

  document.getElementById('ctx-share')?.addEventListener('click', () => {
    closeContextMenu();
    copyPresignedURL(single.key);
  });

  document.getElementById('ctx-download')?.addEventListener('click', () => {
    closeContextMenu();
    triggerDownload(selected);
  });

  document.getElementById('ctx-rename')?.addEventListener('click', () => {
    closeContextMenu();
    triggerRename(single);
  });

  document.getElementById('ctx-delete')?.addEventListener('click', () => {
    closeContextMenu();
    triggerDelete(selected);
  });

  positionContextMenu(x, y);
}

function showEmptyAreaContextMenu(x: number, y: number) {
  if (!currentBucket) return;
  ctxMenu.innerHTML = `
    <div class="ctx-item" id="ctx-empty-new-folder"><span class="icon" data-icon="folder-plus"></span> Nouveau dossier...</div>
    <div class="ctx-sep"></div>
    <div class="ctx-item" id="ctx-empty-upload-files"><span class="icon" data-icon="upload"></span> Importer des fichiers...</div>
    <div class="ctx-item" id="ctx-empty-upload-folder"><span class="icon" data-icon="folder"></span> Importer un dossier...</div>
    <div class="ctx-sep"></div>
    <div class="ctx-item" id="ctx-empty-refresh"><span class="icon" data-icon="refresh"></span> Actualiser</div>
    <div class="ctx-item" id="ctx-empty-select-all"><span class="icon" data-icon="check"></span> Tout sélectionner</div>
  `;
  hydrateIcons(ctxMenu);

  document.getElementById('ctx-empty-new-folder')?.addEventListener('click', () => {
    closeContextMenu();
    openNewFolderModal();
  });
  document.getElementById('ctx-empty-upload-files')?.addEventListener('click', () => {
    closeContextMenu();
    triggerUploadFiles();
  });
  document.getElementById('ctx-empty-upload-folder')?.addEventListener('click', () => {
    closeContextMenu();
    triggerUploadFolder();
  });
  document.getElementById('ctx-empty-refresh')?.addEventListener('click', () => {
    closeContextMenu();
    refreshCurrentView();
  });
  document.getElementById('ctx-empty-select-all')?.addEventListener('click', () => {
    closeContextMenu();
    selectedKeys.clear();
    filteredItems.forEach(i => selectedKeys.add(i.key));
    updateSelectionUI();
    updateInspector();
  });

  positionContextMenu(x, y);
}

function positionContextMenu(x: number, y: number) {
  ctxMenu.classList.remove('hidden');
  const w = ctxMenu.offsetWidth;
  const h = ctxMenu.offsetHeight;
  const maxX = window.innerWidth - w - 10;
  const maxY = window.innerHeight - h - 10;

  ctxMenu.style.left = `${Math.min(x, maxX)}px`;
  ctxMenu.style.top = `${Math.min(y, maxY)}px`;
}

function closeContextMenu() {
  ctxMenu.classList.add('hidden');
}

// ============================================================================
// Tasks Activity Queue
// ============================================================================

function updateTasks(tasks: models.TaskInfo[]) {
  activeTasks = tasks || [];
  const running = activeTasks.filter(t => t.status === 'running' || t.status === 'pending');

  if (running.length > 0) {
    tasksBadge.textContent = String(running.length);
    tasksBadge.classList.remove('hidden');
  } else {
    tasksBadge.classList.add('hidden');
  }

  renderTasksList();
}

function renderTasksList() {
  tasksListEl.innerHTML = '';

  if (activeTasks.length === 0) {
    tasksListEl.innerHTML = '<div class="tasks-empty">Aucune tâche en cours</div>';
    return;
  }

  activeTasks.forEach(task => {
    const item = document.createElement('div');
    item.className = 'task-item';

    const pct = task.progress >= 0 ? Math.min(100, Math.max(0, Math.round(task.progress * 100))) : 0;
    const isDone = task.status === 'done' || task.status === 'completed';
    const isError = task.status === 'error' || task.status === 'failed';
    const isCancelled = task.status === 'cancelled';
    const statusClass = isDone ? 'completed' : (isError || isCancelled ? 'failed' : '');

    let speedEta = '';
    if (task.status === 'running') {
      const speedStr = task.speed > 0 ? `${formatSize(task.speed)}/s` : '';
      const etaStr = task.eta > 0 ? `${task.eta}s` : '';
      speedEta = [speedStr, etaStr].filter(Boolean).join(' • ');
    } else if (isDone) {
      speedEta = 'Terminé';
    } else if (isError) {
      speedEta = 'Échoué';
    } else if (isCancelled) {
      speedEta = 'Annulé';
    } else {
      speedEta = task.status;
    }

    const detailText = task.bytes_total > 0
      ? `${formatSize(task.bytes_done)} / ${formatSize(task.bytes_total)} (${pct}%)`
      : (task.detail || (isDone ? 'Terminé' : ''));

    item.innerHTML = `
      <div class="task-item-top">
        <span class="task-label" title="${escapeHtml(task.label)}">${escapeHtml(task.label)}</span>
        ${task.status === 'running' ? `
          <button class="btn-icon-mini task-cancel" data-id="${task.id}" title="Annuler">
            <span class="icon" data-icon="xmark"></span>
          </button>
        ` : ''}
      </div>
      <div class="task-progress-bar">
        <div class="task-progress-fill ${statusClass}" style="width: ${isDone ? 100 : pct}%"></div>
      </div>
      <div class="task-detail">
        <span>${escapeHtml(detailText)}</span>
        <span>${escapeHtml(speedEta)}</span>
      </div>
    `;

    item.querySelector('.task-cancel')?.addEventListener('click', () => {
      App.CancelTask(task.id).catch(console.error);
    });

    tasksListEl.appendChild(item);
  });

  hydrateIcons(tasksListEl);
}

function openTasksPanel() {
  tasksPanel.classList.remove('hidden');
}

function toggleTasksPanel() {
  tasksPanel.classList.toggle('hidden');
}

// ============================================================================
// Drag & Drop
// ============================================================================

function setupDragAndDrop() {
  let dragCounter = 0;
  let currentTargetKey: string | null = null;

  function clearDropTargets() {
    fileListEl.querySelectorAll('.file-row.drop-target').forEach(el => el.classList.remove('drop-target'));
  }

  window.addEventListener('dragenter', (e) => {
    e.preventDefault();
    dragCounter++;
    if (currentBucket) {
      dropOverlay.classList.remove('hidden');
    }
  });

  window.addEventListener('dragleave', (e) => {
    e.preventDefault();
    dragCounter--;
    if (dragCounter <= 0) {
      dragCounter = 0;
      currentTargetKey = null;
      dropOverlay.classList.add('hidden');
      clearDropTargets();
    }
  });

  window.addEventListener('dragover', (e) => {
    e.preventDefault();
    if (!currentBucket) return;

    const el = document.elementFromPoint(e.clientX, e.clientY);
    const folderRow = el ? (el.closest('.file-row.is-folder') as HTMLElement | null) : null;

    if (folderRow) {
      const key = folderRow.dataset.key || '';
      if (currentTargetKey !== key) {
        clearDropTargets();
        folderRow.classList.add('drop-target');
        currentTargetKey = key;
        const folderName = key.replace(/\/$/, '').split('/').pop() || 'dossier';
        dropOverlay.innerHTML = `
          <div class="drop-message">
            <span class="icon large-icon" data-icon="folder" style="font-size:32px"></span>
            <div style="font-size: 15px; font-weight: 500;">Déposer pour importer dans « ${escapeHtml(folderName)} »</div>
          </div>
        `;
        hydrateIcons(dropOverlay);
      }
    } else {
      if (currentTargetKey !== '__root__') {
        clearDropTargets();
        currentTargetKey = '__root__';
        const currentName = currentPrefix ? `« ${currentPrefix.replace(/\/$/, '').split('/').pop()} »` : 'la racine';
        dropOverlay.innerHTML = `
          <div class="drop-message">
            <span class="icon large-icon" data-icon="upload" style="font-size:32px"></span>
            <div style="font-size: 15px; font-weight: 500;">Déposer pour importer dans ${escapeHtml(currentName)}</div>
          </div>
        `;
        hydrateIcons(dropOverlay);
      }
    }
  });

  window.addEventListener('drop', (e) => {
    e.preventDefault();
    dragCounter = 0;
    currentTargetKey = null;

    const activeTarget = fileListEl.querySelector('.file-row.drop-target') as HTMLElement | null;
    if (activeTarget && activeTarget.dataset.key) {
      lastDropTargetPrefix = activeTarget.dataset.key;
    } else {
      const el = document.elementFromPoint(e.clientX, e.clientY);
      const folderRow = el?.closest('.file-row.is-folder') as HTMLElement | null;
      if (folderRow && folderRow.dataset.key) {
        lastDropTargetPrefix = folderRow.dataset.key;
      } else {
        lastDropTargetPrefix = null;
      }
    }
    lastDropTime = Date.now();

    dropOverlay.classList.add('hidden');
    clearDropTargets();
  });
}

// ============================================================================
// Resizers
// ============================================================================

function setupResizers() {
  let isResizingSidebar = false;
  let isResizingInspector = false;

  sidebarResizer.addEventListener('mousedown', (e) => {
    e.preventDefault();
    isResizingSidebar = true;
    sidebarResizer.classList.add('resizing');
    document.body.classList.add('resizing-active');
  });

  inspectorResizer.addEventListener('mousedown', (e) => {
    e.preventDefault();
    isResizingInspector = true;
    inspectorResizer.classList.add('resizing');
    document.body.classList.add('resizing-active');
  });

  sidebarResizer.addEventListener('dblclick', (e) => {
    e.preventDefault();
    sidebarEl.classList.remove('collapsed');
    sidebarEl.style.width = '240px';
    if (!storeData.ui) storeData.ui = new config.UIState();
    storeData.ui.sidebar = true;
    storeData.ui.sidebar_w = 240;
    updatePanelVisibility();
    App.SaveUIState(storeData.ui).catch(console.error);
  });

  inspectorResizer.addEventListener('dblclick', (e) => {
    e.preventDefault();
    inspectorEl.classList.remove('collapsed');
    inspectorEl.style.width = '260px';
    if (!storeData.ui) storeData.ui = new config.UIState();
    storeData.ui.inspector = true;
    storeData.ui.inspector_w = 260;
    updatePanelVisibility();
    App.SaveUIState(storeData.ui).catch(console.error);
  });

  window.addEventListener('mousemove', (e) => {
    if (isResizingSidebar) {
      if (e.clientX < 100) {
        sidebarEl.classList.add('collapsed');
        if (!storeData.ui) storeData.ui = new config.UIState();
        storeData.ui.sidebar = false;
      } else {
        sidebarEl.classList.remove('collapsed');
        const newWidth = Math.max(160, Math.min(e.clientX, 450));
        sidebarEl.style.width = `${newWidth}px`;
        if (!storeData.ui) storeData.ui = new config.UIState();
        storeData.ui.sidebar = true;
        storeData.ui.sidebar_w = newWidth;
      }
      updatePanelVisibility();
    } else if (isResizingInspector) {
      const distFromRight = window.innerWidth - e.clientX;
      if (distFromRight < 120) {
        inspectorEl.classList.add('collapsed');
        if (!storeData.ui) storeData.ui = new config.UIState();
        storeData.ui.inspector = false;
      } else {
        inspectorEl.classList.remove('collapsed');
        const newWidth = Math.max(200, Math.min(distFromRight, 500));
        inspectorEl.style.width = `${newWidth}px`;
        if (!storeData.ui) storeData.ui = new config.UIState();
        storeData.ui.inspector = true;
        storeData.ui.inspector_w = newWidth;
      }
      updatePanelVisibility();
    }
  });

  window.addEventListener('mouseup', () => {
    if (isResizingSidebar || isResizingInspector) {
      isResizingSidebar = false;
      isResizingInspector = false;
      sidebarResizer.classList.remove('resizing');
      inspectorResizer.classList.remove('resizing');
      document.body.classList.remove('resizing-active');
      App.SaveUIState(storeData.ui).catch(console.error);
    }
  });
}

type ColKey = 'name' | 'date' | 'size' | 'type';

const DEFAULT_COL_PCT: Record<ColKey, number> = {
  name: 46,
  date: 24,
  size: 14,
  type: 16,
};

const MIN_COL_PCT: Record<ColKey, number> = {
  name: 18,
  date: 10,
  size: 8,
  type: 8,
};

let colPercentages: Record<ColKey, number> = { ...DEFAULT_COL_PCT };
let justResizedCol = false;

function applyColumnPercentages() {
  const contentEl = document.getElementById('content')!;
  (Object.keys(colPercentages) as ColKey[]).forEach((col) => {
    contentEl.style.setProperty(`--col-pct-${col}`, `${colPercentages[col].toFixed(2)}%`);
  });
}

function setupColumnResizers() {
  const resizers = document.querySelectorAll<HTMLElement>('.col-resizer');
  const order: ColKey[] = ['name', 'date', 'size', 'type'];

  resizers.forEach((resizer) => {
    const col = resizer.dataset.col as ColKey | undefined;
    if (!col) return;

    resizer.addEventListener('dblclick', (e) => {
      e.preventDefault();
      e.stopPropagation();
      justResizedCol = true;
      setTimeout(() => { justResizedCol = false; }, 80);

      colPercentages = { ...DEFAULT_COL_PCT };
      applyColumnPercentages();
      if (storeData.ui) {
        delete storeData.ui.col_widths;
        App.SaveUIState(storeData.ui).catch(console.error);
      }
    });

    resizer.addEventListener('mousedown', (e) => {
      e.preventDefault();
      e.stopPropagation();

      const headerEl = document.getElementById('file-table-header')!;
      // Largeur utile intérieure (sans les 24px de padding horizontal)
      const usableWidth = Math.max(200, headerEl.clientWidth - 24);
      const startX = e.clientX;
      const startPcts = { ...colPercentages };

      // Colonne voisine qui absorbe l'inverse du delta
      const idx = order.indexOf(col);
      const neighbor: ColKey = idx < order.length - 1 ? order[idx + 1] : 'name';

      resizer.classList.add('resizing');
      document.body.classList.add('col-resizing-active');

      const onMouseMove = (moveEvent: MouseEvent) => {
        const deltaPx = moveEvent.clientX - startX;
        let deltaPct = (deltaPx / usableWidth) * 100;

        // Pour la dernière colonne ('type'), tirer vers la droite l'agrandit et réduit 'name'
        const maxGrow = startPcts[neighbor] - MIN_COL_PCT[neighbor];
        const maxShrink = startPcts[col] - MIN_COL_PCT[col];
        deltaPct = Math.max(-maxShrink, Math.min(maxGrow, deltaPct));

        colPercentages[col] = startPcts[col] + deltaPct;
        colPercentages[neighbor] = startPcts[neighbor] - deltaPct;
        applyColumnPercentages();
      };

      const onMouseUp = () => {
        resizer.classList.remove('resizing');
        document.body.classList.remove('col-resizing-active');
        window.removeEventListener('mousemove', onMouseMove);
        window.removeEventListener('mouseup', onMouseUp);

        justResizedCol = true;
        setTimeout(() => { justResizedCol = false; }, 80);
        persistColumnWidths();
      };

      window.addEventListener('mousemove', onMouseMove);
      window.addEventListener('mouseup', onMouseUp);
    });
  });
}

function persistColumnWidths() {
  if (!storeData.ui) storeData.ui = new config.UIState();
  storeData.ui.col_widths = {
    name: Math.round(colPercentages.name * 100) / 100,
    date: Math.round(colPercentages.date * 100) / 100,
    size: Math.round(colPercentages.size * 100) / 100,
    type: Math.round(colPercentages.type * 100) / 100,
  };
  App.SaveUIState(storeData.ui).catch(console.error);
}

function applyStoredColumnWidths() {
  const saved = storeData.ui?.col_widths;
  if (!saved) {
    colPercentages = { ...DEFAULT_COL_PCT };
    applyColumnPercentages();
    return;
  }

  // Rétrocompatibilité si d'anciennes valeurs en pixels (> 100) étaient sauvegardées
  const totalSaved = (saved['name'] || 0) + (saved['date'] || 0) + (saved['size'] || 0) + (saved['type'] || 0);
  if (totalSaved > 95 && totalSaved < 105) {
    colPercentages = {
      name: saved['name'] ?? DEFAULT_COL_PCT.name,
      date: saved['date'] ?? DEFAULT_COL_PCT.date,
      size: saved['size'] ?? DEFAULT_COL_PCT.size,
      type: saved['type'] ?? DEFAULT_COL_PCT.type,
    };
  } else {
    colPercentages = { ...DEFAULT_COL_PCT };
  }
  applyColumnPercentages();
}

// ============================================================================
// Keyboard Shortcuts & Event Listeners
// ============================================================================

function setupKeyboardShortcuts() {
  let typeAheadQuery = '';
  let typeAheadTimeout: any = null;

  window.addEventListener('keydown', (e) => {
    // If an input/textarea is focused, let it handle keys
    const isInputFocused = ['INPUT', 'TEXTAREA', 'SELECT'].includes((document.activeElement?.tagName || ''));

    // If a modal is open, handle Esc or QuickLook navigation
    const openModal = document.querySelector('.modal-backdrop:not(.hidden)');
    if (openModal) {
      if (e.key === 'Escape') {
        if (openModal === modalQuicklook) {
          closeQuickLook();
        } else {
          openModal.classList.add('hidden');
        }
        return;
      }

      if (openModal === modalQuicklook) {
        if (e.key === ' ') {
          e.preventDefault();
          closeQuickLook();
          return;
        }
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          handleArrowNavigation(e.key === 'ArrowDown', false);
          openQuickLook();
          return;
        }
      }

      return;
    }

    // Close tasks panel or ctx menu
    if (e.key === 'Escape') {
      let handled = false;
      if (!tasksPanel.classList.contains('hidden')) {
        tasksPanel.classList.add('hidden');
        handled = true;
      }
      if (!ctxMenu.classList.contains('hidden')) {
        closeContextMenu();
        handled = true;
      }
      if (!handled && selectedKeys.size > 0 && !isInputFocused) {
        selectedKeys.clear();
        updateSelectionUI();
        updateInspector();
      }
      return;
    }

    if (isInputFocused) return;

    // Cmd/Ctrl shortcuts
    const isCmd = e.metaKey || e.ctrlKey;

    if (isCmd && e.key.toLowerCase() === 'b') {
      e.preventDefault();
      toggleSidebar();
      return;
    }

    if (isCmd && e.key.toLowerCase() === 'i') {
      e.preventDefault();
      toggleInspector();
      return;
    }

    if (isCmd && e.key.toLowerCase() === 'r') {
      e.preventDefault();
      refreshCurrentView();
      return;
    }

    if (isCmd && e.shiftKey && e.key.toLowerCase() === 'n') {
      e.preventDefault();
      openNewFolderModal();
      return;
    }

    if (isCmd && e.key.toLowerCase() === 'a') {
      e.preventDefault();
      selectedKeys.clear();
      filteredItems.forEach(i => selectedKeys.add(i.key));
      updateSelectionUI();
      updateInspector();
      return;
    }

    if (isCmd && e.key.toLowerCase() === 'c') {
      const item = getSingleSelectedItem();
      if (item) {
        e.preventDefault();
        copyPresignedURL(item.key);
      }
      return;
    }

    if (e.key === 'Delete' || (isCmd && e.key === 'Backspace')) {
      e.preventDefault();
      triggerDelete();
      return;
    }

    if (isCmd && e.key === '[') {
      e.preventDefault();
      if (navIndex > 0) {
        navIndex--;
        const item = navHistory[navIndex];
        navigateTo(item.bucket, item.prefix, false);
      }
      return;
    }

    if (isCmd && e.key === ']') {
      e.preventDefault();
      if (navIndex < navHistory.length - 1) {
        navIndex++;
        const item = navHistory[navIndex];
        navigateTo(item.bucket, item.prefix, false);
      }
      return;
    }

    if ((isCmd && e.key === 'ArrowUp') || e.key === 'Backspace') {
      e.preventDefault();
      navigateParent();
      return;
    }

    // Spacebar Quick Look
    if (e.key === ' ') {
      e.preventDefault();
      if (!modalQuicklook.classList.contains('hidden')) {
        closeQuickLook();
      } else {
        openQuickLook();
      }
      return;
    }

    // Arrow navigation in file list (supports Shift+Arrow range extension)
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      handleArrowNavigation(e.key === 'ArrowDown', e.shiftKey);
      return;
    }

    // Enter to navigate inside folder or open
    if (e.key === 'Enter') {
      const item = getSingleSelectedItem();
      if (item) {
        e.preventDefault();
        handleRowDblClick(item);
      }
      return;
    }

    // Type-ahead quick jumping in list
    if (!isCmd && !e.altKey && e.key.length === 1 && filteredItems.length > 0) {
      clearTimeout(typeAheadTimeout);
      typeAheadQuery += e.key.toLowerCase();
      typeAheadTimeout = setTimeout(() => {
        typeAheadQuery = '';
      }, 700);

      const matchIdx = filteredItems.findIndex(i => {
        const name = (i.name || i.key.replace(/\/$/, '').split('/').pop() || '').toLowerCase();
        return name.startsWith(typeAheadQuery);
      });

      if (matchIdx !== -1) {
        selectedKeys.clear();
        selectedKeys.add(filteredItems[matchIdx].key);
        lastSelectedIndex = matchIdx;
        updateSelectionUI();
        updateInspector();
        const row = fileListEl.querySelector(`[data-index="${matchIdx}"]`);
        if (row) {
          row.scrollIntoView({ block: 'nearest' });
        }
      }
    }
  });
}

function handleArrowNavigation(down: boolean, extendSelection: boolean = false) {
  if (filteredItems.length === 0) return;

  let nextIdx = lastSelectedIndex + (down ? 1 : -1);
  if (nextIdx < 0) nextIdx = 0;
  if (nextIdx >= filteredItems.length) nextIdx = filteredItems.length - 1;

  if (extendSelection) {
    selectedKeys.add(filteredItems[nextIdx].key);
  } else {
    selectedKeys.clear();
    selectedKeys.add(filteredItems[nextIdx].key);
  }
  lastSelectedIndex = nextIdx;

  updateSelectionUI();
  updateInspector();

  // Scroll into view
  const row = fileListEl.querySelector(`[data-index="${nextIdx}"]`);
  if (row) {
    row.scrollIntoView({ block: 'nearest' });
  }
}

function navigateParent() {
  if (!currentBucket || currentPrefix === '') return;
  const parts = currentPrefix.replace(/\/$/, '').split('/');
  parts.pop();
  const parentPrefix = parts.length > 0 ? parts.join('/') + '/' : '';
  navigateTo(currentBucket, parentPrefix);
}

function toggleSidebar() {
  sidebarEl.classList.toggle('collapsed');
  if (!storeData.ui) storeData.ui = new config.UIState();
  storeData.ui.sidebar = !sidebarEl.classList.contains('collapsed');
  updatePanelVisibility();
  App.SaveUIState(storeData.ui).catch(console.error);
}

function toggleInspector() {
  inspectorEl.classList.toggle('collapsed');
  if (!storeData.ui) storeData.ui = new config.UIState();
  storeData.ui.inspector = !inspectorEl.classList.contains('collapsed');
  updatePanelVisibility();
  App.SaveUIState(storeData.ui).catch(console.error);
}

function setupEventListeners() {
  // Pointerdown outside ctxMenu or dropdowns to dismiss quickly
  window.addEventListener('pointerdown', (e) => {
    const target = e.target as HTMLElement;
    if (!target.closest('#ctx-menu')) {
      closeContextMenu();
    }
    const uploadDropdown = document.getElementById('dropdown-upload');
    if (uploadDropdown && !target.closest('#dropdown-upload') && !target.closest('#btn-upload')) {
      uploadDropdown.classList.remove('open');
    }
  });

  // Empty space click in file list deselects
  fileListEl.addEventListener('click', (e) => {
    if (!(e.target as HTMLElement).closest('.file-row')) {
      selectedKeys.clear();
      updateSelectionUI();
      updateInspector();
    }
  });

  // Empty space contextmenu in file list
  fileListEl.addEventListener('contextmenu', (e) => {
    if (!(e.target as HTMLElement).closest('.file-row')) {
      e.preventDefault();
      showEmptyAreaContextMenu(e.clientX, e.clientY);
    }
  });

  // Toolbar buttons
  btnToggleSidebar.addEventListener('click', toggleSidebar);
  btnToggleInspector.addEventListener('click', toggleInspector);
  btnToggleTheme.addEventListener('click', toggleTheme);
  btnToggleTasks.addEventListener('click', toggleTasksPanel);
  btnRefresh.addEventListener('click', () => refreshCurrentView());

  btnHistoryBack.addEventListener('click', () => {
    if (navIndex > 0) {
      navIndex--;
      const item = navHistory[navIndex];
      navigateTo(item.bucket, item.prefix, false);
    }
  });

  btnHistoryForward.addEventListener('click', () => {
    if (navIndex < navHistory.length - 1) {
      navIndex++;
      const item = navHistory[navIndex];
      navigateTo(item.bucket, item.prefix, false);
    }
  });

  btnHistoryUp.addEventListener('click', navigateParent);

  btnCopyUri.addEventListener('click', async () => {
    if (!currentBucket) return;
    const uri = `s3://${currentBucket}/${currentPrefix}`;
    await navigator.clipboard.writeText(uri);
    showToast(`URI copiée: ${uri}`, 'success');
  });

  btnNewFolder.addEventListener('click', openNewFolderModal);

  // Upload dropdown toggle & items
  const uploadDropdown = document.getElementById('dropdown-upload')!;
  btnUpload.addEventListener('click', (e) => {
    e.stopPropagation();
    uploadDropdown.classList.toggle('open');
  });
  document.getElementById('menu-upload-files')?.addEventListener('click', () => {
    uploadDropdown.classList.remove('open');
    triggerUploadFiles();
  });
  document.getElementById('menu-upload-folder')?.addEventListener('click', () => {
    uploadDropdown.classList.remove('open');
    triggerUploadFolder();
  });

  // Sidebar buttons
  btnAddProfile.addEventListener('click', () => openAccountModal());
  btnAddBucket.addEventListener('click', openNewBucketModal);
  btnCloseInspector.addEventListener('click', toggleInspector);

  // Search input
  searchInput.addEventListener('input', () => {
    searchQuery = searchInput.value;
    btnClearSearch.classList.toggle('hidden', searchQuery === '');
    applyFilterAndSort();
  });

  btnClearSearch.addEventListener('click', () => {
    searchInput.value = '';
    searchQuery = '';
    btnClearSearch.classList.add('hidden');
    applyFilterAndSort();
    searchInput.focus();
  });

  // Sorting columns
  document.querySelectorAll<HTMLElement>('.col-header').forEach(header => {
    header.addEventListener('click', (e) => {
      if (justResizedCol || (e.target as HTMLElement).closest('.col-resizer')) return;
      const col = header.dataset.sort as any;
      if (sortColumn === col) {
        sortAsc = !sortAsc;
      } else {
        sortColumn = col;
        sortAsc = true;
      }

      // Update sort arrow indicators
      ['name', 'date', 'size', 'type'].forEach(c => {
        const arrow = document.getElementById(`sort-arrow-${c}`);
        if (arrow) {
          arrow.textContent = c === sortColumn ? (sortAsc ? '▲' : '▼') : '';
        }
      });

      applyFilterAndSort();
    });
  });

  // Tasks panel buttons
  document.getElementById('btn-close-tasks')?.addEventListener('click', () => {
    tasksPanel.classList.add('hidden');
  });
  document.getElementById('btn-clear-tasks')?.addEventListener('click', () => {
    App.ClearFinishedTasks().then(async () => {
      activeTasks = await App.GetTasks();
      updateTasks(activeTasks);
    }).catch(console.error);
  });

  // Modal close buttons
  document.querySelectorAll('.modal-close').forEach(btn => {
    btn.addEventListener('click', () => {
      const modal = btn.closest('.modal-backdrop');
      if (modal === modalQuicklook) {
        closeQuickLook();
      } else {
        modal?.classList.add('hidden');
      }
    });
  });

  // Modal backdrop click to dismiss
  document.querySelectorAll('.modal-backdrop').forEach(backdrop => {
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) {
        if (backdrop === modalQuicklook) {
          closeQuickLook();
        } else {
          backdrop.classList.add('hidden');
        }
      }
    });
  });

  // Account modal tabs
  modalAccount.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const tabId = btn.getAttribute('data-tab');
      if (tabId) switchAccountTab(tabId);
    });
  });
}

// ============================================================================
// Utilities
// ============================================================================

function formatSize(bytes: number): string {
  if (bytes === 0) return '0 o';
  if (!bytes || isNaN(bytes)) return '--';
  const k = 1024;
  const sizes = ['o', 'Ko', 'Mo', 'Go', 'To'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  const val = bytes / Math.pow(k, i);
  return `${val.toFixed(i > 0 ? 1 : 0)} ${sizes[i]}`;
}

function escapeHtml(str: string): string {
  return (str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function showToast(message: string, level: 'success' | 'error' | 'info' | 'warning' = 'info') {
  const toast = document.createElement('div');
  toast.className = `toast toast-${level}`;

  let iconName = 'activity';
  if (level === 'success') iconName = 'check';
  if (level === 'error') iconName = 'alert';
  if (level === 'warning') iconName = 'alert';

  toast.innerHTML = `
    <span class="icon" data-icon="${iconName}"></span>
    <span>${escapeHtml(message)}</span>
  `;
  hydrateIcons(toast);

  toastContainer.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(10px)';
    toast.style.transition = 'all 0.2s ease-out';
    setTimeout(() => toast.remove(), 200);
  }, 4000);
}

// Start
init();
