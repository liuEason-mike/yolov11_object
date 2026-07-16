// 案例管理系统 — 对接后端 API 版本

// 使用相对路径，自动适配开发和生产环境
const API = '/api';

// 全局状态
let _currentCaseId = null; // 当前查看的案件ID
let isSingleImageAiGenerating = false;

const state = {
    currentPage: 'dashboard',
    cases: [],
    users: [],
    pendingCases: [],
    currentPreviewCase: null,
    previewImageResults: [],
    desensitizedData: null,
    selectedCases: [],
    exportCases: [],       // 导出页面已入库案例列表
    exportSelected: [],    // 导出页面已选案例id
    filters: { type: '', status: '', keyword: '', desensitized: '' },
    user: null,
    token: null
};

// ============ API 请求封装 ============
async function api(method, path, body = null) {
    const opts = {
        method,
        headers: { 'Content-Type': 'application/json' }
    };
    const token = localStorage.getItem('token');
    if (token) opts.headers['Authorization'] = `Bearer ${token}`;
    if (body) opts.body = JSON.stringify(body);

    const res = await fetch(`${API}${path}`, opts);
    const data = await res.json();
    if (!res.ok || data.ok === false) {
        throw new Error(data.msg || '请求失败');
    }
    return data;
}

// ============ 登录 & 权限 ============
function checkAuth() {
    const token = localStorage.getItem('token');
    const user = localStorage.getItem('user');
    if (!token || !user) {
        window.location.href = 'login.html';
        return false;
    }
    state.token = token;
    state.user = JSON.parse(user);
    return true;
}

// ============ 初始化 ============
function init() {
    if (!checkAuth()) return;

    // 显示当前用户信息
    const userInfo = document.querySelector('.user-info');
    if (userInfo && state.user) {
        userInfo.querySelector('.user-name').textContent = state.user.name;
        userInfo.querySelector('.user-role').textContent = state.user.roleName;
        const avatarEl = document.getElementById('sidebar-avatar');
        if (avatarEl) {
            if (state.user.avatar) {
                avatarEl.innerHTML = `<img src="${API.replace('/api','')}${state.user.avatar}?t=${Date.now()}" style="width:42px;height:42px;border-radius:var(--radius-full);object-fit:cover;border:2px solid var(--border-color);">`;
            } else {
                avatarEl.innerHTML = `<div class="user-avatar-default"><i class="fas fa-user-shield"></i></div>`;
            }
        }
    }

    setupNavigation();
    setupEventListeners();

    // 恢复侧边栏折叠状态
    restoreSidebarState();

    // 侧边栏用户信息点击
    const userInfoEl = document.querySelector('.user-info');
    if (userInfoEl) {
        userInfoEl.style.cursor = 'pointer';
        userInfoEl.addEventListener('click', () => showUserProfile('self'));
    }

    // 用户管理和入库审核仅管理员可见
    const navUsers = document.getElementById('nav-users');
    const navPreview = document.getElementById('nav-preview');
    if (navUsers && state.user && state.user.role !== 'admin') {
        navUsers.style.display = 'none';
    }
    if (navPreview && state.user && state.user.role !== 'admin') {
        navPreview.style.display = 'none';
    }

    renderDashboard();
    loadNotifications();
    
    // 初始化案例内容富文本编辑器占位符
    const contentDisplay = document.getElementById('case-content-display');
    if (contentDisplay) {
        contentDisplay.setAttribute('data-placeholder', '请输入完整的案例内容（脱敏后的正文）\n\n提示：支持从 Word/PDF 文档导入内容，点击右上角"从文档导入"按钮');
    }
}

// ============ 导航 ============
function setupNavigation() {
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const page = item.dataset.page;
            navigateTo(page);
            document.querySelectorAll('.nav-item').forEach(i => i.classList.remove('active'));
            item.classList.add('active');
        });
    });
}

function navigateTo(page) {
    state.currentPage = page;
    const titles = {
        dashboard: '概览统计', upload: '案例上传', preview: '入库审核',
        library: '案例库', search: '案例查询', export: '案例导出', users: '用户管理'
    };
    document.getElementById('page-title').textContent = titles[page];
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.getElementById(`${page}-page`).classList.add('active');

    if (page === 'dashboard') renderDashboard();
    if (page === 'preview') renderPreviewList();
    if (page === 'library') renderLibrary();
    if (page === 'export') loadExportCases();
    if (page === 'users') {
        renderUsers();
        initUserSearch();
    }
}

// ============ 侧边栏折叠 ============
function toggleSidebar() {
    const sidebar = document.getElementById('sidebar');
    const mainContent = document.querySelector('.main-content');
    const isCollapsed = sidebar.classList.toggle('collapsed');
    mainContent.classList.toggle('sidebar-collapsed', isCollapsed);
    // 保存状态
    localStorage.setItem('sidebarCollapsed', isCollapsed);
}

function restoreSidebarState() {
    const sidebar = document.getElementById('sidebar');
    const mainContent = document.querySelector('.main-content');
    const isCollapsed = localStorage.getItem('sidebarCollapsed') === 'true';
    if (isCollapsed) {
        sidebar.classList.add('collapsed');
        mainContent.classList.add('sidebar-collapsed');
    }
}

// ============ 事件监听 ============
function setupEventListeners() {
    const uploadArea = document.getElementById('upload-area');
    const fileInput = document.getElementById('file-input');

    if (uploadArea) {
        uploadArea.addEventListener('click', (e) => {
            if (e.target.tagName !== 'BUTTON' && e.target.tagName !== 'INPUT')
                fileInput.click();
        });
        uploadArea.addEventListener('dragover', (e) => {
            e.preventDefault();
            uploadArea.classList.add('dragover');
        });
        uploadArea.addEventListener('dragleave', () => {
            uploadArea.classList.remove('dragover');
        });
        uploadArea.addEventListener('drop', (e) => {
            e.preventDefault();
            uploadArea.classList.remove('dragover');
            handleFiles(e.dataTransfer.files);
        });
    }

    if (fileInput) {
        fileInput.addEventListener('change', (e) => {
            handleFiles(e.target.files);
            // 清空 input value，确保再次选择同名文件时仍能触发 change 事件
            e.target.value = '';
        });
    }

    document.querySelectorAll('[data-view]').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('[data-view]').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            const view = btn.dataset.view;
            const content = document.getElementById('library-content');
            if (content) content.className = view === 'list' ? 'library-content list-view' : 'library-content';
        });
    });

    const searchInput = document.getElementById('search-input');
    if (searchInput) {
        searchInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') performSearch();
        });
    }

    const attachmentMask = document.getElementById('mask-attachment');
    if (attachmentMask) {
        attachmentMask.addEventListener('change', () => updatePreviewActionButtons());
    }
}

// ============ 仪表盘 ============
async function renderDashboard() {
    try {
        const data = await api('GET', '/cases/stats');
        const s = data.stats;
        document.getElementById('total-cases').textContent = s.total.toLocaleString();
        document.getElementById('approved-cases').textContent = s.approved.toLocaleString();
        document.getElementById('pending-cases').textContent = s.pending.toLocaleString();
        document.getElementById('desensitized-cases').textContent = s.desensitized.toLocaleString();

        // 最近活动
        const activityList = document.getElementById('activity-list');
        if (activityList && data.activities) {
            const iconMap = { upload: 'cloud-upload-alt', approve: 'check', reject: 'times-circle', delete: 'trash', edit: 'edit', desensitize: 'magic' };
            activityList.innerHTML = data.activities.map(a => `
                <div class="activity-item${a.caseId ? ' clickable' : ''}" ${a.caseId ? `onclick="navigateToLibraryAndShow('${a.caseId}')"` : ''}>
                    <div class="activity-icon ${a.type}">
                        <i class="fas fa-${iconMap[a.type] || 'info-circle'}"></i>
                    </div>
                    <div class="activity-content">
                        <p>${a.content}</p>
                        <span class="activity-time">${a.time}</span>
                    </div>
                </div>
            `).join('');
        }

        // 图表
        setupCharts(data);

        // 趋势范围切换按钮
        document.querySelectorAll('.trend-range-btn').forEach(btn => {
            btn.onclick = async () => {
                document.querySelectorAll('.trend-range-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const range = btn.dataset.range;
                try {
                    const trendData = await api('GET', `/cases/stats?range=${range}`);
                    updateTrendChart(trendData.monthlyTrend);
                } catch (e) {
                    console.error('加载趋势数据失败:', e);
                }
            };
        });
    } catch (e) {
        console.error('加载统计数据失败:', e);
    }
}

function setupCharts(statsData) {
    const typeCtx = document.getElementById('caseTypeChart');
    if (typeCtx) {
        const existingChart = Chart.getChart(typeCtx);
        if (existingChart) existingChart.destroy();

        const typeDist = statsData?.typeDistribution || [];
        const labels = typeDist.map(t => t.name || t.type);
        const values = typeDist.map(t => t.count);
        const typeKeys = typeDist.map(t => t.type || '');

        new Chart(typeCtx, {
            type: 'doughnut',
            data: {
                labels: labels.length ? labels : ['刑事案件', '民事案件', '交通事故', '网络安全', '毒品案件', '经济犯罪', '其他'],
                datasets: [{
                    data: values.length ? values : [35, 15, 20, 12, 8, 7, 3],
                    backgroundColor: ['#1e40af', '#3b82f6', '#10b981', '#f59e0b', '#8b5cf6', '#ec4899', '#64748b']
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { position: 'right' } },
                onClick: (evt, elements) => {
                    if (elements.length > 0) {
                        const idx = elements[0].index;
                        const typeKey = typeKeys.length ? typeKeys[idx] : '';
                        if (typeKey) navigateToLibrary(null, false, typeKey);
                    }
                },
                onHover: (evt, elements) => {
                    evt.native.target.style.cursor = elements.length > 0 ? 'pointer' : 'default';
                }
            }
        });
    }

    const monthlyCtx = document.getElementById('monthlyChart');
    if (monthlyCtx) {
        const existingChart = Chart.getChart(monthlyCtx);
        if (existingChart) existingChart.destroy();

        const monthly = statsData?.monthlyTrend || [];
        const mLabels = monthly.map(m => m.month || m);
        const uploadData = monthly.map(m => m.uploadCount ?? m.count ?? 0);
        const approveData = monthly.map(m => m.approveCount ?? 0);

        new Chart(monthlyCtx, {
            type: 'line',
            data: {
                labels: mLabels.length ? mLabels : ['1月', '2月', '3月', '4月', '5月', '6月'],
                datasets: [
                    {
                        label: '案例上传',
                        data: uploadData.length ? uploadData : [65, 78, 90, 85, 105, 120],
                        borderColor: '#3b82f6',
                        backgroundColor: 'rgba(59, 130, 246, 0.08)',
                        fill: true,
                        tension: 0.4,
                        pointRadius: 4,
                        pointHoverRadius: 6,
                        pointBackgroundColor: '#3b82f6',
                        borderWidth: 2,
                    },
                    {
                        label: '审核入库',
                        data: approveData.length ? approveData : [50, 60, 75, 70, 90, 100],
                        borderColor: '#10b981',
                        backgroundColor: 'rgba(16, 185, 129, 0.08)',
                        fill: true,
                        tension: 0.4,
                        pointRadius: 4,
                        pointHoverRadius: 6,
                        pointBackgroundColor: '#10b981',
                        borderWidth: 2,
                    }
                ]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: {
                        display: true,
                        position: 'bottom',
                        labels: {
                            color: '#94a3b8',
                            usePointStyle: true,
                            pointStyle: 'circle',
                            padding: 16,
                            font: { size: 12 }
                        }
                    },
                    tooltip: {
                        backgroundColor: 'rgba(15, 23, 60, 0.9)',
                        titleColor: '#e2e8f0',
                        bodyColor: '#94a3b8',
                        borderColor: 'rgba(255,255,255,0.1)',
                        borderWidth: 1,
                        cornerRadius: 8,
                        padding: 10,
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        grid: { color: 'rgba(255,255,255,0.05)' },
                        ticks: { color: '#94a3b8', font: { size: 11 } }
                    },
                    x: {
                        grid: { color: 'rgba(255,255,255,0.05)' },
                        ticks: { color: '#94a3b8', font: { size: 11 } }
                    }
                }
            }
        });
    }
}

function updateTrendChart(monthlyTrend) {
    const monthlyCtx = document.getElementById('monthlyChart');
    if (!monthlyCtx) return;
    const chart = Chart.getChart(monthlyCtx);
    if (!chart) return;

    const mLabels = monthlyTrend.map(m => m.month || m);
    const uploadData = monthlyTrend.map(m => m.uploadCount ?? m.count ?? 0);
    const approveData = monthlyTrend.map(m => m.approveCount ?? 0);

    chart.data.labels = mLabels;
    chart.data.datasets[0].data = uploadData;
    chart.data.datasets[1].data = approveData;
    chart.update();
}

// ============ 文件上传 ============
// 存储待上传的文件列表
const pendingFiles = [];

function handleFiles(files) {
    const queueList = document.getElementById('queue-list');
    if (!queueList) return;

    Array.from(files).forEach(file => {
        if (file.size > 100 * 1024 * 1024) {
            showToast(`文件 ${file.name} 超过100MB限制`, 'error');
            return;
        }
        
        // 如果是文本类文件，尝试自动提取内容填充表单
        const ext = file.name.split('.').pop().toLowerCase();
        if (['txt', 'md'].includes(ext)) {
            extractTextFromFile(file);
        } else if (ext === 'docx') {
            // 简单提示，复杂解析需要引入 mammoth.js
            showToast('已添加 Word 文件，建议手动复制内容以确保格式准确', 'info');
        }

        // 添加到待上传列表
        pendingFiles.push(file);

        const queueItem = document.createElement('div');
        queueItem.className = 'queue-item';
        queueItem.innerHTML = `
            <i class="fas fa-file"></i>
            <div class="queue-info">
                <h4>${file.name}</h4>
                <p>${formatFileSize(file.size)}</p>
            </div>
            <div class="queue-actions">
                <button onclick="removePendingFile(this)" style="background:none;border:none;color:var(--danger-color,#ef4444);cursor:pointer;font-size:16px;padding:4px;" title="移除">
                    <i class="fas fa-times"></i>
                </button>
            </div>
            <i class="fas fa-check-circle" style="color: var(--success-color);"></i>
        `;
        queueList.appendChild(queueItem);
    });
    showToast(`${files.length} 个文件已添加到上传队列`);
}

// 从文本文件中提取内容并填充
async function extractTextFromFile(file) {
    const ext = file.name.split('.').pop().toLowerCase();
    
    // 对于 Word 和 PDF，调用后端接口解析
    if (['docx', 'pdf'].includes(ext)) {
        try {
            const formData = new FormData();
            formData.append('file', file);
            
            const token = localStorage.getItem('token');
            const res = await fetch(`${API}/cases/parse-file-content`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` },
                body: formData
            });
            
            const data = await res.json();
            if (data.ok) {
                fillCaseContent(data.content, data.filename);
            } else {
                showToast(data.msg || '文件解析失败', 'error');
            }
        } catch (e) {
            console.error(e);
            showToast('网络错误，无法解析文件', 'error');
        }
    } else {
        // 对于 txt/md，前端直接读取
        const reader = new FileReader();
        reader.onload = function(e) {
            fillCaseContent(e.target.result, file.name);
        };
        reader.readAsText(file, 'UTF-8');
    }
}

// 统一填充表单内容的函数
function fillCaseContent(content, filename) {
    // 1. 填充富文本编辑器
    const contentDisplay = document.getElementById('case-content-display');
    if (contentDisplay) {
        // 将纯文本转换为简单的 HTML 段落
        const htmlContent = content.split('\n').map(line => line.trim() ? `<p>${line}</p>` : '').join('');
        contentDisplay.innerHTML = htmlContent;
    }
    // 2. 如果标题为空，取第一行作为标题
    const titleInput = document.getElementById('case-title');
    if (titleInput && !titleInput.value) {
        const firstLine = content.split('\n')[0].trim();
        if (firstLine.length < 50) {
            titleInput.value = firstLine;
        }
    }
    showToast(`已从 ${filename} 导入内容`, 'success');
}

function removePendingFile(btn) {
    const queueItem = btn.closest('.queue-item');
    // 使用 DOM 元素的索引来精确定位，避免同名文件误删
    if (queueItem) {
        const allItems = Array.from(queueItem.parentElement.children);
        const idx = allItems.indexOf(queueItem);
        if (idx !== -1 && idx < pendingFiles.length) {
            pendingFiles.splice(idx, 1);
        }
        queueItem.remove();
    }
}

function formatFileSize(bytes) {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

function escapeJsSingleQuotedString(value) {
    return String(value == null ? '' : value)
        .replace(/\\/g, '\\\\')
        .replace(/'/g, "\\'")
        .replace(/\r/g, '\\r')
        .replace(/\n/g, '\\n');
}

function getCaseFileExtension(file) {
    const originalName = file && (file.originalName || file.name || '');
    const ext = (originalName.split('.').pop() || file.fileType || '').toLowerCase();
    return ext;
}

function isImageCaseFile(file) {
    return ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'].includes(getCaseFileExtension(file));
}

function getReviewPreviewAttachmentFiles(caseData) {
    return ((caseData && caseData.files) || []).filter(file => !isImageCaseFile(file));
}

function isPreviewableCaseFile(ext) {
    return ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'pdf', 'txt', 'md', 'json', 'xml', 'csv', 'doc', 'docx'].includes((ext || '').toLowerCase());
}

function buildReviewAttachmentCardsHtml(caseData, returnContext = 'reviewAttachmentList') {
    const files = getReviewPreviewAttachmentFiles(caseData);
    if (files.length === 0) {
        return `
            <div class="review-attachment-empty">
                <i class="fas fa-inbox"></i>
                <p>当前案例没有可在此处预览的文件附件</p>
                <p>图片附件请在下方图像脱敏预览区域查看</p>
            </div>
        `;
    }

    return `
        <div class="case-files-grid review-attachment-grid">
            ${files.map(file => {
                const originalName = file.originalName || file.name || '未知文件';
                const ext = getCaseFileExtension(file);
                const iconClass = getFileIconClass(originalName);
                const fileSize = Number(file.fileSize);
                const fileSizeText = Number.isFinite(fileSize) && fileSize > 0 ? formatFileSize(fileSize) : '-';
                const previewIconHtml = isPreviewableCaseFile(ext)
                    ? '<i class="fas fa-eye preview-icon" title="预览"></i>'
                    : '';

                return `
                    <div class="case-file-card" id="review-file-item-${file.id}" onclick="previewAttachment('${escapeJsSingleQuotedString(caseData.id)}', ${file.id}, '${escapeJsSingleQuotedString(originalName)}', '${escapeJsSingleQuotedString(ext)}', '${escapeJsSingleQuotedString(returnContext)}')">
                        <div class="case-file-icon">
                            <i class="fas fa-file${iconClass}"></i>
                        </div>
                        <div class="case-file-info">
                            <span class="case-file-name" title="${escapeHtml(originalName)}">${escapeHtml(originalName)}</span>
                            <span class="file-size">${fileSizeText}</span>
                        </div>
                        <div class="case-file-actions">
                            ${previewIconHtml}
                            <i class="fas fa-download" onclick="event.stopPropagation();downloadFile('${escapeJsSingleQuotedString(caseData.id)}', ${file.id}, '${escapeJsSingleQuotedString(originalName)}')" title="下载"></i>
                        </div>
                    </div>
                `;
            }).join('')}
        </div>
    `;
}

function getAttachmentDesensitizeResultMap() {
    return new Map(
        ((state.desensitizedData && state.desensitizedData.attachmentResults) || [])
            .map(item => [String(item.fileId), item])
    );
}

function getAttachmentCompareItems(caseData) {
    const resultMap = getAttachmentDesensitizeResultMap();
    return getReviewPreviewAttachmentFiles(caseData).map(file => {
        const result = resultMap.get(String(file.id)) || null;
        const originalName = file.originalName || file.name || '未知文件';
        const ext = getCaseFileExtension(file);
        return {
            file,
            result,
            fileId: file.id,
            fileName: originalName,
            fileExt: ext,
            fileSize: Number(file.fileSize) || 0,
            downloadUrl: `/api/cases/${encodeURIComponent(caseData.id)}/files/${file.id}/download?token=${encodeURIComponent(localStorage.getItem('token') || '')}`,
            desensitizedDownloadUrl: result && result.desensitizedRelativePath
                ? buildDesensitizedFileUrl(caseData.id, result.desensitizedRelativePath)
                : '',
        };
    });
}

function buildDesensitizedAttachmentPreviewUrl(caseId, relativePath, filename = '') {
    if (!caseId || !relativePath) return '';
    const token = localStorage.getItem('token') || '';
    const pathParam = encodeURIComponent(relativePath);
    const nameParam = encodeURIComponent(filename || '');
    return `/api/cases/desensitized-files/${encodeURIComponent(caseId)}/preview?path=${pathParam}&filename=${nameParam}&token=${encodeURIComponent(token)}`;
}

function buildOriginalAttachmentPreviewUrl(caseId, fileId) {
    const token = localStorage.getItem('token') || '';
    return `/api/cases/${encodeURIComponent(caseId)}/files/${fileId}/preview?token=${encodeURIComponent(token)}`;
}

function attachmentCompareStatusText(item) {
    if (!item.result) return '尚未生成脱敏副本';
    return attachmentStatusLabel(item.result);
}

function attachmentCompareStatusClass(item) {
    if (!item.result) return 'pending';
    if (item.result.error) return 'error';
    if (item.result.desensitizedRelativePath) return 'success';
    return 'pending';
}

function buildAttachmentPreviewPlaceholderHtml(message, icon = 'fa-hourglass-half') {
    return `
        <div class="attachment-compare-empty">
            <i class="fas ${icon}"></i>
            <p>${escapeHtml(message)}</p>
        </div>
    `;
}

function buildAttachmentHighlightedHtml(content, options = {}) {
    const replacements = (options.replacements || []).filter(item => item && item.original && item.replacement);
    const side = options.side || 'original';
    const isHtml = options.isHtml === true;
    const rawHtml = isHtml ? String(content || '') : escapeHtml(String(content || ''));

    if (replacements.length === 0) {
        return rawHtml || (isHtml ? '<p>暂无内容</p>' : '暂无内容');
    }

    if (side === 'desensitized') {
        return applyHighlightsToHTML(
            rawHtml,
            replacements,
            'replacement',
            'desensitized-highlight',
            'original'
        );
    }

    return applyHighlightsToHTML(
        rawHtml,
        replacements,
        'original',
        'desensitized-original',
        'replacement'
    );
}

function buildAttachmentInlinePreviewHtml(preview, options = {}) {
    const filename = options.filename || '附件';
    const downloadUrl = options.downloadUrl || '';
    const replacements = options.replacements || [];
    const side = options.side || 'original';
    if (!preview) {
        return buildAttachmentPreviewPlaceholderHtml('暂无可预览内容', 'fa-file-alt');
    }
    if (preview.type === 'html') {
        const highlightedHtml = buildAttachmentHighlightedHtml(preview.content || '', {
            replacements,
            side,
            isHtml: true
        });
        return `
            <div class="attachment-inline-preview text-preview-container word-preview-container">
                <div class="word-preview-content attachment-preview-highlight-content">${highlightedHtml || '<p>暂无内容</p>'}</div>
            </div>
        `;
    }
    if (preview.type === 'text') {
        const rawContent = String(preview.content || '');
        const truncatedRaw = rawContent.length > 50000
            ? rawContent.substring(0, 50000) + '\n\n... (内容过长已截断)'
            : rawContent;
        const highlightedText = buildAttachmentHighlightedHtml(truncatedRaw, {
            replacements,
            side,
            isHtml: false
        });
        return `
            <div class="attachment-inline-preview text-preview-container">
                <pre class="attachment-preview-highlight-content">${highlightedText || '暂无内容'}</pre>
            </div>
        `;
    }
    if (preview.type === 'pdf') {
        return `
            <div class="attachment-inline-preview pdf-preview-container">
                <iframe src="${preview.url}" title="${escapeHtml(filename)}"></iframe>
            </div>
        `;
    }
    if (preview.type === 'image') {
        return `
            <div class="attachment-inline-preview attachment-inline-image">
                <img src="${preview.url}" alt="${escapeHtml(filename)}">
            </div>
        `;
    }
    return `
        <div class="attachment-compare-empty">
            <i class="fas fa-file-download"></i>
            <p>当前附件暂不支持在线预览</p>
            ${downloadUrl ? `<a class="btn btn-sm btn-outline" href="${downloadUrl}" target="_blank">下载文件</a>` : ''}
        </div>
    `;
}

async function fetchAttachmentPreviewPayload(url) {
    const response = await fetch(url);
    const contentType = response.headers.get('content-type') || '';

    if (!response.ok) {
        let message = '加载附件预览失败';
        if (contentType.includes('application/json')) {
            try {
                const errorData = await response.json();
                message = errorData.msg || errorData.message || message;
            } catch (e) {
                // ignore json parse error
            }
        }
        throw new Error(message);
    }

    if (contentType.includes('application/json')) {
        const data = await response.json();
        if (data.ok === false) {
            throw new Error(data.msg || '加载附件预览失败');
        }
        return data;
    }

    if (contentType.includes('application/pdf')) {
        return { ok: true, type: 'pdf', url };
    }

    if (contentType.startsWith('image/')) {
        return { ok: true, type: 'image', url };
    }

    return { ok: true, type: 'unsupported', url };
}

async function renderAttachmentComparePane(containerId, loader) {
    const container = document.getElementById(containerId);
    if (!container) return;

    container.innerHTML = buildAttachmentPreviewPlaceholderHtml('预览加载中...', 'fa-spinner');
    try {
        const preview = await loader();
        container.innerHTML = buildAttachmentInlinePreviewHtml(preview, {
            filename: container.dataset.filename || '',
            downloadUrl: container.dataset.downloadUrl || '',
            replacements: (state.desensitizedData && state.desensitizedData.replacements) || [],
            side: container.dataset.side || 'original'
        });
    } catch (e) {
        container.innerHTML = buildAttachmentPreviewPlaceholderHtml(e.message || '加载附件预览失败', 'fa-exclamation-circle');
    }
}

function buildAttachmentCompareCardHtml(item) {
    const processLabel = item.result ? attachmentProcessLabel(item.result) : '待处理';
    const statusText = attachmentCompareStatusText(item);
    const replaceCount = Number(item.result && item.result.replaceCount) || 0;
    const sizeText = item.fileSize > 0 ? formatFileSize(item.fileSize) : '-';
    const statusClass = attachmentCompareStatusClass(item);
    const desensitizedHint = item.result && item.result.desensitizedRelativePath
        ? '右侧展示脱敏后的文档'
        : '该附件暂未生成脱敏副本，暂不可进行左右对比';

    return `
        <div class="attachment-compare-card" id="attachment-compare-card-${item.fileId}">
            <div class="attachment-compare-card-header">
                <div class="attachment-compare-title-group">
                    <span class="attach-icon"><i class="fas fa-file-${attachmentFileIcon(item.fileExt)}"></i></span>
                    <div class="attachment-compare-title-main">
                        <div class="attach-name" title="${escapeHtml(item.fileName)}">${escapeHtml(item.fileName)}</div>
                        <div class="attachment-compare-subtitle">
                            <span>${escapeHtml(item.fileExt.toUpperCase() || 'FILE')}</span>
                            <span>${escapeHtml(sizeText)}</span>
                            <span>${escapeHtml(processLabel)}</span>
                            <span>替换 ${replaceCount} 处</span>
                        </div>
                    </div>
                </div>
                <div class="attachment-compare-actions">
                    <span class="attachment-compare-status ${statusClass}">${escapeHtml(statusText)}</span>
                    <a class="btn btn-sm btn-outline" href="${item.downloadUrl}" target="_blank">
                        <i class="fas fa-download"></i> 下载原件
                    </a>
                    ${item.desensitizedDownloadUrl ? `
                        <a class="btn btn-sm btn-outline" href="${item.desensitizedDownloadUrl}" target="_blank">
                            <i class="fas fa-file-download"></i> 下载脱敏副本
                        </a>
                    ` : ''}
                </div>
            </div>
            <div class="attachment-compare-body">
                <div class="attachment-compare-side">
                    <div class="attachment-compare-side-head">
                        <div class="attachment-compare-label"><i class="fas fa-file-alt"></i> 原始附件</div>
                        <div class="attachment-compare-tip">左侧展示原始附件内容</div>
                    </div>
                    <div class="attachment-compare-preview" id="attachment-original-preview-${item.fileId}" data-side="original" data-filename="${escapeHtml(item.fileName)}" data-download-url="${item.downloadUrl}">
                        ${buildAttachmentPreviewPlaceholderHtml('预览加载中...', 'fa-spinner')}
                    </div>
                </div>
                <div class="attachment-doc-divider"><i class="fas fa-arrow-right"></i></div>
                <div class="attachment-compare-side">
                    <div class="attachment-compare-side-head">
                        <div class="attachment-compare-label success"><i class="fas fa-shield-alt"></i> 脱敏后附件</div>
                        <div class="attachment-compare-tip">${escapeHtml(desensitizedHint)}</div>
                    </div>
                    <div class="attachment-compare-preview" id="attachment-desensitized-preview-${item.fileId}" data-side="desensitized" data-filename="${escapeHtml(item.fileName)}" data-download-url="${item.desensitizedDownloadUrl}">
                        ${item.result && item.result.desensitizedRelativePath
                            ? buildAttachmentPreviewPlaceholderHtml('预览加载中...', 'fa-spinner')
                            : buildAttachmentPreviewPlaceholderHtml('该附件暂未生成脱敏副本，暂不可进行左右对比', 'fa-shield-alt')}
                    </div>
                </div>
            </div>
        </div>
    `;
}

function buildAttachmentCompareModalHtml(caseData) {
    const items = getAttachmentCompareItems(caseData);
    if (items.length === 0) {
        return `
            <div class="attachment-compare-modal">
                ${buildAttachmentPreviewPlaceholderHtml('当前案例暂无可进行附件脱敏预览的文件附件', 'fa-inbox')}
            </div>
        `;
    }

    return `
        <div class="attachment-compare-modal">
            <div class="attachment-compare-toolbar">
                <div class="attachment-compare-summary">
                    <i class="fas fa-columns"></i>
                    <span>左侧展示原始附件，右侧展示脱敏后的文档</span>
                </div>
                <div class="attachment-compare-count">共 ${items.length} 个文件附件</div>
            </div>
            <div class="attachment-compare-list">
                ${items.map(item => buildAttachmentCompareCardHtml(item)).join('')}
            </div>
        </div>
    `;
}

async function loadAttachmentComparePreviews(caseData) {
    const items = getAttachmentCompareItems(caseData);
    await Promise.all(items.map(async item => {
        await renderAttachmentComparePane(
            `attachment-original-preview-${item.fileId}`,
            () => fetchAttachmentPreviewPayload(buildOriginalAttachmentPreviewUrl(caseData.id, item.fileId))
        );

        if (item.result && item.result.desensitizedRelativePath) {
            await renderAttachmentComparePane(
                `attachment-desensitized-preview-${item.fileId}`,
                () => fetchAttachmentPreviewPayload(
                    buildDesensitizedAttachmentPreviewUrl(caseData.id, item.result.desensitizedRelativePath, item.fileName)
                )
            );
        }
    }));
}

function getAttachmentPreviewCloseHandler(caseId, returnContext = 'caseDetail') {
    if (returnContext === 'reviewAttachmentList') {
        return () => openReviewAttachmentPreviewModal(caseId);
    }
    if (returnContext === 'caseDetail') {
        return () => viewCase(caseId);
    }
    return null;
}

function openReviewAttachmentPreviewModal(caseId = null) {
    const targetCaseId = caseId || (state.currentPreviewCase && state.currentPreviewCase.id);
    if (!targetCaseId) {
        showToast('请先选择案例', 'error');
        return;
    }

    const caseData = state.pendingCases.find(item => item.id === targetCaseId) || state.currentPreviewCase;
    if (!caseData) {
        showToast('未找到当前案例附件信息', 'error');
        return;
    }

    showModal(
        '附件脱敏预览',
        buildAttachmentCompareModalHtml(caseData),
        'xl',
        () => loadAttachmentComparePreviews(caseData)
    );
}

// ============ 附件预览和下载 ============
async function previewAttachment(caseId, fileId, filename, ext, returnContext = 'caseDetail') {
    // 保存当前案件ID，关闭预览时需要返回
    _currentCaseId = caseId;
    const onClose = getAttachmentPreviewCloseHandler(caseId, returnContext);
    const token = localStorage.getItem('token') || '';
    const tokenParam = `?token=${encodeURIComponent(token)}`;

    const imageExts = ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'];
    const pdfExts = ['pdf'];
    const textExts = ['txt', 'md', 'json', 'xml', 'csv'];
    const wordExts = ['doc', 'docx'];

    if (imageExts.includes(ext.toLowerCase())) {
        // 图像预览 - 获取该案例所有图片以支持左右切换
        try {
            const res = await api('GET', `/cases/${caseId}/images`);
            const images = res.images || [];
            const currentIndex = images.findIndex(img => img.id === fileId);
            
            // 构建预览列表，优先使用脱敏后的图片
            const imageList = images.map(img => ({
                src: img.desensitizedUrl || img.url,  // 优先使用脱敏后的URL
                title: img.fileName,
                isDesensitized: img.isDesensitized
            }));

            if (imageList.length > 0) {
                const index = currentIndex >= 0 ? currentIndex : 0;
                previewImage(imageList[index].src, imageList[index].title, imageList, index, onClose);
            }
        } catch (e) {
            // 如果获取列表失败，回退到单张预览
            const imgUrl = `/api/cases/${caseId}/files/${fileId}/preview${tokenParam}`;
            previewImage(imgUrl, filename, null, 0, onClose);
        }
    } else if (pdfExts.includes(ext.toLowerCase())) {
        // PDF预览 - 使用 preview API
        const pdfUrl = `/api/cases/${caseId}/files/${fileId}/preview${tokenParam}`;
        showModal(`预览: ${filename}`, `
            <div class="attachment-preview-modal">
                <div class="pdf-preview-container">
                    <iframe src="${pdfUrl}" width="100%" height="100%"></iframe>
                </div>
            </div>
        `, 'xl', null, onClose);
    } else if (textExts.includes(ext.toLowerCase())) {
        // 文本预览
        try {
            const response = await fetch(`/api/cases/${caseId}/files/${fileId}/preview${tokenParam}`);
            const data = await response.json();
            if (data.ok && data.type === 'text') {
                const escapedContent = escapeHtml(data.content || '');
                const truncated = escapedContent.length > 50000 ? escapedContent.substring(0, 50000) + '\n\n... (内容过长已截断)' : escapedContent;
                showModal(`预览: ${filename}`, `
                    <div class="attachment-preview-modal">
                        <div class="text-preview-container">
                            <pre>${truncated}</pre>
                        </div>
                    </div>
                `, 'xl', null, onClose);
            } else {
                showToast('无法预览此文件类型', 'error');
            }
        } catch (e) {
            showToast('加载文件失败', 'error');
        }
    } else if (wordExts.includes(ext.toLowerCase())) {
        try {
            const response = await fetch(`/api/cases/${caseId}/files/${fileId}/preview${tokenParam}`);
            const data = await response.json();
            if (data.ok && data.type === 'html') {
                showModal(`预览: ${filename}`, `
                    <div class="attachment-preview-modal">
                        <div class="text-preview-container word-preview-container">
                            <div class="word-preview-content">${data.content || '<p>暂无内容</p>'}</div>
                        </div>
                    </div>
                `, 'xl', null, onClose);
            } else {
                showToast('无法预览此 Word 文件', 'error');
            }
        } catch (e) {
            showToast('加载 Word 文件失败', 'error');
        }
    } else {
        // 不支持预览，提示下载
        showModal('文件预览', `
            <div class="attachment-preview-modal">
                <div class="unsupported-preview">
                    <i class="fas fa-file-alt"></i>
                    <h3>${filename}</h3>
                    <p>此文件类型不支持在线预览</p>
                    <button class="btn btn-primary" onclick="downloadFile('${caseId}', ${fileId}, '${filename}')">
                        <i class="fas fa-download"></i> 下载文件
                    </button>
                </div>
            </div>
        `, 'lg', null, onClose);
    }
}


function downloadFile(caseId, fileId, filename) {
    const token = localStorage.getItem('token') || '';
    const a = document.createElement('a');
    a.href = `/api/cases/${caseId}/files/${fileId}/download?token=${encodeURIComponent(token)}`;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
}

// ============ 案例上传 ============
async function uploadCase() {
    const token = localStorage.getItem('token');
    if (!token) {
        showToast('登录已过期，请重新登录', 'error');
        setTimeout(() => window.location.href = 'login.html', 1500);
        return;
    }

    const title = document.getElementById('case-title').value.trim();
    const type = document.getElementById('case-type').value;

    if (!title || !type) {
        showToast('请填写必填项', 'error');
        return;
    }

    try {
        // 获取案例内容（支持富文本和纯文本两种模式）
        const contentDisplay = document.getElementById('case-content-display');
        const contentTextarea = document.getElementById('case-content');
        let content = '';
        
        if (contentDisplay && contentDisplay.innerHTML.trim() && contentDisplay.innerHTML !== '<br>') {
            // 使用富文本编辑器内容，但移除导入标记和结束标记
            content = cleanImportedContent(contentDisplay.innerHTML);
        } else if (contentTextarea) {
            // 使用纯文本输入
            content = contentTextarea.value.trim();
        }

        // 使用 FormData 同时发送文本字段和文件
        const formData = new FormData();
        formData.append('title', title);
        formData.append('type', type);
        formData.append('location', document.getElementById('case-location').value.trim());
        formData.append('date', document.getElementById('case-date').value);
        formData.append('description', document.getElementById('case-description').value.trim());
        formData.append('keywords', document.getElementById('case-keywords').value.trim());
        formData.append('content', content);

        // 添加待上传的文件
        pendingFiles.forEach(file => {
            formData.append('files', file);
        });

        console.log('正在上传案例，Token:', token.substring(0, 10) + '...'); // 调试日志
        const res = await fetch(`${API}/cases/`, {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${token}` },
            body: formData  // 不设置 Content-Type，浏览器自动设置 multipart boundary
        });

        const data = await res.json();
        if (!res.ok || data.ok === false) {
            throw new Error(data.msg || '上传失败');
        }

        const fileCount = data.uploadedFiles || 0;
        showModal('上传成功', `
            <div class="modal-success-content">
                <div class="modal-success-icon">
                    <i class="fas fa-check"></i>
                </div>
                <h3 class="modal-success-title">案例上传成功</h3>
                <p class="modal-success-desc">
                    案例已提交，等待管理员审核入库${fileCount > 0 ? `<br>${fileCount} 个附件已保存` : ''}
                </p>
            </div>
            <div class="form-actions" style="justify-content:center;margin-top:20px;">
                <button class="btn btn-primary" onclick="closeModal()">我知道了</button>
            </div>
        `);
        resetForm();
    } catch (e) {
        showToast(e.message || '上传失败', 'error');
    }
}

// ============ 文档导入 ============
async function handleDocImport(input) {
    const file = input.files[0];
    if (!file) return;

    const ext = file.name.split('.').pop().toLowerCase();
    const allowedExts = ['pdf', 'doc', 'docx'];
    if (!allowedExts.includes(ext)) {
        showToast('仅支持 PDF、Word (.doc/.docx) 格式', 'error');
        input.value = '';
        return;
    }

    const maxSize = 50 * 1024 * 1024; // 50MB
    if (file.size > maxSize) {
        showToast('文件大小不能超过 50MB', 'error');
        input.value = '';
        return;
    }

    showToast('正在解析文档，请稍候...', 'info');

    try {
        const formData = new FormData();
        formData.append('file', file);

        const token = localStorage.getItem('token');
        const res = await fetch(`${API}/cases/import-document`, {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${token}` },
            body: formData
        });

        const data = await res.json();
        
        if (!res.ok || !data.ok) {
            throw new Error(data.msg || '文档解析失败');
        }

        const contentDisplay = document.getElementById('case-content-display');
        if (contentDisplay) {
            // 追加 HTML 内容
            const importMarker = `<div style="margin: 10px 0; padding: 8px 12px; background: rgba(59, 130, 246, 0.1); border-left: 3px solid var(--accent-blue); border-radius: 4px; font-size: 12px; color: var(--text-secondary);"><i class="fas fa-file-import"></i> 从 "${data.filename}" 导入 · ${data.charCount} 字符</div>`;
            
            // 如果已有内容，添加分隔
            if (contentDisplay.innerHTML.trim() && contentDisplay.innerHTML !== '<br>') {
                contentDisplay.innerHTML += '<hr style="border: none; border-top: 1px dashed var(--border-color); margin: 15px 0;">';
            }
            
            // 添加导入标记
            contentDisplay.innerHTML += importMarker;
            
            // 添加文档内容
            contentDisplay.innerHTML += data.content;
            
            // 添加结束标记
            contentDisplay.innerHTML += `<div style="margin-top: 10px; font-size: 12px; color: var(--text-muted); text-align: right;"><i class="fas fa-check-circle"></i> 导入结束</div>`;
            
            // 滚动到底部
            contentDisplay.scrollTop = contentDisplay.scrollHeight;
        }

        showToast(`文档导入成功，共 ${data.charCount} 字符`, 'success');
    } catch (e) {
        showToast(e.message || '文档导入失败', 'error');
    } finally {
        input.value = '';
    }
}

// 清理导入标记，只保留文档内容（不保存出处和操作过程到数据库）
function cleanImportedContent(html) {
    // 移除导入标记 div（包含文件名和字符数）
    html = html.replace(/<div[^>]*class="[^"]*fas fa-file-import[^"]*"[^>]*>.*?<\/div>/gi, '');
    // 移除导入标记（兼容不同写法）
    html = html.replace(/<div[^>]*>.*?从 ".*?" 导入.*?<\/div>/gi, '');
    // 移除结束标记
    html = html.replace(/<div[^>]*>.*?导入结束.*?<\/div>/gi, '');
    // 移除分隔线
    html = html.replace(/<hr[^>]*>/gi, '');
    // 清理空白的 div 和连续的 br
    html = html.replace(/<div[^>]*>\s*<\/div>/gi, '');
    html = html.replace(/<br\s*\/?>\s*<br\s*\/?>/gi, '<br>');
    return html.trim();
}

function resetForm() {
    const ids = ['case-title', 'case-type', 'case-location', 'case-date', 'case-description', 'case-keywords'];
    ids.forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
    const queueList = document.getElementById('queue-list');
    if (queueList) queueList.innerHTML = '';
    pendingFiles.length = 0;
    const fileInput = document.getElementById('file-input');
    if (fileInput) fileInput.value = '';
    
    // 清除富文本编辑器内容
    const contentDisplay = document.getElementById('case-content-display');
    if (contentDisplay) contentDisplay.innerHTML = '';
}

// AI 自动生成模拟案件数据（真随机生成）
function autoGenerateCase() {
    // --- 随机数据生成器 ---
    const surnames = ['赵', '钱', '孙', '李', '周', '吴', '郑', '王', '冯', '陈', '褚', '卫', '蒋', '沈', '韩', '杨'];
    const names = ['伟', '芳', '娜', '敏', '静', '丽', '强', '磊', '军', '洋', '勇', '艳', '杰', '娟', '涛', '明'];
    const cities = ['北京', '上海', '广州', '深圳', '杭州', '成都', '武汉', '南京', '西安', '重庆'];
    const districts = ['朝阳', '海淀', '浦东', '天河', '南山', '西湖', '武侯', '江汉', '玄武', '雁塔'];
    const streets = ['建国路', '世纪大道', '珠江新城', '科技园', '文三路', '天府大道', '解放路', '中山路'];
    
    const rand = (arr) => arr[Math.floor(Math.random() * arr.length)];
    const randNum = (min, max) => Math.floor(Math.random() * (max - min + 1)) + min;
    
    const generateName = () => rand(surnames) + rand(names);
    const generatePhone = () => `1${rand(['3', '5', '7', '8'])}${String(randNum(100000000, 999999999))}`;
    const generateIdCard = () => {
        const area = randNum(110000, 650000);
        const birth = `${randNum(1970, 2000)}${String(randNum(1, 12)).padStart(2, '0')}${String(randNum(1, 28)).padStart(2, '0')}`;
        return `${area}${birth}${randNum(100, 999)}${randNum(0, 9)}`;
    };
    const generatePlate = () => {
        const provinces = ['京', '沪', '粤', '浙', '苏', '川', '鄂', '鲁'];
        return `${rand(provinces)}${String.fromCharCode(65 + randNum(0, 25))}·${String(randNum(10000, 99999))}`;
    };
    const generateAddress = () => `${rand(cities)}${rand(districts)}${rand(streets)}${randNum(1, 200)}号`;

    // --- 案件模板 ---
    const templates = [
        {
            type: 'criminal',
            title: `关于“${randNum(1, 12)}·${randNum(1, 28)}”特大跨境电信网络诈骗案的侦查报告`,
            contentTemplate: (p) => `<p><strong>一、 涉案人员与组织架构</strong></p>
            <ul><li><strong>主犯：</strong>${p.suspect1}（男，${randNum(25, 45)}岁，身份证号：${p.id1}），负责团伙整体运作及资金清洗。</li>
            <li><strong>技术主管：</strong>${p.suspect2}（男，${randNum(20, 35)}岁），负责维护虚假投资平台及GOIP设备调试。</li>
            <li><strong>话务组成员：</strong>${p.suspect3}、${p.suspect4}等12人，统一居住在${p.address1}附近某出租屋内。</li></ul>
            <p><strong>二、 案情摘要与作案手法</strong></p>
            <p>2024年${randNum(1, 12)}月${randNum(1, 28)}日，受害人${p.victim}报案称被拉入“内部投资群”。嫌疑人利用AI换脸技术与受害人视频通话获取信任，诱导其转账人民币${randNum(10, 100)}万元至对公账户。</p>
            <p><strong>三、 侦查过程与证据固定</strong></p>
            <p>专案组调取了案发地周边监控，锁定嫌疑车辆为一辆黑色奥迪A6L（车牌：${p.plate1}）。经网安支队技术反制，发现该平台服务器位于境外。收网行动中，现场扣押作案手机${randNum(20, 50)}部、笔记本电脑${randNum(5, 10)}台。</p>`,
            keywords: '电信诈骗, GOIP, 资金穿透, AI换脸, 电子取证',
            description: '本案深度还原了新型电诈团伙的组织架构，重点展示了从资金流向追踪到物理位置锁定的全链条侦查思维。'
        },
        {
            type: 'traffic',
            title: `${rand(cities)}高速“${randNum(1, 12)}·${randNum(1, 28)}”多车连环相撞事故现场勘查与责任认定`,
            contentTemplate: (p) => `<p><strong>一、 事故车辆与当事人信息</strong></p>
            <ul><li><strong>肇事车辆：</strong>重型半挂牵引车（${p.plate1}），驾驶员${p.suspect1}（男，${randNum(30, 50)}岁，驾龄${randNum(5, 20)}年）。</li>
            <li><strong>受损车辆：</strong>白色大众帕萨特（${p.plate2}），驾驶员${p.victim}（女，${randNum(25, 40)}岁）；蓝色比亚迪秦（${p.plate3}）等共6车。</li></ul>
            <p><strong>二、 现场环境与痕迹检验</strong></p>
            <p>事发时天气为浓雾，能见度不足30米。路面潮湿，摩擦系数测定为0.45。现场勘查发现，肇事货车制动拖印长达${randNum(20, 60)}米，且存在明显的ABS点刹痕迹。</p>
            <p><strong>三、 鉴定结论与责任划分</strong></p>
            <p>经司法鉴定，肇事货车右前轮制动分泵存在漏油现象。结合行车记录仪数据，认定${p.suspect1}疲劳驾驶（连续驾驶超4小时）且未保持安全车距，负事故主要责任。</p>`,
            keywords: '交通事故, 痕迹检验, 制动鉴定, 疲劳驾驶, 现场绘图',
            description: '典型的恶劣天气下多车相撞事故，涵盖了车辆安全技术检验、人体损伤程度鉴定及复杂路况下的责任认定逻辑。'
        },
        {
            type: 'criminal',
            title: `${rand(cities)}${rand(districts)}小区“${randNum(1, 12)}·${randNum(1, 28)}”入室盗窃案现场重建分析报告`,
            contentTemplate: (p) => `<p><strong>一、 现场环境与入口分析</strong></p>
            <p>案发地为老旧小区，无电梯。嫌疑人通过北侧厨房窗户进入，窗台距地面2.5米。现场提取到一枚残缺的耐克运动鞋印（尺码42），并在窗框内侧发现微量红色油漆转移痕迹。</p>
            <p><strong>二、 涉案物品与损失清单</strong></p>
            <ul><li><strong>被盗财物：</strong>周大福金项链一条（重25克）、现金人民币${randNum(5000, 20000)}元、苹果iPhone 15 Pro Max一部（序列号：F2L${randNum(100000, 999999)}）。</li>
            <li><strong>作案工具：</strong>现场遗留一把十字螺丝刀，手柄处提取到嫌疑人${p.suspect1}的DNA生物检材。</li></ul>
            <p><strong>三、 视频侦查与抓捕经过</strong></p>
            <p>调取小区及周边“天网”监控，发现一名身穿深色雨衣的男子于凌晨2:15分离开现场。通过人脸识别系统比对，锁定有盗窃前科人员${p.suspect1}。${randNum(1, 28)}日在某网吧将其抓获，并追回全部赃物。</p>`,
            keywords: '入室盗窃, 现场重建, DNA检验, 视频追踪, 痕迹比对',
            description: '侧重于刑事科学技术在微量物证提取中的应用，展示了如何通过现场足迹、工具痕迹与视频监控的结合实现快速破案。'
        }
    ];

    // --- 执行生成 ---
    const template = templates[Math.floor(Math.random() * templates.length)];
    const persons = {
        suspect1: generateName(),
        suspect2: generateName(),
        suspect3: generateName(),
        suspect4: generateName(),
        victim: generateName(),
        id1: generateIdCard(),
        phone1: generatePhone(),
        plate1: generatePlate(),
        plate2: generatePlate(),
        plate3: generatePlate(),
        address1: generateAddress()
    };

    const date = new Date().toISOString().split('T')[0];

    // 填充表单
    document.getElementById('case-title').value = template.title;
    document.getElementById('case-type').value = template.type;
    document.getElementById('case-location').value = persons.address1;
    document.getElementById('case-date').value = date;
    
    // 填充富文本编辑器（传入随机生成的个人信息）
    const contentDisplay = document.getElementById('case-content-display');
    if (contentDisplay) contentDisplay.innerHTML = template.contentTemplate(persons);
    
    document.getElementById('case-description').value = template.description;
    document.getElementById('case-keywords').value = template.keywords;

    showToast('AI 已为您生成高仿真卷宗级案例数据（含完整敏感信息）', 'success');
}

// ============ 脱敏预览 ============
async function renderPreviewList() {
    try {
        const data = await api('GET', '/cases/pending');
        state.pendingCases = data.cases || [];
        const previewList = document.getElementById('preview-list');
        if (!previewList) return;

        previewList.innerHTML = state.pendingCases.map((c, i) => `
            <div class="preview-item ${i === 0 ? 'active' : ''}" data-id="${c.id}" onclick="selectPreviewCase('${c.id}')">
                <h4>${c.title}</h4>
                <p><i class="fas fa-user" style="margin-right:4px;font-size:12px;"></i>上传人: ${c.uploader || '未知'}</p>
                <p><i class="fas fa-clock" style="margin-right:4px;font-size:12px;"></i>时间: ${c.uploadTime || '未知'}</p>
            </div>
        `).join('');

        if (state.pendingCases.length > 0) {
            selectPreviewCase(state.pendingCases[0].id);
        } else {
            const previewDocument = document.getElementById('preview-document');
            if (previewDocument) {
                previewDocument.innerHTML = `
                    <div class="document-placeholder">
                        <i class="fas fa-check-circle" style="font-size:48px;color:var(--success-color);"></i>
                        <p>所有案例均已处理完毕</p>
                    </div>
                `;
            }
        }
    } catch (e) {
        console.error('加载待审核案例失败:', e);
    }
}

function selectPreviewCase(caseId) {
    state.currentPreviewCase = state.pendingCases.find(c => c.id === caseId);
    state.desensitizedData = null; // 重置脱敏结果
    // 清理图像脱敏面板
    const imagePanel = document.getElementById('image-desensitize-panel');
    const imageContainer = document.getElementById('image-comparison-container');
    const imageCount = document.getElementById('image-count');
    state.previewImageResults = [];
    if (imagePanel) imagePanel.style.display = 'none';
    if (imageContainer) imageContainer.innerHTML = '';
    if (imageCount) imageCount.textContent = '0 张图像';
    document.querySelectorAll('.preview-item').forEach(item => {
        item.classList.toggle('active', item.dataset.id === caseId);
    });

    const previewDocument = document.getElementById('preview-document');
    if (state.currentPreviewCase && previewDocument) {
        const c = state.currentPreviewCase;
        previewDocument.innerHTML = `
            <div class="document-content">
                <h2>${c.title}</h2>
                <div class="document-meta">
                    <span>编号: ${c.id}</span>
                    <span>类型: ${c.typeName}</span>
                    <span>地点: ${c.location}</span>
                    <span>时间: ${c.date}</span>
                </div>
                <hr>
                <div class="document-body">
                    <pre>${c.content || '暂无内容'}</pre>
                </div>
            </div>
        `;
        // 重置审核工具栏状态；附件处理必须等正文预览生成后再启用。
        updatePreviewActionButtons();
        renderPreviewCaseImagePanel();
    }
}

function buildPreviewImageResults(caseData) {
    const imageExts = ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'tiff'];
    return ((caseData && caseData.files) || [])
        .filter(file => {
            const originalName = file.originalName || file.name || '';
            const ext = (originalName.split('.').pop() || file.fileType || '').toLowerCase();
            return imageExts.includes(ext);
        })
        .map((file, index) => ({
            fileId: file.id,
            displayName: `图片${index + 1}`,
            originalName: file.originalName || file.name || '图片附件',
            desensitizedPath: '',
            desensitizedUrl: '',
            detectedRegions: [],
            processMethod: 'preview_only',
            fallbackUsed: false
        }));
}

function getImageDisplayName(result, index) {
    return (result && result.displayName) || `图片${index + 1}`;
}

function showProcessingOverlay(message = 'AI 智能脱敏处理中...') {
    const overlay = document.getElementById('desensitizing-overlay');
    const text = document.querySelector('#desensitizing-overlay .desensitizing-text');
    if (text) text.textContent = message;
    if (overlay) overlay.style.display = 'flex';
}

function hideProcessingOverlay() {
    const overlay = document.getElementById('desensitizing-overlay');
    const text = document.querySelector('#desensitizing-overlay .desensitizing-text');
    if (overlay) overlay.style.display = 'none';
    if (text) text.textContent = 'AI 智能脱敏处理中...';
}

function setDesensitizeToolbarDisabled(disabled) {
    document.querySelectorAll('.desensitize-toolbar .btn-tool').forEach(btn => {
        btn.disabled = disabled;
        btn.setAttribute('aria-disabled', disabled ? 'true' : 'false');
    });
}

function setDesensitizeInlineStatus(index, message = 'AI生图中') {
    const status = document.getElementById(`desensitize-status-${index}`);
    const text = document.getElementById(`desensitize-status-text-${index}`);
    if (text) text.textContent = message;
    if (status) status.style.display = 'inline-flex';
}

function hideDesensitizeInlineStatus(index) {
    const status = document.getElementById(`desensitize-status-${index}`);
    const text = document.getElementById(`desensitize-status-text-${index}`);
    if (status) status.style.display = 'none';
    if (text) text.textContent = 'AI生图中';
}

function imageResultReadyForApprove(result) {
    if (!result || result.error) return false;
    if (result.processMethod === 'preview_only' || result.processMethod === 'no_sensitive_target') return false;
    return Boolean(result.desensitizedUrl || result.desensitizedPath || result.desensitizedRelativePath);
}

function mergeImageResultsByFileId(existingResults, incomingResults) {
    const incomingMap = new Map((incomingResults || []).map(item => [String(item.fileId), item]));
    const merged = (existingResults || []).map(item => {
        const incoming = incomingMap.get(String(item.fileId));
        if (!incoming) return item;
        incomingMap.delete(String(item.fileId));
        const next = { ...item, ...incoming };
        next.includeOnApprove = imageResultReadyForApprove(next);
        return next;
    });

    incomingMap.forEach(item => {
        merged.push({
            ...item,
            includeOnApprove: imageResultReadyForApprove(item)
        });
    });

    return merged;
}

function mergeAttachmentResultsByFileId(existingResults, incomingResults) {
    const incomingMap = new Map((incomingResults || []).map(item => [String(item.fileId), item]));
    const merged = (existingResults || []).map(item => {
        const incoming = incomingMap.get(String(item.fileId));
        if (!incoming) return item;
        incomingMap.delete(String(item.fileId));
        return { ...item, ...incoming };
    });

    incomingMap.forEach(item => merged.push(item));
    return merged;
}

function ensureDesensitizedDataForImagePreview() {
    if (!state.desensitizedData) {
        const c = state.currentPreviewCase || {};
        state.desensitizedData = {
            content: c.content || '',
            description: c.description || '',
            title: c.title || '',
            location: c.location || '',
            replacements: [],
            attachmentResults: [],
            imageResults: []
        };
    }
    if (!Array.isArray(state.desensitizedData.replacements)) state.desensitizedData.replacements = [];
    if (!Array.isArray(state.desensitizedData.attachmentResults)) state.desensitizedData.attachmentResults = [];
    if (!Array.isArray(state.desensitizedData.imageResults)) state.desensitizedData.imageResults = [];
    return state.desensitizedData;
}

function mergeReplacementResults(existing, incoming) {
    const merged = [...(existing || [])];
    const seen = new Set(merged.map(item => `${item.type}|${item.field}|${item.original}|${item.replacement}`));
    (incoming || []).forEach(item => {
        const key = `${item.type}|${item.field}|${item.original}|${item.replacement}`;
        if (!seen.has(key)) {
            seen.add(key);
            merged.push(item);
        }
    });
    return merged;
}

function getSupportedAttachmentFiles(caseData) {
    const supportedExts = ['docx'];
    return ((caseData && caseData.files) || []).filter(file => {
        const originalName = file.originalName || file.name || '';
        const ext = (originalName.split('.').pop() || file.fileType || '').toLowerCase();
        return supportedExts.includes(ext);
    });
}

function updatePreviewActionButtons() {
    const bodyBtn = document.getElementById('body-desensitize-btn');
    const attachmentBtn = document.getElementById('attachment-desensitize-btn');
    const previewAttachmentBtn = document.getElementById('preview-attachment-btn');
    const supportedAttachments = getSupportedAttachmentFiles(state.currentPreviewCase);
    const attachmentEnabled = document.getElementById('mask-attachment')?.checked ?? true;
    const hasBodyPreview = Boolean(state.desensitizedData);
    const previewAttachments = getReviewPreviewAttachmentFiles(state.currentPreviewCase);

    if (bodyBtn) {
        bodyBtn.disabled = !state.currentPreviewCase;
        bodyBtn.innerHTML = state.desensitizedData
            ? '<i class="fas fa-check-circle"></i> 重新脱敏'
            : '<i class="fas fa-magic"></i> 自动脱敏';
    }

    if (previewAttachmentBtn) {
        previewAttachmentBtn.disabled = !state.currentPreviewCase || previewAttachments.length === 0;
        previewAttachmentBtn.innerHTML = `<i class="fas fa-eye"></i> 附件脱敏预览${previewAttachments.length > 0 ? ` (${previewAttachments.length})` : ''}`;
    }

    if (attachmentBtn) {
        attachmentBtn.disabled = !state.currentPreviewCase || !hasBodyPreview || !attachmentEnabled || supportedAttachments.length === 0;
        attachmentBtn.innerHTML = `<i class="fas fa-paperclip"></i> 处理附件${supportedAttachments.length > 0 ? ` (${supportedAttachments.length})` : ''}`;
    }
}

function renderImageComparisonHtml(imageResults, options = {}) {
    const includeOnApprove = options.includeOnApprove === true;
    const token = localStorage.getItem('token') || '';

    return (imageResults || []).map((result, index) => {
        const displayName = getImageDisplayName(result, index);
        if (result.error) {
            return `
                <div class="image-comparison-item error" data-include-on-approve="false" data-image-index="${index}">
                    <div class="image-error">
                        <i class="fas fa-exclamation-triangle"></i>
                        <span>${escapeHtml(displayName)} - 处理失败</span>
                    </div>
                </div>
            `;
        }

        const regionsText = result.detectedRegions && result.detectedRegions.length > 0
            ? result.detectedRegions.map(r => {
                const typeMap = { 'face': '人脸', 'plate': '车牌', 'table': '表格' };
                return typeMap[r.type] || r.type;
            }).join(', ')
            : '待处理';
        const processMethodMap = {
            'preview_only': '待处理',
            'local_blur': '本地模糊',
            'comfyui_replace': 'ComfyUI替换',
            'comfyui_edit': 'AI智能替换',
            'docx_embedded_image': '文档内图片',
            'no_sensitive_target': '未发现敏感目标'
        };
        const processStatus = result.fallbackUsed
            ? '已降级模糊'
            : (processMethodMap[result.processMethod] || regionsText);
        const itemIncludeOnApprove = result.includeOnApprove === true || (includeOnApprove && imageResultReadyForApprove(result));

        // 后端可能返回 ComfyUI 输出 URL；旧本地模糊结果仍按 desensitizedPath 兼容。
        const desensitizedPath = result.desensitizedPath || '';
        const pathParts = desensitizedPath.split('/').filter(Boolean);
        const desensitizedFileName = pathParts.length > 0 ? pathParts[pathParts.length - 1] : '';
        const caseId = pathParts.length > 1 ? pathParts[pathParts.length - 2] : state.currentPreviewCase.id;
        const originalUrl = `/api/cases/files/${result.fileId}?token=${encodeURIComponent(token)}`;
        const desensitizedUrl = desensitizedFileName
            ? `/api/cases/desensitized-files/${caseId}/${encodeURIComponent(desensitizedFileName)}?token=${encodeURIComponent(token)}`
            : '';
        const previewSourceUrl = result.desensitizedUrl || desensitizedUrl || originalUrl;
        const previewUrl = previewSourceUrl && previewSourceUrl !== originalUrl && !previewSourceUrl.includes('token=')
            ? `${previewSourceUrl}${previewSourceUrl.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
            : previewSourceUrl;

        return `
            <div class="image-comparison-item" id="img-item-${index}" data-file-id="${result.fileId}" data-include-on-approve="${itemIncludeOnApprove ? 'true' : 'false'}" data-image-index="${index}">
                <div class="image-tools-bar">
                    <span class="image-name"><i class="fas fa-image"></i> ${escapeHtml(displayName)}</span>
                    <span class="image-process-status" title="${escapeHtml(regionsText)}">${escapeHtml(processStatus)}</span>
                </div>
                <div class="image-compare-body">
                    <div class="image-side original">
                        <div class="image-label"><i class="fas fa-image"></i> 原始图像（点击查看大图进行脱敏操作）</div>
                        <div class="canvas-container" id="canvas-container-${index}" style="cursor: pointer;" onclick="openDesensitizeModal(${index})">
                            <img src="${originalUrl}" alt="原始图像" onload="initCanvas(this, ${index})" style="max-width:100%;height:auto;width:auto;display:block;pointer-events:none;">
                            <canvas id="mask-canvas-${index}" class="mask-canvas" style="pointer-events:none;"></canvas>
                            <canvas id="preview-canvas-${index}" class="preview-canvas" style="pointer-events:none;"></canvas>
                        </div>
                    </div>
                    <div class="image-arrow"><i class="fas fa-arrow-right"></i></div>
                    <div class="image-side desensitized">
                        <div class="image-label"><i class="fas fa-shield-alt"></i> 处理后图（点击放大查看）</div>
                        <div class="canvas-container" id="result-container-${index}" style="cursor: pointer;" onclick="previewProcessedImage(${index})">
                            <img src="${previewUrl}" alt="处理后图" id="result-img-${index}" style="max-width:100%;height:auto;width:auto;display:block;">
                            <canvas id="result-auto-canvas-${index}" class="mask-canvas" style="z-index: 5;"></canvas>
                            <canvas id="result-mask-canvas-${index}" class="mask-canvas" style="z-index: 10;"></canvas>
                        </div>
                    </div>
                </div>
            </div>
        `;
    }).join('');
}

function encodePathSegments(path) {
    return String(path || '')
        .split('/')
        .filter(Boolean)
        .map(segment => encodeURIComponent(segment))
        .join('/');
}

function buildDesensitizedFileUrl(caseId, relativePath) {
    if (!caseId || !relativePath) return '';
    const token = localStorage.getItem('token') || '';
    return `/api/cases/desensitized-files/${encodeURIComponent(caseId)}/${encodePathSegments(relativePath)}?token=${encodeURIComponent(token)}`;
}

function attachmentFileIcon(fileType) {
    const ext = String(fileType || '').toLowerCase();
    if (ext === 'pdf') return 'pdf';
    if (ext === 'txt' || ext === 'md' || ext === 'csv') return 'alt';
    return 'word';
}

function attachmentProcessLabel(result) {
    const map = {
        docx_text_rewrite: 'Word 文本重写',
        docx_embedded_images: 'Word 内嵌图片处理',
        docx_text_and_embedded_images: 'Word 文本和图片处理'
    };
    return map[result.processMethod] || '附件脱敏';
}

function attachmentStatusLabel(result) {
    const embeddedImages = Array.isArray(result.embeddedImages) ? result.embeddedImages : [];
    const processedImages = embeddedImages.filter(item => item.status === 'processed').length;
    const reviewableImages = embeddedImages.filter(item => item.status !== 'error').length;

    if (result.replaceCount > 0 && embeddedImages.length > 0) {
        return `文字 ${result.replaceCount} 处，图片 ${processedImages}/${reviewableImages} 张已处理`;
    }
    if (result.replaceCount > 0) {
        return `${result.replaceCount} 处敏感文字已脱敏`;
    }
    if (embeddedImages.length > 0) {
        return `${processedImages}/${reviewableImages} 张内嵌图片已处理`;
    }
    return '未发现敏感信息';
}

function embeddedImageStatusLabel(result) {
    if (result.status === 'processed') {
        return result.fallbackUsed ? '已降级模糊，可复核' : '已脱敏，可复核';
    }
    if (result.status === 'no_sensitive_target') return '未发现敏感目标';
    if (result.status === 'error') return '处理失败';
    return '待处理';
}

function renderAttachmentEmbeddedImagesHtml(embeddedImages, attachmentIndex) {
    return embeddedImages.map((image, imageIndex) => {
        const caseId = state.currentPreviewCase?.id || '';
        const thumbUrl = buildDesensitizedFileUrl(caseId, image.originalRelativePath);
        const hasPreview = Boolean(image.originalRelativePath);
        return `
            <div class="embedded-image-item">
                <div class="embedded-image-thumb">
                    ${hasPreview ? `<img src="${thumbUrl}" alt="${escapeHtml(image.displayName || `图片${imageIndex + 1}`)}">` : '<div class="embedded-image-placeholder"><i class="fas fa-image"></i></div>'}
                </div>
                <div class="embedded-image-main">
                    <div class="embedded-image-header">
                        <span class="embedded-image-name">${escapeHtml(image.displayName || `图片${imageIndex + 1}`)}</span>
                        <span class="embedded-image-status">${escapeHtml(embeddedImageStatusLabel(image))}</span>
                    </div>
                    <div class="embedded-image-meta">
                        ${escapeHtml(image.sourceEntry || '')}
                    </div>
                </div>
                <div class="embedded-image-actions">
                    <button class="btn btn-sm btn-outline" onclick="event.stopPropagation();previewAttachmentEmbeddedImage(${attachmentIndex}, ${imageIndex})">
                        <i class="fas fa-columns"></i> 查看对比
                    </button>
                </div>
            </div>
        `;
    }).join('');
}

function renderAttachmentDesensitizeHtml(attachmentResults) {
    return (attachmentResults || []).map((result, attachmentIndex) => {
        const embeddedImages = Array.isArray(result.embeddedImages) ? result.embeddedImages : [];
        const downloadUrl = buildDesensitizedFileUrl(
            state.currentPreviewCase?.id || '',
            result.desensitizedRelativePath || ''
        );
        return `
            <div class="attachment-desensitize-item attachment-result-card">
                <span class="attach-icon"><i class="fas fa-file-${attachmentFileIcon(result.fileType)}"></i></span>
                <div class="attachment-result-main">
                    <div class="attachment-result-header">
                        <div class="attach-name" title="${escapeHtml(result.fileName || '')}">${escapeHtml(result.fileName || '')}</div>
                        <span class="attachment-result-badge">${escapeHtml(attachmentProcessLabel(result))}</span>
                    </div>
                    <div class="attachment-result-meta">${escapeHtml(attachmentStatusLabel(result))}</div>
                    ${embeddedImages.length > 0 ? `
                        <div class="attachment-embedded-list">
                            ${renderAttachmentEmbeddedImagesHtml(embeddedImages, attachmentIndex)}
                        </div>
                    ` : ''}
                </div>
                <div class="attachment-actions">
                    ${downloadUrl ? `
                        <a href="${downloadUrl}" target="_blank" class="btn btn-sm btn-outline" onclick="event.stopPropagation();">
                            <i class="fas fa-download"></i> 下载脱敏副本
                        </a>
                    ` : '<span class="attachment-empty-action">无副本</span>'}
                </div>
            </div>
        `;
    }).join('');
}

function previewAttachmentEmbeddedImage(attachmentIndex, imageIndex) {
    const attachmentResults = state.desensitizedData?.attachmentResults || [];
    const attachment = attachmentResults[attachmentIndex];
    const image = attachment?.embeddedImages?.[imageIndex];
    if (!attachment || !image) {
        showToast('附件图片不存在', 'error');
        return;
    }

    const caseId = state.currentPreviewCase?.id || '';
    const originalUrl = buildDesensitizedFileUrl(caseId, image.originalRelativePath);
    const desensitizedUrl = buildDesensitizedFileUrl(caseId, image.desensitizedRelativePath || image.originalRelativePath);
    const statusText = embeddedImageStatusLabel(image);
    const imageTitle = `${attachment.fileName || '附件'} - ${image.displayName || `图片${imageIndex + 1}`}`;

    showModal(imageTitle, `
        <div class="attachment-image-preview-modal">
            <div class="attachment-image-preview-header">
                <span class="attachment-image-preview-status">${escapeHtml(statusText)}</span>
                <span class="attachment-image-preview-entry">${escapeHtml(image.sourceEntry || '')}</span>
            </div>
            <div class="attachment-image-preview-body">
                <div class="attachment-image-preview-side">
                    <div class="attachment-image-preview-label"><i class="fas fa-image"></i> 原始图像</div>
                    <div class="attachment-image-preview-frame">
                        ${originalUrl ? `<img src="${originalUrl}" alt="原始图像">` : '<div class="attachment-image-preview-empty">无法预览</div>'}
                    </div>
                </div>
                <div class="attachment-image-preview-arrow"><i class="fas fa-arrow-right"></i></div>
                <div class="attachment-image-preview-side">
                    <div class="attachment-image-preview-label"><i class="fas fa-shield-alt"></i> 处理后图</div>
                    <div class="attachment-image-preview-frame">
                        ${desensitizedUrl ? `<img src="${desensitizedUrl}" alt="处理后图">` : '<div class="attachment-image-preview-empty">暂无处理结果</div>'}
                    </div>
                </div>
            </div>
        </div>
    `, 'xl');
}

function renderPreviewCaseImagePanel(imageResultsOverride = null) {
    const imagePanel = document.getElementById('image-desensitize-panel');
    const imageContainer = document.getElementById('image-comparison-container');
    const imageCount = document.getElementById('image-count');
    const imageResults = imageResultsOverride
        || (state.previewImageResults && state.previewImageResults.length > 0 ? state.previewImageResults : buildPreviewImageResults(state.currentPreviewCase));

    if (!imagePanel || !imageContainer) return;

    if (imageResults.length > 0) {
        state.previewImageResults = imageResults;
        imagePanel.style.display = 'block';
        imageContainer.innerHTML = renderImageComparisonHtml(imageResults, { includeOnApprove: false });
        if (imageCount) imageCount.textContent = `${imageResults.length} 张图像`;
    } else {
        state.previewImageResults = [];
        imagePanel.style.display = 'none';
        imageContainer.innerHTML = '';
        if (imageCount) imageCount.textContent = '0 张图像';
    }
}

function buildProcessedImagePreviewSource(index) {
    const resultImg = document.getElementById(`result-img-${index}`);
    if (!resultImg) return '';

    const width = resultImg.naturalWidth || resultImg.clientWidth;
    const height = resultImg.naturalHeight || resultImg.clientHeight;
    if (!width || !height) return resultImg.src;

    try {
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(resultImg, 0, 0, width, height);

        [`result-auto-canvas-${index}`, `result-mask-canvas-${index}`].forEach(canvasId => {
            const layer = document.getElementById(canvasId);
            if (layer && layer.width > 0 && layer.height > 0) {
                ctx.drawImage(layer, 0, 0, width, height);
            }
        });

        return canvas.toDataURL('image/png');
    } catch (e) {
        return resultImg.src;
    }
}

function previewProcessedImage(index) {
    const imgItem = document.getElementById(`img-item-${index}`);
    const resultImg = document.getElementById(`result-img-${index}`);
    if (!imgItem || !resultImg) return;

    const imgName = imgItem.querySelector('.image-name')?.textContent?.trim() || '处理后图';
    const src = buildProcessedImagePreviewSource(index) || resultImg.src;
    previewImage(src, `${imgName} - 处理后图`, [{ src, title: imgName, isDesensitized: true }]);
}

function renderCurrentDesensitizedPreview() {
    if (!state.currentPreviewCase || !state.desensitizedData) return;

    const c = state.currentPreviewCase;
    const data = state.desensitizedData;
    const originalContent = c.content || '';
    const newContent = data.content || '';
    const replacements = data.replacements || [];
    const previewDocument = document.getElementById('preview-document');
    if (!previewDocument) return;

    previewDocument.innerHTML = `
        <div class="compare-container">
            <div class="compare-section" id="compare-section-main">
                <div class="section-header" onclick="toggleSection('compare-section-main')">
                    <span class="section-title"><i class="fas fa-columns"></i> 数据对比</span>
                    <i class="fas fa-chevron-up section-toggle"></i>
                </div>
                <div class="section-content">
                    <div class="compare-header">
                        <div class="compare-title">
                            <i class="fas fa-file-alt" style="color:var(--text-secondary);"></i> 原始数据
                        </div>
                        <div class="compare-title">
                            <i class="fas fa-shield-alt" style="color:var(--success-color);"></i> 脱敏结果
                        </div>
                    </div>
                    <div class="compare-body">
                        <div class="compare-pane" id="compare-original">
                            <div class="compare-meta">
                                <h3>${c.title}</h3>
                                <p><span class="label">编号:</span> ${c.id} | <span class="label">地点:</span> ${c.location} | <span class="label">时间:</span> ${c.date}</p>
                            </div>
                            <div class="compare-text" id="original-text"></div>
                        </div>
                        <div class="compare-divider"></div>
                        <div class="compare-pane" id="compare-result">
                            <div class="compare-meta">
                                <h3 id="result-title">${c.title}</h3>
                                <p id="result-meta"><span class="label">编号:</span> ${c.id} | <span class="label">地点:</span> ${c.location} | <span class="label">时间:</span> ${c.date}</p>
                            </div>
                            <div class="compare-text" id="result-text"></div>
                        </div>
                    </div>
                </div>
            </div>
            ${replacements.length > 0 ? `
                <div class="compare-section" id="compare-section-replace">
                    <div class="section-header" onclick="toggleSection('compare-section-replace')">
                        <span class="section-title"><i class="fas fa-exchange-alt"></i> 替换明细 (${replacements.length}项)</span>
                        <i class="fas fa-chevron-up section-toggle"></i>
                    </div>
                    <div class="section-content" style="flex:1;overflow-y:auto;">
                        <div class="replace-list" id="replace-list"></div>
                    </div>
                </div>
            ` : ''}
        </div>
    `;

    const originalEl = document.getElementById('original-text');
    const resultEl = document.getElementById('result-text');
    const replaceListEl = document.getElementById('replace-list');

    if (originalEl) {
        originalEl.innerHTML = applyHighlightsToHTML(
            originalContent, replacements,
            'original', 'desensitized-original', 'replacement'
        );
    }

    if (resultEl) {
        resultEl.innerHTML = applyHighlightsToHTML(
            newContent, replacements,
            'replacement', 'desensitized-highlight', 'type'
        );
    }

    if (replaceListEl && replacements.length > 0) {
        replaceListEl.innerHTML = '';
        for (let i = 0; i < replacements.length; i++) {
            const r = replacements[i];
            const typeLabel = {
                'name': '姓名', 'id': '身份证', 'phone': '手机号',
                'address': '地址', 'plate': '车牌号', 'bank': '银行卡'
            }[r.type] || r.type;

            const item = document.createElement('div');
            item.className = 'replace-item';
            item.innerHTML = `
                <span class="replace-type">${typeLabel}</span>
                <span class="replace-arrow"><i class="fas fa-arrow-right"></i></span>
                <span class="replace-old">${escapeHtml(r.original)}</span>
                <span class="replace-arrow"><i class="fas fa-arrow-right"></i></span>
                <span class="replace-new">${escapeHtml(r.replacement)}</span>
            `;
            item.style.animation = `fadeInUp 0.3s ease ${i * 0.1}s both`;
            replaceListEl.appendChild(item);
        }
    }

    const compareOriginal = document.getElementById('compare-original');
    const compareResult = document.getElementById('compare-result');
    if (compareOriginal && compareResult) {
        let isSyncing = false;

        compareOriginal.addEventListener('scroll', function() {
            if (isSyncing) return;
            isSyncing = true;
            const scrollRatio = this.scrollTop / (this.scrollHeight - this.clientHeight);
            compareResult.scrollTop = scrollRatio * (compareResult.scrollHeight - compareResult.clientHeight);
            setTimeout(() => { isSyncing = false; }, 10);
        });

        compareResult.addEventListener('scroll', function() {
            if (isSyncing) return;
            isSyncing = true;
            const scrollRatio = this.scrollTop / (this.scrollHeight - this.clientHeight);
            compareOriginal.scrollTop = scrollRatio * (compareOriginal.scrollHeight - compareOriginal.clientHeight);
            setTimeout(() => { isSyncing = false; }, 10);
        });
    }

    updateDesensizedMeta(data, c);
}

// 脱敏处理
async function applyDesensitization() {
    if (!state.currentPreviewCase) {
        showToast('请先选择案例', 'error');
        return;
    }

    // 1. 第一时间显示全屏脱敏遮罩
    showProcessingOverlay();

    // 等待一帧以确保遮罩已经渲染到屏幕上
    await new Promise(resolve => requestAnimationFrame(resolve));

    const startTime = Date.now();

    try {
        // 1. 先进行文本脱敏
        const data = await api('POST', `/cases/${state.currentPreviewCase.id}/desensitize`, {
            maskName: document.getElementById('mask-name')?.checked ?? true,
            maskId: document.getElementById('mask-id')?.checked ?? true,
            maskPhone: document.getElementById('mask-phone')?.checked ?? true,
            maskAddress: document.getElementById('mask-address')?.checked ?? true,
            maskPlate: document.getElementById('mask-plate')?.checked ?? true,
            maskBank: true,
            // 正文自动脱敏不再串行处理附件；附件走独立入口，避免异常拖垮正文预览。
            maskAttachment: false,
            knownReplacements: (state.desensitizedData && state.desensitizedData.replacements) || []
        });

        // 2. 主自动脱敏不触发图片处理；无后端图片结果时仍保留原图/处理后图占位对比。
        let imageResults = data.imageResults || [];
        const hasProcessedImageResults = imageResults.length > 0;
        if (imageResults.length === 0) {
            imageResults = buildPreviewImageResults(state.currentPreviewCase);
        }
        const imagePanel = document.getElementById('image-desensitize-panel');
        const imageContainer = document.getElementById('image-comparison-container');
        const imageCount = document.getElementById('image-count');

        if (imageResults.length > 0) {
            state.previewImageResults = imageResults;
            if (imagePanel) imagePanel.style.display = 'block';
            if (imageContainer) imageContainer.innerHTML = renderImageComparisonHtml(imageResults, { includeOnApprove: hasProcessedImageResults });
            if (imageCount) imageCount.textContent = `${imageResults.length} 张图像`;
        } else {
            state.previewImageResults = [];
            if (imagePanel) imagePanel.style.display = 'none';
            if (imageContainer) imageContainer.innerHTML = '';
        }

        // 保存脱敏数据供确认入库使用；附件结果走独立处理，不在正文重跑时被覆盖。
        console.log('脱敏结果数据:', data); // 调试日志
        const existingData = ensureDesensitizedDataForImagePreview();
        const replacements = mergeReplacementResults(existingData.replacements || [], data.replacements || []);
        state.desensitizedData = {
            content: data.content,
            description: data.description,
            title: data.title,
            location: data.location,
            replacements,
            attachmentResults: existingData.attachmentResults || [],
            imageResults: hasProcessedImageResults ? imageResults : (existingData.imageResults || [])
        };
        renderCurrentDesensitizedPreview();

        // 强制保持遮罩显示满 3 秒
        const elapsed = Date.now() - startTime;
        const remaining = Math.max(0, 3000 - elapsed);
        await new Promise(resolve => setTimeout(resolve, remaining));

        // 隐藏遮罩
        hideProcessingOverlay();

        updatePreviewActionButtons();
        const attachCount = (state.desensitizedData.attachmentResults || []).length;
        const attachInfo = attachCount > 0 ? `，已保留 ${attachCount} 个附件处理结果` : '，附件请单独处理';
        showToast(`脱敏处理完成，共替换 ${replacements.length} 处敏感信息${attachInfo}`);
    } catch (e) {
        // 即使出错也要隐藏遮罩
        hideProcessingOverlay();

        updatePreviewActionButtons();
        showToast(e.message || '脱敏失败', 'error');
    }
}

async function applyAttachmentDesensitization() {
    if (!state.currentPreviewCase) {
        showToast('请先选择案例', 'error');
        return;
    }
    if (!state.desensitizedData) {
        showToast('请先完成正文自动脱敏，再处理附件', 'warning');
        return;
    }
    if (!(document.getElementById('mask-attachment')?.checked ?? true)) {
        showToast('请先勾选附件脱敏选项', 'warning');
        return;
    }

    const supportedAttachments = getSupportedAttachmentFiles(state.currentPreviewCase);
    if (supportedAttachments.length === 0) {
        showToast('当前案例暂无可处理的 Word 附件', 'warning');
        return;
    }

    showProcessingOverlay('附件处理中，请稍候...');

    try {
        const data = await api('POST', `/cases/${state.currentPreviewCase.id}/desensitize-attachments`, {
            maskName: document.getElementById('mask-name')?.checked ?? true,
            maskId: document.getElementById('mask-id')?.checked ?? true,
            maskPhone: document.getElementById('mask-phone')?.checked ?? true,
            maskAddress: document.getElementById('mask-address')?.checked ?? true,
            maskPlate: document.getElementById('mask-plate')?.checked ?? true,
            maskBank: true,
            maskAttachment: true,
            knownReplacements: (state.desensitizedData && state.desensitizedData.replacements) || []
        });

        const desensitizedData = ensureDesensitizedDataForImagePreview();
        desensitizedData.attachmentResults = mergeAttachmentResultsByFileId(
            desensitizedData.attachmentResults || [],
            data.attachmentResults || []
        );
        desensitizedData.replacements = mergeReplacementResults(
            desensitizedData.replacements || [],
            data.replacements || []
        );
        state.desensitizedData = desensitizedData;
        renderCurrentDesensitizedPreview();
        updatePreviewActionButtons();

        const attachCount = (data.attachmentResults || []).length;
        const errorCount = (data.attachmentErrors || []).length;
        const errorInfo = errorCount > 0 ? `，${errorCount} 个附件处理失败` : '';
        showToast(`附件处理完成，更新 ${attachCount} 个附件结果${errorInfo}`, errorCount > 0 ? 'warning' : 'success');
    } catch (e) {
        updatePreviewActionButtons();
        showToast(e.message || '附件处理失败', 'error');
    } finally {
        hideProcessingOverlay();
    }
}

// 动态逐段显示脱敏结果
async function animateDesensitizedResult(resultEl, originalContent, newContent, replacements, replaceListEl) {
    // 找出所有差异区间
    const diffs = findDiffRanges(originalContent, newContent);
    let html = '';
    let displayedReplacements = 0;

    // 按段落分行显示
    const lines = newContent.split('\n');
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        // 高亮差异部分
        let lineHtml = escapeHtml(line);
        for (const diff of diffs) {
            if (diff.newText) {
                const escaped = escapeHtml(diff.newText);
                lineHtml = lineHtml.replace(escaped, `<span class="highlight-replace">${escaped}</span>`);
            }
        }
        html += lineHtml + '\n';

        // 每几行刷新一次，模拟实时显示
        if (i % 5 === 0 && i > 0) {
            resultEl.innerHTML = html;
            resultEl.scrollTop = resultEl.scrollHeight;
            await sleep(30);
        }
    }
    resultEl.innerHTML = html;

    // 动态显示替换明细
    if (replaceListEl && replacements.length > 0) {
        replaceListEl.innerHTML = '';
        for (let i = 0; i < replacements.length; i++) {
            const r = replacements[i];
            const typeLabel = {
                'name': '姓名', 'id': '身份证', 'phone': '手机号',
                'address': '地址', 'plate': '车牌号', 'bank': '银行卡'
            }[r.type] || r.type;

            const item = document.createElement('div');
            item.className = 'replace-item';
            item.innerHTML = `
                <span class="replace-type">${typeLabel}</span>
                <span class="replace-arrow"><i class="fas fa-arrow-right"></i></span>
                <span class="replace-old">${escapeHtml(r.original)}</span>
                <span class="replace-arrow"><i class="fas fa-arrow-right"></i></span>
                <span class="replace-new">${escapeHtml(r.replacement)}</span>
            `;
            item.style.animation = `fadeInUp 0.3s ease ${i * 0.1}s both`;
            replaceListEl.appendChild(item);
        }
    }
}

// 更新脱敏后的标题和地点
function updateDesensizedMeta(data, originalCase) {
    const resultTitle = document.getElementById('result-title');
    const resultMeta = document.getElementById('result-meta');
    const replacements = data.replacements || [];

    // 从替换中推断脱敏后的标题和地点
    let newTitle = originalCase.title;
    let newLocation = originalCase.location;

    for (const r of replacements) {
        if (r.original && r.replacement) {
            newTitle = newTitle.replace(r.original, r.replacement);
            newLocation = newLocation.replace(r.original, r.replacement);
        }
    }

    if (resultTitle) resultTitle.textContent = newTitle;
    if (resultMeta) {
        resultMeta.innerHTML = `<span class="label">编号:</span> ${originalCase.id} | <span class="label">地点:</span> ${newLocation} | <span class="label">时间:</span> ${originalCase.date}`;
    }

    // 保存到 desensitizedData
    if (state.desensitizedData) {
        state.desensitizedData.title = newTitle;
        state.desensitizedData.location = newLocation;
    }
}

// 找出两段文本的差异区间
function findDiffRanges(oldText, newText) {
    const diffs = [];
    // 简单的逐行比较
    const oldLines = oldText.split('\n');
    const newLines = newText.split('\n');
    const maxLen = Math.max(oldLines.length, newLines.length);

    for (let i = 0; i < maxLen; i++) {
        const oldLine = oldLines[i] || '';
        const newLine = newLines[i] || '';
        if (oldLine !== newLine) {
            // 提取差异部分
            const oldChars = oldLine.split('');
            const newChars = newLine.split('');
            let j = 0, k = 0;
            let diffStart = -1;
            let diffOld = '', diffNew = '';

            while (j < oldChars.length || k < newChars.length) {
                if (j < oldChars.length && k < newChars.length && oldChars[j] === newChars[k]) {
                    if (diffOld || diffNew) {
                        diffs.push({ oldText: diffOld, newText: diffNew });
                        diffOld = ''; diffNew = '';
                    }
                    j++; k++;
                } else {
                    if (j < oldChars.length) diffOld += oldChars[j++];
                    if (k < newChars.length) diffNew += newChars[k++];
                }
            }
            if (diffOld || diffNew) {
                diffs.push({ oldText: diffOld, newText: diffNew });
            }
        }
    }
    return diffs;
}

// HTML转义
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// 在 HTML 内容的文本节点中安全高亮匹配文本，不破坏 HTML 结构
function applyHighlightsToHTML(htmlContent, replacements, useKey, highlightClass, titleKey) {
    const temp = document.createElement('div');
    temp.innerHTML = htmlContent;

    // 收集所有要匹配的文本（去重、按长度降序排列，优先匹配长文本）
    const searchTexts = [];
    const seen = new Set();
    for (const r of replacements) {
        const text = r[useKey];
        if (text && text.length >= 2 && !seen.has(text)) {
            seen.add(text);
            searchTexts.push({ text, type: r.type, replacement: r.replacement, original: r.original });
        }
    }
    searchTexts.sort((a, b) => b.text.length - a.text.length);

    function processNode(node) {
        if (node.nodeType === Node.TEXT_NODE) {
            const text = node.textContent;
            if (!text.trim()) return;

            // 找到所有匹配区间
            const matches = [];
            for (const st of searchTexts) {
                const escaped = st.text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                const regex = new RegExp(escaped, 'g');
                let match;
                while ((match = regex.exec(text)) !== null) {
                    matches.push({ start: match.index, end: match.index + match[0].length, item: st });
                    if (match.index === regex.lastIndex) regex.lastIndex++;
                }
            }

            if (matches.length === 0) return;

            // 按起始位置排序，处理重叠区间（保留先匹配的）
            matches.sort((a, b) => a.start - b.start || b.end - a.end);
            const filtered = [];
            let lastEnd = 0;
            for (const m of matches) {
                if (m.start >= lastEnd) {
                    filtered.push(m);
                    lastEnd = m.end;
                }
            }

            const fragment = document.createDocumentFragment();
            let pos = 0;
            for (const m of filtered) {
                if (m.start > pos) {
                    fragment.appendChild(document.createTextNode(text.slice(pos, m.start)));
                }
                const span = document.createElement('span');
                span.className = highlightClass;
                span.title = m.item[titleKey] || m.item.type;
                span.textContent = text.slice(m.start, m.end);
                fragment.appendChild(span);
                pos = m.end;
            }
            if (pos < text.length) {
                fragment.appendChild(document.createTextNode(text.slice(pos)));
            }
            node.parentNode.replaceChild(fragment, node);
        } else if (node.nodeType === Node.ELEMENT_NODE) {
            const tag = node.tagName.toLowerCase();
            if (tag === 'script' || tag === 'style') return;
            // 复制子节点列表后再遍历，因为 processNode 会修改 DOM
            Array.from(node.childNodes).forEach(child => processNode(child));
        }
    }

    processNode(temp);
    return temp.innerHTML;
}

// 延时辅助
function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}

// 确认入库
async function approveCase() {
    if (!state.currentPreviewCase) {
        showToast('请先选择案例', 'error');
        return;
    }
    
    try {
        // 1. 核心逻辑：在入库前，先合成并上传所有右侧的脱敏图片
        const imageComparisonItems = document.querySelectorAll('.image-comparison-item[data-include-on-approve="true"]');
        const uploadedImageResults = [];
        
        for (let i = 0; i < imageComparisonItems.length; i++) {
            const item = imageComparisonItems[i];
            const imageIndex = item.dataset.imageIndex || String(i);
            const resultImg = item.querySelector(`#result-img-${imageIndex}`);
            const resultAutoCanvas = item.querySelector(`#result-auto-canvas-${imageIndex}`);
            const resultMaskCanvas = item.querySelector(`#result-mask-canvas-${imageIndex}`);
            
            if (resultImg && resultMaskCanvas) {
                console.log(`\n[入库合成] 开始处理图片 ${i + 1}/${imageComparisonItems.length}`);
                
                // 1. 使用自然尺寸（原始分辨率）进行合成
                const w = resultImg.naturalWidth || resultImg.clientWidth;
                const h = resultImg.naturalHeight || resultImg.clientHeight;
                
                console.log(`  - 底图原始尺寸: ${resultImg.naturalWidth}x${resultImg.naturalHeight}`);
                console.log(`  - 底图显示尺寸: ${resultImg.clientWidth}x${resultImg.clientHeight}`);
                console.log(`  - 合成 Canvas 尺寸: ${w}x${h}`);
                
                const finalCanvas = document.createElement('canvas');
                finalCanvas.width = w;
                finalCanvas.height = h;
                const ctx = finalCanvas.getContext('2d');
                
                // 关键修复：启用图像平滑，减少锯齿
                ctx.imageSmoothingEnabled = true;
                ctx.imageSmoothingQuality = 'high';
                
                // 2. 绘制底图（原始尺寸）
                ctx.drawImage(resultImg, 0, 0, w, h);
                console.log(`  - 已绘制底图`);
                
                // 3. 叠加自动脱敏层（如果有，已是原始尺寸）
                if (resultAutoCanvas && resultAutoCanvas.width > 0 && resultAutoCanvas.height > 0) {
                    console.log(`  - 自动脱敏层尺寸: ${resultAutoCanvas.width}x${resultAutoCanvas.height}`);
                    // 直接 1:1 绘制
                    ctx.drawImage(resultAutoCanvas, 0, 0);
                    console.log(`  - 已叠加自动脱敏层`);
                }
                
                // 4. 从左侧 Canvas 读取手动涂抹层（已是原始尺寸）
                const leftMaskCanvas = document.getElementById(`mask-canvas-${imageIndex}`);
                if (leftMaskCanvas && leftMaskCanvas.width > 0 && leftMaskCanvas.height > 0) {
                    console.log(`  - 左侧涂抹 Canvas 尺寸: ${leftMaskCanvas.width}x${leftMaskCanvas.height}`);
                    
                    // 关键修复：直接 1:1 绘制，无需缩放
                    ctx.drawImage(leftMaskCanvas, 0, 0);
                    console.log(`  - 已绘制涂抹层（1:1 无缩放）`);
                } else {
                    console.log(`  - 警告: 左侧涂抹 Canvas 不存在或尺寸为 0`);
                }
                
                // 5. 将 Canvas 转为 Blob 并上传
                try {
                    const blob = await new Promise(resolve => finalCanvas.toBlob(resolve, 'image/png'));
                    console.log(`  - Blob 大小: ${(blob.size / 1024).toFixed(2)} KB`);
                    
                    const formData = new FormData();
                    // 使用时间戳 + 索引 + 随机数确保文件名唯一
                    const timestamp = Date.now();
                    const randomSuffix = Math.random().toString(36).substring(2, 8);
                    const fileName = `desensitized_${timestamp}_${i}_${randomSuffix}.png`;
                    formData.append('file', blob, fileName);
                    formData.append('caseId', state.currentPreviewCase.id);
                    
                    console.log(`  - 正在上传图片: ${fileName}`);
                    
                    const res = await fetch('/api/cases/upload-desensitized-image', {
                        method: 'POST',
                        headers: { 'Authorization': `Bearer ${localStorage.getItem('token')}` },
                        body: formData
                    });
                    
                    if (res.ok) {
                        const data = await res.json();
                        console.log(`  - ✅ 上传成功, fileId: ${data.fileId}`);
                        uploadedImageResults.push({
                            fileId: data.fileId,
                            originalName: `脱敏结果_${i + 1}.png`,
                            desensitizedPath: data.path
                        });
                    } else {
                        const errorText = await res.text();
                        console.error(`  - ❌ 图片 ${i + 1} 上传失败:`, errorText);
                    }
                } catch (err) {
                    console.error(`  - ❌ 图片 ${i + 1} 合成或上传失败:`, err);
                }
            } else {
                console.log(`[入库合成] 跳过图片 ${i + 1}: 缺少必要元素`);
            }
        }

        // 2. 准备提交的数据
        const body = {};
        if (state.desensitizedData) {
            body.content = state.desensitizedData.content;
            body.description = state.desensitizedData.description;
            body.title = state.desensitizedData.title;
            body.location = state.desensitizedData.location;
            body.attachmentResults = state.desensitizedData.attachmentResults || [];
            // 使用刚刚合成的图片数据覆盖原有的 imageResults
            body.imageResults = uploadedImageResults.length > 0 ? uploadedImageResults : (state.desensitizedData.imageResults || []);
        }
        
        console.log('\n[入库提交] 准备提交的数据:');
        console.log('  - uploadedImageResults 数量:', uploadedImageResults.length);
        console.log('  - body.imageResults 数量:', body.imageResults?.length || 0);
        if (body.imageResults && body.imageResults.length > 0) {
            console.log('  - 图片详情:');
            body.imageResults.forEach((img, idx) => {
                console.log(`    [${idx + 1}] fileId: ${img.fileId}, path: ${img.desensitizedPath}`);
            });
        }
        
        await api('POST', `/cases/${state.currentPreviewCase.id}/approve`, body);
        state.desensitizedData = null;
        const previewTitle = state.currentPreviewCase.title || '';
        showModal('入库成功', `
            <div class="modal-success-content">
                <div class="modal-success-icon">
                    <i class="fas fa-check"></i>
                </div>
                <h3 class="modal-success-title">案例入库成功</h3>
                <p class="modal-success-desc">
                    案例已审核通过并成功入库${previewTitle ? `<br>「${previewTitle}」` : ''}，脱敏数据已生效
                </p>
            </div>
            <div class="form-actions" style="justify-content:center;margin-top:20px;">
                <button class="btn btn-primary" onclick="closeModal()">我知道了</button>
            </div>
        `);
        await renderPreviewList();
        
        // 如果当前在仪表盘页面，刷新统计数据
        if (state.currentPage === 'dashboard') {
            renderDashboard();
        }
    } catch (e) {
        console.error(e);
        showToast(e.message || '操作失败', 'error');
    }
}

// 驳回案例
async function rejectCase() {
    if (!state.currentPreviewCase) {
        showToast('请先选择案例', 'error');
        return;
    }
    try {
        await api('POST', `/cases/${state.currentPreviewCase.id}/reject`);
        showToast('案例已驳回');
        // 清理图像脱敏面板
        const imagePanel = document.getElementById('image-desensitize-panel');
        const imageContainer = document.getElementById('image-comparison-container');
        if (imagePanel) imagePanel.style.display = 'none';
        if (imageContainer) imageContainer.innerHTML = '';
        state.desensitizedData = null;
        state.currentPreviewCase = null;
        await renderPreviewList();
        
        // 如果当前在仪表盘页面，刷新统计数据
        if (state.currentPage === 'dashboard') {
            renderDashboard();
        }
    } catch (e) {
        showToast(e.message || '操作失败', 'error');
    }
}

// ============ 案例库 ============
async function renderLibrary() {
    const libraryContent = document.getElementById('library-content');
    if (!libraryContent) return;

    try {
        const params = new URLSearchParams();
        params.set('page', state.currentPage === 'library' ? 1 : state.currentPage);
        params.set('perPage', 12);
        params.set('sort', 'created_at-desc'); // 默认按创建时间倒序（最新的在前）
        
        if (state.filters.type) params.set('type', state.filters.type);
        if (state.filters.status) params.set('status', state.filters.status);
        if (state.filters.keyword) params.set('keyword', state.filters.keyword);
        if (state.filters.desensitized) params.set('desensitized', state.filters.desensitized);

        const data = await api('GET', `/cases/?${params.toString()}`);
        state.cases = data.cases || [];

        const isAdmin = state.user && state.user.role === 'admin';
        const myId = state.user ? state.user.id : null;

        libraryContent.innerHTML = state.cases.map(c => {
            const canEditDelete = isAdmin || c.uploaderId === myId;
            return `
            <div class="case-card">
                <div class="case-card-header">
                    <span class="case-type-badge">${c.typeName}</span>
                    <h4>${c.title}</h4>
                    <p>${c.id}</p>
                </div>
                <div class="case-card-body">
                    <p>${c.description}</p>
                    <div class="case-meta">
                        <span><i class="fas fa-map-marker-alt"></i> ${c.location}</span>
                        <span><i class="fas fa-calendar"></i> ${c.date}</span>
                        <span><i class="fas fa-eye"></i> ${c.views}</span>
                    </div>
                </div>
                <div class="case-card-footer">
                    <span class="case-status ${c.status}">
                        ${c.status === 'approved' ? '已审核' : c.status === 'pending' ? '待审核' : '已驳回'}
                    </span>
                    <div class="case-actions">
                        <button onclick="viewCase('${c.id}')" title="查看"><i class="fas fa-eye"></i></button>
                        ${canEditDelete ? `<button onclick="editCase('${c.id}')" title="编辑"><i class="fas fa-edit"></i></button>` : ''}
                        ${canEditDelete ? `<button onclick="deleteCase('${c.id}', '${c.title.replace(/'/g, "\'")}')" title="删除"><i class="fas fa-trash"></i></button>` : ''}
                    </div>
                </div>
            </div>
        `}).join('');

        renderPagination(data.totalPages || 1, data.page || 1);
    } catch (e) {
        console.error('加载案例库失败:', e);
        libraryContent.innerHTML = '<p style="text-align:center;padding:40px;color:var(--text-secondary);">加载失败，请刷新重试</p>';
    }
}

function filterCases() {
    state.filters.type = document.getElementById('filter-type')?.value || '';
    state.filters.status = document.getElementById('filter-status')?.value || '';
    state.filters.keyword = document.getElementById('filter-keyword')?.value || '';
    state.filters.desensitized = '';
    state.currentPage = 1; // 筛选时重置到第一页
    updateFilterHint();
    renderLibrary();
}

// 从概览统计卡片跳转到案例库
function navigateToLibrary(statusFilter, desensitizedOnly, typeFilter) {
    state.filters = { type: '', status: '', keyword: '', desensitized: '' };
    if (statusFilter) state.filters.status = statusFilter;
    if (desensitizedOnly) state.filters.desensitized = '1';
    if (typeFilter) state.filters.type = typeFilter;

    // 切换到案例库页面，重置页码为 1
    state.currentPage = 1;
    document.querySelectorAll('.nav-item').forEach(i => i.classList.remove('active'));
    const libraryNav = document.querySelector('.nav-item[data-page="library"]');
    if (libraryNav) libraryNav.classList.add('active');
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.getElementById('library-page').classList.add('active');
    document.getElementById('page-title').textContent = '案例库';

    // 同步筛选下拉框
    const filterType = document.getElementById('filter-type');
    const filterStatus = document.getElementById('filter-status');
    const filterKeyword = document.getElementById('filter-keyword');
    if (filterType) filterType.value = state.filters.type;
    if (filterStatus) filterStatus.value = state.filters.status;
    if (filterKeyword) filterKeyword.value = '';

    updateFilterHint();
    renderLibrary();
}

function clearFilters() {
    state.filters = { type: '', status: '', keyword: '', desensitized: '' };
    state.currentPage = 1; // 清除筛选时重置到第一页
    const filterType = document.getElementById('filter-type');
    const filterStatus = document.getElementById('filter-status');
    const filterKeyword = document.getElementById('filter-keyword');
    if (filterType) filterType.value = '';
    if (filterStatus) filterStatus.value = '';
    if (filterKeyword) filterKeyword.value = '';
    updateFilterHint();
    renderLibrary();
}

function updateFilterHint() {
    const hints = [];
    const typeNames = { criminal: '刑事案件', civil: '民事案件', administrative: '行政案件', traffic: '交通事故', cyber: '网络安全', drug: '毒品案件', economic: '经济犯罪' };
    const statusNames = { approved: '已审核', pending: '待审核', rejected: '已驳回' };

    if (state.filters.type) hints.push('类型: ' + (typeNames[state.filters.type] || state.filters.type));
    if (state.filters.status) hints.push('状态: ' + (statusNames[state.filters.status] || state.filters.status));
    if (state.filters.keyword) hints.push('关键词: ' + state.filters.keyword);
    if (state.filters.desensitized) hints.push('已脱敏');

    const hintEl = document.getElementById('active-filter-hint');
    const hintText = document.getElementById('filter-hint-text');
    const clearBtn = document.getElementById('clear-filter-btn');
    if (hints.length > 0) {
        hintEl.style.display = 'block';
        hintText.textContent = hints.join(' · ');
        clearBtn.style.display = 'inline-flex';
    } else {
        hintEl.style.display = 'none';
        clearBtn.style.display = 'none';
    }
}

function renderPagination(totalPages, currentPage = 1) {
    const pagination = document.getElementById('pagination');
    if (!pagination || totalPages <= 1) {
        if (pagination) pagination.innerHTML = '';
        return;
    }

    let html = '';
    
    // 上一页按钮
    if (currentPage > 1) {
        html += `<button onclick="goToPage(${currentPage - 1})"><i class="fas fa-chevron-left"></i></button>`;
    } else {
        html += `<button disabled><i class="fas fa-chevron-left"></i></button>`;
    }
    
    // 页码按钮（最多显示5个）
    const startPage = Math.max(1, currentPage - 2);
    const endPage = Math.min(totalPages, startPage + 4);
    
    for (let i = startPage; i <= endPage; i++) {
        if (i === currentPage) {
            html += `<button class="active">${i}</button>`;
        } else {
            html += `<button onclick="goToPage(${i})">${i}</button>`;
        }
    }
    
    // 下一页按钮
    if (currentPage < totalPages) {
        html += `<button onclick="goToPage(${currentPage + 1})"><i class="fas fa-chevron-right"></i></button>`;
    } else {
        html += `<button disabled><i class="fas fa-chevron-right"></i></button>`;
    }
    
    pagination.innerHTML = html;
}

// 跳转到指定页
function goToPage(page) {
    state.currentPage = page;
    renderLibrary();
}

// 查看案例详情
async function viewCase(caseId) {
    try {
        const data = await api('GET', `/cases/${caseId}`);
        const c = data.case;

        // 构建附件卡片列表
        let filesHtml = '';
        if (c.files && c.files.length > 0) {
            filesHtml = `
                <div class="case-files-grid">
                    ${c.files.map(f => {
                        const ext = (f.originalName || '').split('.').pop().toLowerCase();
                        const isImage = ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'].includes(ext);
                        const isPdf = ext === 'pdf';
                        const isText = ['txt', 'md', 'json', 'xml', 'csv'].includes(ext);
                        const isWord = ['doc', 'docx'].includes(ext);
                        const fileIcon = getFileIconClass(f.originalName || '');
                        return `
                            <div class="case-file-card" id="file-item-${f.id}" onclick="previewAttachment('${c.id}', ${f.id}, '${f.originalName || ''}', '${ext}')">
                                <div class="case-file-icon">
                                    <i class="fas fa-file${fileIcon}"></i>
                                </div>
                                <div class="case-file-info">
                                    <span class="case-file-name" title="${f.originalName || ''}">${f.originalName || '未知文件'}</span>
                                    <span class="file-size">${formatFileSize(f.fileSize)}</span>
                                </div>
                                <div class="case-file-actions">
                                    ${isImage ? '<i class="fas fa-eye preview-icon" title="预览"></i>' : ''}
                                    ${isPdf ? '<i class="fas fa-eye preview-icon" title="预览"></i>' : ''}
                                    ${isText ? '<i class="fas fa-eye preview-icon" title="预览"></i>' : ''}
                                    ${isWord ? '<i class="fas fa-eye preview-icon" title="预览"></i>' : ''}
                                    <i class="fas fa-download" onclick="event.stopPropagation();downloadFile('${c.id}', ${f.id}, '${f.originalName || ''}')" title="下载"></i>
                                </div>
                            </div>
                        `;
                    }).join('')}
                </div>
            `;
        } else {
            filesHtml = '<div style="color:var(--text-secondary);text-align:center;padding:30px;">暂无附件</div>';
        }

        showModal('案例详情', `
            <div class="view-case-modal">
                <div class="case-detail-header" style="margin-bottom:24px;">
                    <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px;">
                        <span class="case-type-badge">${c.typeName}</span>
                        <span class="case-status ${c.status}">${c.status === 'approved' ? '已审核' : c.status === 'pending' ? '待审核' : '已驳回'}</span>
                    </div>
                    <h2 style="font-size:22px;font-weight:700;margin:0;">${c.title}</h2>
                </div>
                
                <div class="case-detail-section">
                    <h4><i class="fas fa-info-circle"></i> 基本信息</h4>
                    <div class="case-detail-content" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;">
                        <div><strong>案例编号:</strong> ${c.id}</div>
                        <div><strong>案发地点:</strong> ${c.location || '-'}</div>
                        <div><strong>案发时间:</strong> ${c.date || '-'}</div>
                        <div><strong>上传人:</strong> ${c.uploader || '-'}</div>
                        <div><strong>上传时间:</strong> ${c.uploadTime || '-'}</div>
                    </div>
                </div>
                
                <div class="case-detail-section">
                    <h4><i class="fas fa-align-left"></i> 案例内容</h4>
                    <div class="case-detail-content">${c.content || '暂无内容'}</div>
                </div>
                
                ${c.description ? `
                <div class="case-detail-section">
                    <h4><i class="fas fa-file-alt"></i> 案例描述</h4>
                    <div class="case-detail-content">${c.description}</div>
                </div>
                ` : ''}
                
                ${(c.keywords && c.keywords.length > 0) ? `
                <div class="case-detail-section">
                    <h4><i class="fas fa-tags"></i> 关键词</h4>
                    <div class="keyword-tags">
                        ${(c.keywords || []).map(k => `<span class="keyword-tag">${k}</span>`).join('')}
                    </div>
                </div>
                ` : ''}
                
                <div class="case-detail-section">
                    <h4><i class="fas fa-paperclip"></i> 附件文件 (${c.files ? c.files.length : 0})</h4>
                    ${filesHtml}
                </div>
            </div>
        `, 'xl');
    } catch (e) {
        showToast('加载案例详情失败', 'error');
    }
}

// 编辑案例
async function editCase(caseId) {
    try {
        const data = await api('GET', `/cases/${caseId}`);
        const c = data.case;
        const files = c.files || [];
        const keywords = Array.isArray(c.keywords) ? c.keywords.join(',') : (c.keywords || '');
        showModal('编辑案例', `
            <div class="form-grid">
                <div class="form-group">
                    <label>案例标题 <span class="required">*</span></label>
                    <input type="text" id="edit-case-title" value="${c.title || ''}" style="font-size:16px;padding:12px;">
                </div>
                <div class="form-group">
                    <label>案例类型 <span class="required">*</span></label>
                    <select id="edit-case-type">
                        <option value="criminal" ${c.type==='criminal'?'selected':''}>刑事案件</option>
                        <option value="civil" ${c.type==='civil'?'selected':''}>民事案件</option>
                        <option value="administrative" ${c.type==='administrative'?'selected':''}>行政案件</option>
                        <option value="traffic" ${c.type==='traffic'?'selected':''}>交通事故</option>
                        <option value="cyber" ${c.type==='cyber'?'selected':''}>网络安全</option>
                        <option value="drug" ${c.type==='drug'?'selected':''}>毒品案件</option>
                        <option value="economic" ${c.type==='economic'?'selected':''}>经济犯罪</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>案发地点</label>
                    <input type="text" id="edit-case-location" value="${c.location || ''}">
                </div>
                <div class="form-group">
                    <label>案发时间</label>
                    <input type="date" id="edit-case-date" value="${c.date || ''}">
                </div>
                <div class="form-group full-width">
                    <div class="content-label-row">
                        <label><i class="fas fa-file-alt"></i> 案例内容</label>
                    </div>
                    <div class="content-editor-wrapper" id="edit-content-editor-wrapper">
                        <textarea id="edit-case-content" rows="8" placeholder="请输入完整的案例内容" style="display:none;">${c.content || ''}</textarea>
                        <div id="edit-case-content-display" class="content-display" contenteditable="true">${c.content || ''}</div>
                    </div>
                </div>
                <div class="form-group full-width">
                    <label>案例描述</label>
                    <textarea id="edit-case-description" rows="4">${c.description || ''}</textarea>
                </div>
                <div class="form-group full-width">
                    <label>关键词</label>
                    <input type="text" id="edit-case-keywords" value="${keywords}">
                </div>
                <div class="form-group full-width">
                    <label>附件列表</label>
                    <div id="edit-case-files" class="edit-file-list">
                        ${files.length > 0 ? files.map(f => `
                            <div class="edit-file-item">
                                <div class="edit-file-icon">
                                    <i class="fas fa-file${getFileIconClass(f.originalName || f.name || '')}"></i>
                                </div>
                                <div class="edit-file-info">
                                    <span class="edit-file-name">${f.originalName || f.name || '未知文件'}</span>
                                    <span class="edit-file-size">${formatFileSize(f.fileSize || f.size || 0)}</span>
                                </div>
                                <button class="edit-file-delete" onclick="removeEditFile(${f.id})" title="删除">
                                    <i class="fas fa-times"></i>
                                </button>
                            </div>
                        `).join('') : '<div class="edit-file-empty"><i class="fas fa-folder-open"></i><p>暂无附件</p></div>'}
                    </div>
                </div>
                <div class="form-group full-width">
                    <label>添加附件</label>
                    <div class="edit-upload-area" id="edit-upload-area" onclick="document.getElementById('edit-file-input').click()">
                        <input type="file" id="edit-file-input" multiple accept=".pdf,.doc,.docx,.jpg,.jpeg,.png,.mp4,.avi,.txt,.xlsx,.xls,.ppt,.pptx" onchange="handleEditFileUpload(this)" style="display:none;">
                        <div class="edit-upload-content">
                            <i class="fas fa-cloud-upload-alt"></i>
                            <h4>点击或拖拽文件到此处上传</h4>
                            <p>支持 PDF、Word、图片等格式</p>
                        </div>
                    </div>
                    <div id="edit-new-files" class="edit-new-files"></div>
                </div>
            </div>
            <div class="form-actions" style="margin-top:24px;">
                <button class="btn btn-secondary" onclick="closeModal()">取消</button>
                <button class="btn btn-primary" onclick="saveCase('${caseId}')">保存修改</button>
            </div>
        `, 'lg', () => initEditUploadDrag());
    } catch (e) {
        showToast('加载案例失败', 'error');
    }
}

// 编辑案例的新文件存储
let editNewFiles = [];

// 根据文件名获取文件图标类
function getFileIconClass(filename) {
    const ext = (filename || '').split('.').pop().toLowerCase();
    const iconMap = {
        'pdf': '-pdf',
        'doc': '-word',
        'docx': '-word',
        'xls': '-excel',
        'xlsx': '-excel',
        'ppt': '-powerpoint',
        'pptx': '-powerpoint',
        'jpg': '-image',
        'jpeg': '-image',
        'png': '-image',
        'gif': '-image',
        'mp4': '-video',
        'avi': '-video',
        'txt': '-alt'
    };
    return iconMap[ext] || '';
}

function handleEditFileUpload(input) {
    editNewFiles = Array.from(input.files);
    const container = document.getElementById('edit-new-files');
    if (!container) return;

    if (editNewFiles.length === 0) {
        container.innerHTML = '';
        return;
    }

    container.innerHTML = `
        <div class="edit-new-files-header">
            <i class="fas fa-upload"></i> 待上传文件 (${editNewFiles.length} 个)
        </div>
        ${editNewFiles.map((f, i) => `
            <div class="edit-new-file-item">
                <div class="edit-file-icon">
                    <i class="fas fa-file${getFileIconClass(f.name)}"></i>
                </div>
                <div class="edit-file-info">
                    <span class="edit-file-name">${f.name}</span>
                    <span class="edit-file-size">${formatFileSize(f.size)}</span>
                </div>
            </div>
        `).join('')}
    `;

    // 更新上传区域提示
    const uploadArea = document.getElementById('edit-upload-area');
    if (uploadArea) {
        uploadArea.querySelector('.edit-upload-content h4').textContent = `已选择 ${editNewFiles.length} 个文件`;
    }
}

// 编辑弹窗拖拽上传
function initEditUploadDrag() {
    const area = document.getElementById('edit-upload-area');
    if (!area) return;

    ['dragenter', 'dragover'].forEach(evt => {
        area.addEventListener(evt, e => {
            e.preventDefault();
            area.classList.add('dragover');
        });
    });

    ['dragleave', 'drop'].forEach(evt => {
        area.addEventListener(evt, e => {
            e.preventDefault();
            area.classList.remove('dragover');
        });
    });

    area.addEventListener('drop', e => {
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            const input = document.getElementById('edit-file-input');
            const dt = new DataTransfer();
            Array.from(files).forEach(f => dt.items.add(f));
            input.files = dt.files;
            handleEditFileUpload(input);
        }
    });
}

async function saveCase(caseId) {
    try {
        const title = document.getElementById('edit-case-title').value.trim();
        if (!title) {
            showToast('请填写案例标题', 'error');
            return;
        }

        // 获取案例内容（支持富文本和纯文本）
        const editContentDisplay = document.getElementById('edit-case-content-display');
        const editContentTextarea = document.getElementById('edit-case-content');
        let editContent = '';
        if (editContentDisplay && editContentDisplay.innerHTML.trim() && editContentDisplay.innerHTML !== '<br>') {
            editContent = cleanImportedContent(editContentDisplay.innerHTML);
        } else if (editContentTextarea) {
            editContent = editContentTextarea.value.trim();
        }

        // 如果有新文件，使用 FormData 上传
        if (editNewFiles && editNewFiles.length > 0) {
            const formData = new FormData();
            formData.append('title', title);
            formData.append('type', document.getElementById('edit-case-type').value);
            formData.append('location', document.getElementById('edit-case-location').value.trim());
            formData.append('date', document.getElementById('edit-case-date').value);
            formData.append('description', document.getElementById('edit-case-description').value.trim());
            formData.append('keywords', document.getElementById('edit-case-keywords').value.trim());
            formData.append('content', editContent);
            editNewFiles.forEach(file => {
                formData.append('files', file);
            });

            const token = localStorage.getItem('token');
            const res = await fetch(`${API}/cases/${caseId}`, {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}` },
                body: formData
            });
            const data = await res.json();
            if (!res.ok || data.ok === false) {
                throw new Error(data.msg || '更新失败');
            }
            editNewFiles = [];
        } else {
            // 没有新文件，只更新文本字段
            await api('PUT', `/cases/${caseId}`, {
                title: title,
                type: document.getElementById('edit-case-type').value,
                location: document.getElementById('edit-case-location').value.trim(),
                date: document.getElementById('edit-case-date').value,
                description: document.getElementById('edit-case-description').value.trim(),
                keywords: document.getElementById('edit-case-keywords').value.trim(),
                content: editContent
            });
        }
        showToast('案例已更新');
        closeModal();
        if (state.currentPage === 'search') {
            performSearch();
        } else {
            renderLibrary();
        }
    } catch (e) {
        showToast(e.message || '更新失败', 'error');
    }
}

// 删除案例
async function deleteCase(caseId, caseTitle) {
    const confirmed = await showConfirm({ title: `删除案例「${caseTitle || caseId}」`, message: '确定要删除这个案例吗？删除后不可恢复。', okText: '删除' });
    if (!confirmed) return;
    try {
        await api('DELETE', `/cases/${caseId}`);
        showToast('案例已删除');
        
        // 刷新当前页面
        if (state.currentPage === 'search') {
            performSearch();
        } else {
            renderLibrary();
        }
        
        // 如果当前在仪表盘页面，刷新统计数据
        if (state.currentPage === 'dashboard') {
            renderDashboard();
        }
    } catch (e) {
        showToast(e.message || '删除失败', 'error');
    }
}

// ============ 案例查询 ============
async function performSearch() {
    const keyword = document.getElementById('search-input')?.value || '';
    const type = document.getElementById('adv-type')?.value || '';
    const location = document.getElementById('adv-location')?.value || '';
    const dateFrom = document.getElementById('date-from')?.value || '';
    const dateTo = document.getElementById('date-to')?.value || '';

    try {
        const params = new URLSearchParams();
        if (keyword) params.set('keyword', keyword);
        if (type) params.set('type', type);
        if (location) params.set('location', location);
        if (dateFrom) params.set('dateFrom', dateFrom);
        if (dateTo) params.set('dateTo', dateTo);

        const sortBy = document.getElementById('sort-by')?.value || 'relevance';
        params.set('sort', sortBy);

        const data = await api('GET', `/cases/?${params.toString()}`);
        const results = data.cases || [];

        document.getElementById('results-count').textContent = `共找到 ${data.total || results.length} 个案例`;

        const resultsList = document.getElementById('results-list');
        if (resultsList) {
            resultsList.innerHTML = results.map(c => {
                const isAdmin = state.user && state.user.role === 'admin';
                const myId = state.user ? state.user.id : null;
                const canEditDelete = isAdmin || c.uploaderId === myId;
                return `
                <div class="case-card" onclick="viewCase('${c.id}')">
                    <div class="case-card-header">
                        <span class="case-type-badge">${c.typeName}</span>
                        <h4>${c.title}</h4>
                        <p>${c.id}</p>
                    </div>
                    <div class="case-card-body">
                        <p>${c.description || ''}</p>
                        <div class="case-meta">
                            <span><i class="fas fa-map-marker-alt"></i> ${c.location || '-'}</span>
                            <span><i class="fas fa-calendar"></i> ${c.date || '-'}</span>
                            <span><i class="fas fa-eye"></i> ${c.views || 0}</span>
                        </div>
                    </div>
                    <div class="case-card-footer">
                        <div class="relevance-indicator">
                            <span class="relevance-label"><i class="fas fa-bullseye"></i> 匹配度</span>
                            <div class="relevance-track">
                                <div class="relevance-fill" style="width: ${c.relevanceScore || (Math.random() * 20 + 80).toFixed(1)}%"></div>
                            </div>
                            <span class="relevance-value">${(c.relevanceScore || (Math.random() * 20 + 80)).toFixed(1)}%</span>
                        </div>
                        <div class="case-actions">
                            <button onclick="event.stopPropagation();viewCase('${c.id}')" title="查看"><i class="fas fa-eye"></i></button>
                            ${canEditDelete ? `<button onclick="event.stopPropagation();editCase('${c.id}')" title="编辑"><i class="fas fa-edit"></i></button>` : ''}
                            ${canEditDelete ? `<button onclick="event.stopPropagation();deleteCase('${c.id}', '${(c.title || '').replace(/'/g, "\\'")}' )" title="删除"><i class="fas fa-trash"></i></button>` : ''}
                        </div>
                    </div>
                </div>
            `}).join('');
        }
    } catch (e) {
        showToast('搜索失败', 'error');
    }
}

// ============ 案例导出 ============
async function loadExportCases() {
    try {
        const params = new URLSearchParams();
        params.set('status', 'approved');
        const title = document.getElementById('export-filter-title')?.value?.trim();
        const keyword = document.getElementById('export-filter-keyword')?.value?.trim();
        const type = document.getElementById('export-filter-type')?.value;
        const uploader = document.getElementById('export-filter-uploader')?.value?.trim();
        const dateFrom = document.getElementById('export-filter-date-from')?.value;
        const dateTo = document.getElementById('export-filter-date-to')?.value;

        // 案例名称和关键词合并到 keyword 参数（后端同时搜标题+描述+关键词）
        const kwParts = [];
        if (title) kwParts.push(title);
        if (keyword) kwParts.push(keyword);
        if (kwParts.length) params.set('keyword', kwParts.join(' '));
        if (type) params.set('type', type);
        if (uploader) params.set('uploader', uploader);
        if (dateFrom) params.set('createdFrom', dateFrom);
        if (dateTo) params.set('createdTo', dateTo);
        params.set('perPage', '200');

        const data = await api('GET', `/cases/?${params.toString()}`);
        state.exportCases = data.cases || [];
        state.exportSelected = [];
        renderExportTable();
    } catch (e) {
        console.error('加载导出案例失败:', e);
    }
}

function clearExportFilters() {
    ['export-filter-title', 'export-filter-keyword', 'export-filter-uploader', 'export-filter-date-from', 'export-filter-date-to'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = '';
    });
    const typeEl = document.getElementById('export-filter-type');
    if (typeEl) typeEl.value = '';
    loadExportCases();
}

function renderExportTable() {
    const tbody = document.getElementById('export-table-body');
    const emptyEl = document.getElementById('export-empty');
    const tableEl = document.getElementById('export-table');
    const countEl = document.getElementById('export-selected-count');
    const selectAllEl = document.getElementById('export-select-all');
    if (!tbody) return;

    if (state.exportCases.length === 0) {
        if (tableEl) tableEl.style.display = 'none';
        if (emptyEl) emptyEl.style.display = 'block';
        tbody.innerHTML = '';
        if (countEl) countEl.textContent = '0';
        updateExportBtn();
        return;
    }

    if (tableEl) tableEl.style.display = '';
    if (emptyEl) emptyEl.style.display = 'none';

    tbody.innerHTML = state.exportCases.map(c => {
        const checked = state.exportSelected.includes(c.id);
        const hasFiles = c.files && c.files.length > 0;
        return `<tr class="${checked ? 'selected' : ''}" onclick="toggleExportCase('${c.id}')">
            <td><input type="checkbox" ${checked ? 'checked' : ''} onclick="event.stopPropagation();toggleExportCase('${c.id}')"></td>
            <td>${c.id}</td>
            <td>${c.title}</td>
            <td>${c.typeName}</td>
            <td>${c.uploader || '-'}</td>
            <td>${c.uploadTime || '-'}</td>
            <td>${hasFiles ? `<span class="export-file-badge"><i class="fas fa-paperclip"></i> ${c.files.length}</span>` : '<span class="export-no-file">-</span>'}</td>
        </tr>`;
    }).join('');

    if (countEl) countEl.textContent = state.exportSelected.length;
    if (selectAllEl) selectAllEl.checked = state.exportSelected.length === state.exportCases.length && state.exportCases.length > 0;
    updateExportBtn();
    updateExportPreview();
}

function toggleExportCase(caseId) {
    const idx = state.exportSelected.indexOf(caseId);
    if (idx >= 0) {
        state.exportSelected.splice(idx, 1);
    } else {
        state.exportSelected.push(caseId);
    }
    renderExportTable();
}

function toggleSelectAllExportCases(checked) {
    if (checked) {
        state.exportSelected = state.exportCases.map(c => c.id);
    } else {
        state.exportSelected = [];
    }
    renderExportTable();
}

function updateExportBtn() {
    const btn = document.getElementById('export-download-btn');
    if (btn) btn.disabled = state.exportSelected.length === 0;
}

function updateExportPreview() {
    const previewEl = document.getElementById('export-preview-content');
    if (!previewEl) return;

    if (state.exportSelected.length === 0) {
        previewEl.innerHTML = `<div class="preview-placeholder"><i class="fas fa-file-export"></i><p>请选择案例后预览</p></div>`;
        return;
    }

    const selected = state.exportCases.filter(c => state.exportSelected.includes(c.id));
    previewEl.innerHTML = `<div class="export-preview-cases">${selected.map(c => {
        const hasFiles = c.files && c.files.length > 0;
        const kwList = c.keywords && c.keywords.length > 0 ? (Array.isArray(c.keywords) ? c.keywords : c.keywords.split(',')) : [];
        return `
        <div class="export-preview-case" onclick="viewCase('${c.id}')" title="点击查看详情">
            <div class="preview-case-header">
                <h4>${c.title}</h4>
                <span class="preview-case-detail-btn"><i class="fas fa-chevron-right"></i></span>
            </div>
            <div class="preview-meta">
                <span><i class="fas fa-folder"></i> ${c.typeName}</span>
                <span><i class="fas fa-map-marker-alt"></i> ${c.location || '-'}</span>
                <span><i class="fas fa-calendar"></i> ${c.date || '-'}</span>
                <span><i class="fas fa-user"></i> ${c.uploader || '-'}</span>
                <span class="${hasFiles ? 'has-attachment' : 'no-attachment'}"><i class="fas fa-paperclip"></i> ${hasFiles ? c.files.length + ' 个附件' : '无附件'}</span>
            </div>
            ${kwList.length > 0 ? `<div class="preview-keywords"><i class="fas fa-tags"></i> ${kwList.map(k => `<span class="preview-kw-tag">${k.trim()}</span>`).join('')}</div>` : ''}
        </div>`;
    }).join('')}</div>`;
}

// 格式选择卡片交互
document.addEventListener('click', (e) => {
    const card = e.target.closest('.export-format-card');
    if (card) {
        document.querySelectorAll('.export-format-card').forEach(c => c.classList.remove('active'));
        card.classList.add('active');
        card.querySelector('input[type="radio"]').checked = true;
    }
});

async function doExport() {
    if (state.exportSelected.length === 0) {
        showToast('请先选择要导出的案例', 'error');
        return;
    }

    const format = document.querySelector('input[name="export-format"]:checked')?.value || 'pdf';
    const includeAttachments = document.getElementById('export-include-attachments')?.checked || false;

    try {
        showToast('正在生成导出文件...');

        const opts = {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${localStorage.getItem('token')}`
            },
            body: JSON.stringify({
                format,
                selectedIds: state.exportSelected,
                includeAttachments
            })
        };

        const res = await fetch(`${API}/export/`, opts);

        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.msg || '导出失败');
        }

        const blob = await res.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;

        // 从 Content-Disposition 获取文件名
        const disposition = res.headers.get('Content-Disposition') || '';
        let filename = '';
        const match = disposition.match(/filename\*?=(?:UTF-8'')?([^;\n]+)/i);
        if (match) {
            filename = match[1].replace(/['"]/g, '');
            try { filename = decodeURIComponent(filename); } catch(_) {}
        }
        if (!filename) {
            const ext = includeAttachments ? 'zip' : (format === 'pdf' ? 'pdf' : 'docx');
            const ts = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
            const account = state.user?.account || 'unknown';
            filename = `${ts}_${account}${includeAttachments ? '_含附件' : ''}.${ext}`;
        }

        a.download = filename;
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(url);
        a.remove();

        showToast(`导出成功！已下载 ${state.exportSelected.length} 个案例${includeAttachments ? '（含附件）' : ''}`);
        state.exportSelected = [];
        renderExportTable();
    } catch (e) {
        showToast(e.message || '导出失败', 'error');
    }
}

// ============ 用户管理 ============
async function renderUsers(keyword = '') {
    const tbody = document.getElementById('users-table-body');
    if (!tbody) return;

    try {
        // 优先尝试从后端搜索，如果后端不支持则在前端过滤
        const params = keyword ? `?keyword=${encodeURIComponent(keyword)}` : '';
        const data = await api('GET', `/users/${params}`);
        let users = data.users || [];
        
        // 如果后端返回了所有用户（即 keyword 参数未被后端处理），则在前端进行过滤
        if (keyword && users.length > 0 && !data.total) {
            const lowerKeyword = keyword.toLowerCase();
            users = users.filter(u => 
                (u.name && u.name.toLowerCase().includes(lowerKeyword)) ||
                (u.account && u.account.toLowerCase().includes(lowerKeyword)) ||
                (u.department && u.department.toLowerCase().includes(lowerKeyword))
            );
        }
        
        state.users = users;

        tbody.innerHTML = state.users.map(user => {
            const avatarSrc = user.avatar ? `${API.replace('/api','')}${user.avatar}` : '';
            return `
            <tr>
                <td>
                    <div class="user-cell clickable" onclick="showUserProfile(${user.id})">
                        ${avatarSrc
                            ? `<img src="${avatarSrc}" alt="${user.name}" class="user-avatar-img">`
                            : `<div class="user-avatar-default"><i class="fas fa-user-shield"></i></div>`
                        }
                        <div>
                            <span class="name">${user.name}</span>
                            <span class="email">${user.email}</span>
                        </div>
                    </div>
                </td>
                <td>${user.account}</td>
                <td><span class="role-badge ${user.role}">${user.roleName}</span></td>
                <td>${user.department}</td>
                <td><span class="status-badge ${user.status}">${user.status === 'active' ? '正常' : '禁用'}</span></td>
                <td>${user.lastLogin}</td>
                <td>
                    <div class="action-btns">
                        <button class="btn-edit" onclick="editUser(${user.id})">编辑</button>
                        <button class="btn-delete" onclick="deleteUser(${user.id})">删除</button>
                    </div>
                </td>
            </tr>
        `}).join('');
    } catch (e) {
        console.error('加载用户列表失败:', e);
    }
}

// 初始化用户搜索监听
function initUserSearch() {
    const searchInput = document.getElementById('user-search');
    if (searchInput) {
        // 防抖处理，避免频繁请求
        let timeoutId;
        searchInput.addEventListener('input', (e) => {
            clearTimeout(timeoutId);
            timeoutId = setTimeout(() => {
                renderUsers(e.target.value.trim());
            }, 300);
        });
    }
}

function showAddUserModal() {
    showModal('添加用户', `
        <div class="avatar-upload-section">
            <div class="avatar-preview" id="add-avatar-preview" onclick="document.getElementById('add-avatar-input').click()">
                <div class="avatar-preview-default"><i class="fas fa-user-shield"></i></div>
                <div class="avatar-preview-overlay"><i class="fas fa-camera"></i></div>
            </div>
            <input type="file" id="add-avatar-input" accept="image/*" style="display:none" onchange="previewAvatar(this, 'add-avatar-preview')">
            <div class="avatar-upload-hint">点击上传头像</div>
        </div>
        <div class="form-grid">
            <div class="form-group">
                <label>姓名 <span class="required">*</span></label>
                <input type="text" id="new-user-name" placeholder="请输入姓名">
            </div>
            <div class="form-group">
                <label>账号 <span class="required">*</span></label>
                <input type="text" id="new-user-account" placeholder="请输入账号">
            </div>
            <div class="form-group">
                <label>邮箱 <span class="required">*</span></label>
                <input type="email" id="new-user-email" placeholder="请输入邮箱">
            </div>
            <div class="form-group">
                <label>角色 <span class="required">*</span></label>
                <select id="new-user-role">
                    <option value="teacher">教师</option>
                    <option value="student">学员</option>
                </select>
            </div>
            <div class="form-group">
                <label>部门/专业</label>
                <input type="text" id="new-user-dept" placeholder="请输入部门或专业">
            </div>
            <div class="form-group">
                <label>初始密码 <span class="required">*</span></label>
                <input type="password" id="new-user-password" placeholder="请输入初始密码">
            </div>
        </div>
        <div class="form-actions" style="margin-top: 24px;">
            <button class="btn btn-secondary" onclick="closeModal()">取消</button>
            <button class="btn btn-primary" onclick="addUser()">确认添加</button>
        </div>
    `);
}

async function addUser() {
    const name = document.getElementById('new-user-name').value.trim();
    const account = document.getElementById('new-user-account').value.trim();
    const email = document.getElementById('new-user-email').value.trim();
    const role = document.getElementById('new-user-role').value;
    const dept = document.getElementById('new-user-dept').value.trim();
    const password = document.getElementById('new-user-password').value;

    if (!name || !account || !email || !password) {
        showToast('请填写必填项', 'error');
        return;
    }

    try {
        const data = await api('POST', '/users/', { name, account, email, role, department: dept, password });
        // 上传头像
        const avatarInput = document.getElementById('add-avatar-input');
        if (avatarInput.files.length > 0 && data.user) {
            const formData = new FormData();
            formData.append('file', avatarInput.files[0]);
            const token = localStorage.getItem('token');
            await fetch(`${API}/users/${data.user.id}/avatar`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` },
                body: formData
            });
        }
        showToast('用户添加成功');
        closeModal();
        renderUsers();
    } catch (e) {
        showToast(e.message || '添加失败', 'error');
    }
}

async function editUser(userId) {
    try {
        const data = await api('GET', `/users/${userId}`);
        const user = data.user;
        const avatarSrc = user.avatar ? `${API.replace('/api','')}${user.avatar}?t=${Date.now()}` : '';
        showModal('编辑用户', `
            <div class="avatar-upload-section">
                <div class="avatar-preview" id="edit-avatar-preview" onclick="document.getElementById('edit-avatar-input').click()">
                    ${avatarSrc
                        ? `<img src="${avatarSrc}" class="avatar-preview-img">`
                        : `<div class="avatar-preview-default"><i class="fas fa-user-shield"></i></div>`
                    }
                    <div class="avatar-preview-overlay"><i class="fas fa-camera"></i></div>
                </div>
                <input type="file" id="edit-avatar-input" accept="image/*" style="display:none" onchange="previewAvatar(this, 'edit-avatar-preview')">
                <div class="avatar-upload-hint">点击更换头像</div>
            </div>
            <div class="form-grid">
                <div class="form-group">
                    <label>姓名</label>
                    <input type="text" id="edit-user-name" value="${user.name}">
                </div>
                <div class="form-group">
                    <label>账号</label>
                    <input type="text" value="${user.account}" disabled>
                </div>
                <div class="form-group">
                    <label>邮箱</label>
                    <input type="email" id="edit-user-email" value="${user.email}">
                </div>
                <div class="form-group">
                    <label>角色</label>
                    <select id="edit-user-role">
                        <option value="admin" ${user.role==='admin'?'selected':''}>超级管理员</option>
                        <option value="teacher" ${user.role==='teacher'?'selected':''}>教师</option>
                        <option value="student" ${user.role==='student'?'selected':''}>学员</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>部门/专业</label>
                    <input type="text" id="edit-user-dept" value="${user.department}">
                </div>
                <div class="form-group">
                    <label>状态</label>
                    <select id="edit-user-status">
                        <option value="active" ${user.status==='active'?'selected':''}>正常</option>
                        <option value="inactive" ${user.status==='inactive'?'selected':''}>禁用</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>重置密码</label>
                    <input type="password" id="edit-user-password" placeholder="留空则不修改">
                </div>
            </div>
            <div class="form-actions" style="margin-top: 24px;">
                <button class="btn btn-secondary" onclick="closeModal()">取消</button>
                <button class="btn btn-primary" onclick="saveUser(${userId})">保存修改</button>
            </div>
        `);
    } catch (e) {
        showToast('加载用户信息失败', 'error');
    }
}

async function saveUser(userId) {
    try {
        const body = {
            name: document.getElementById('edit-user-name').value.trim(),
            email: document.getElementById('edit-user-email').value.trim(),
            role: document.getElementById('edit-user-role').value,
            department: document.getElementById('edit-user-dept').value.trim(),
            status: document.getElementById('edit-user-status').value
        };
        const pwd = document.getElementById('edit-user-password').value;
        if (pwd) body.password = pwd;

        await api('PUT', `/users/${userId}`, body);

        // 上传头像
        const avatarInput = document.getElementById('edit-avatar-input');
        if (avatarInput && avatarInput.files.length > 0) {
            const formData = new FormData();
            formData.append('file', avatarInput.files[0]);
            const token = localStorage.getItem('token');
            await fetch(`${API}/users/${userId}/avatar`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` },
                body: formData
            });
        }

        showToast('用户信息已更新');
        closeModal();

        // 如果编辑的是当前登录用户，同步更新侧边栏信息
        if (state.user && state.user.id === userId) {
            try {
                const meData = await api('GET', '/auth/me');
                if (meData.user) {
                    state.user = meData.user;
                    localStorage.setItem('user', JSON.stringify(meData.user));
                    const userInfo = document.querySelector('.user-info');
                    if (userInfo) {
                        userInfo.querySelector('.user-name').textContent = meData.user.name;
                        userInfo.querySelector('.user-role').textContent = meData.user.roleName;
                        const avatarEl = document.getElementById('sidebar-avatar');
                        if (avatarEl) {
                            if (meData.user.avatar) {
                                avatarEl.innerHTML = `<img src="${API.replace('/api','')}${meData.user.avatar}?t=${Date.now()}" style="width:42px;height:42px;border-radius:var(--radius-full);object-fit:cover;border:2px solid var(--border-color);">`;
                            } else {
                                avatarEl.innerHTML = `<div class="user-avatar-default"><i class="fas fa-user-shield"></i></div>`;
                            }
                        }
                    }
                }
            } catch (_) {}
        }

        renderUsers();
    } catch (e) {
        showToast(e.message || '更新失败', 'error');
    }
}

async function deleteUser(userId) {
    const confirmed = await showConfirm({ title: '删除用户', message: '确定要删除这个用户吗？删除后不可恢复。', okText: '删除' });
    if (!confirmed) return;
    try {
        await api('DELETE', `/users/${userId}`);
        showToast('用户已删除');
        renderUsers();
    } catch (e) {
        showToast(e.message || '删除失败', 'error');
    }
}

async function showUserProfile(userId) {
    let user;
    if (userId === 'self' && state.user) {
        user = state.user;
    } else {
        try {
            const data = await api('GET', `/users/${userId}`);
            user = data.user;
        } catch (e) {
            showToast(e.message || '获取用户信息失败', 'error');
            return;
        }
    }
    if (!user) return;

    const avatarSrc = user.avatar ? `${API.replace('/api','')}${user.avatar}` : '';
    const statusText = user.status === 'active' ? '正常' : '禁用';
    const statusClass = user.status === 'active' ? 'active' : 'inactive';

    showModal('用户信息', `
        <div class="profile-card">
            <div class="profile-avatar">
                ${avatarSrc
                    ? `<img src="${avatarSrc}" alt="${user.name}">`
                    : `<div class="profile-avatar-default"><i class="fas fa-user-shield"></i></div>`
                }
            </div>
            <div class="profile-name">${user.name}</div>
            <span class="role-badge ${user.role}">${user.roleName}</span>
            <span class="status-badge ${statusClass}">${statusText}</span>
            <div class="profile-info-list">
                <div class="profile-info-item">
                    <span class="profile-info-label"><i class="fas fa-id-card"></i> 账号</span>
                    <span class="profile-info-value">${user.account}</span>
                </div>
                <div class="profile-info-item">
                    <span class="profile-info-label"><i class="fas fa-envelope"></i> 邮箱</span>
                    <span class="profile-info-value">${user.email || '-'}</span>
                </div>
                <div class="profile-info-item">
                    <span class="profile-info-label"><i class="fas fa-building"></i> 部门</span>
                    <span class="profile-info-value">${user.department || '-'}</span>
                </div>
                <div class="profile-info-item">
                    <span class="profile-info-label"><i class="fas fa-clock"></i> 最后登录</span>
                    <span class="profile-info-value">${user.lastLogin || '-'}</span>
                </div>
            </div>
        </div>
    `);
}

// ============ 图像脱敏模态框 ============

// 当前正在编辑的图片索引
let currentDesensitizeIndex = null;

// 打开脱敏模态框
function openDesensitizeModal(index) {
    currentDesensitizeIndex = index;
    
    // 获取图片信息
    const imgItem = document.getElementById(`img-item-${index}`);
    if (!imgItem) return;
    
    const imgName = imgItem.querySelector('.image-name')?.textContent || '图像脱敏';
    const img = document.querySelector(`#canvas-container-${index} img`);
    if (!img) return;
    
    const src = img.src;
    const fileId = imgItem.dataset.fileId || '';
    
    // 构建模态框内容
    const content = `
        <div class="desensitize-modal-content">
            <!-- 工具栏 -->
            <div class="desensitize-toolbar">
                <div class="tool-group">
                    <button class="btn-tool active" id="modal-tool-blur-${index}" onclick="setModalTool('blur', ${index})" title="模糊涂抹"><i class="fas fa-eraser"></i> 涂抹</button>
                    <button class="btn-tool" id="modal-tool-rect-${index}" onclick="setModalTool('rect', ${index})" title="矩形遮挡"><i class="far fa-square"></i> 方框</button>
                </div>
                <div class="tool-group">
                    <span class="desensitize-inline-status" id="desensitize-status-${index}" style="display:none;">
                        <i class="fas fa-spinner fa-spin"></i>
                        <span id="desensitize-status-text-${index}">AI生图中</span>
                    </span>
                    <button class="btn-tool" onclick="clearCanvas(${index})" title="还原/清除涂抹"><i class="fas fa-undo"></i> 还原</button>
                    <button class="btn-tool btn-auto-desens" onclick="autoDesensitizeImage(${index}, '${fileId}')" title="重新自动脱敏"><i class="fas fa-robot"></i> 自动</button>
                    <button class="btn-tool btn-ai-gen" onclick="triggerAIGenerate(${index})" title="AI 智能替换"><i class="fas fa-magic"></i> AI 生成</button>
                </div>
            </div>
            
            <!-- 图片显示区域 -->
            <div class="desensitize-image-area">
                <div class="canvas-container" id="modal-canvas-container-${index}" style="position:relative;display:inline-block;line-height:0;">
                    <img src="${src}" alt="原始图像" id="modal-img-${index}" style="max-width:100%;max-height:60vh;height:auto;width:auto;display:block;">
                    <canvas id="modal-mask-canvas-${index}" class="mask-canvas" style="position:absolute;top:0;left:0;z-index:10;"></canvas>
                    <canvas id="modal-preview-canvas-${index}" class="preview-canvas" style="position:absolute;top:0;left:0;z-index:5;"></canvas>
                </div>
            </div>
            
            <!-- 提示信息 -->
            <div class="desensitize-hint" style="text-align:center;margin-top:15px;color:var(--text-secondary);font-size:13px;">
                <i class="fas fa-info-circle"></i> 在左侧图片上进行脱敏操作，关闭后将自动更新右侧预览
            </div>
        </div>
    `;
    
    // 显示模态框
    showModal(imgName, content, 'xl', () => {
        // 模态框显示后初始化 Canvas
        setTimeout(() => {
            initModalCanvas(index);
        }, 100);
    });
}

// 初始化模态框中的 Canvas
function initModalCanvas(index) {
    const modalImg = document.getElementById(`modal-img-${index}`);
    const modalMaskCanvas = document.getElementById(`modal-mask-canvas-${index}`);
    const modalPreviewCanvas = document.getElementById(`modal-preview-canvas-${index}`);
    const originalMaskCanvas = document.getElementById(`mask-canvas-${index}`);
    const originalPreviewCanvas = document.getElementById(`preview-canvas-${index}`);
    
    if (!modalImg || !modalMaskCanvas) return;
    
    // 等待图片加载完成
    if (modalImg.complete) {
        setupModalCanvas(modalImg, modalMaskCanvas, modalPreviewCanvas, originalMaskCanvas, originalPreviewCanvas, index);
    } else {
        modalImg.onload = () => {
            setupModalCanvas(modalImg, modalMaskCanvas, modalPreviewCanvas, originalMaskCanvas, originalPreviewCanvas, index);
        };
    }
    
    // 窗口大小改变时重新校准
    const resizeHandler = () => {
        setTimeout(() => {
            const currentModalImg = document.getElementById(`modal-img-${index}`);
            if (currentModalImg) {
                setupModalCanvas(currentModalImg, modalMaskCanvas, modalPreviewCanvas, originalMaskCanvas, originalPreviewCanvas, index);
            }
        }, 100);
    };
    
    window.addEventListener('resize', resizeHandler);
    
    // 保存 handler 以便后续移除
    modalImg._resizeHandler = resizeHandler;
}

// 设置模态框 Canvas
function setupModalCanvas(modalImg, modalMaskCanvas, modalPreviewCanvas, originalMaskCanvas, originalPreviewCanvas, index) {
    const imgRect = modalImg.getBoundingClientRect();
    const displayWidth = imgRect.width;
    const displayHeight = imgRect.height;
    
    // 关键修复：使用图片的原始尺寸作为 Canvas 内部分辨率
    const naturalWidth = modalImg.naturalWidth || displayWidth;
    const naturalHeight = modalImg.naturalHeight || displayHeight;
    
    // 设置 Canvas 容器的 CSS 显示尺寸与图片一致
    const container = document.getElementById(`modal-canvas-container-${index}`);
    if (container) {
        container.style.width = displayWidth + 'px';
        container.style.height = displayHeight + 'px';
    }
    
    // 设置 Canvas 内部分辨率 = 图片原始尺寸（避免缩放导致的锯齿）
    modalMaskCanvas.width = naturalWidth;
    modalMaskCanvas.height = naturalHeight;
    modalMaskCanvas.style.width = displayWidth + 'px';
    modalMaskCanvas.style.height = displayHeight + 'px';
    
    // 启用抗锯齿
    const maskCtx = modalMaskCanvas.getContext('2d');
    maskCtx.imageSmoothingEnabled = true;
    maskCtx.imageSmoothingQuality = 'high';
    
    modalPreviewCanvas.width = naturalWidth;
    modalPreviewCanvas.height = naturalHeight;
    modalPreviewCanvas.style.width = displayWidth + 'px';
    modalPreviewCanvas.style.height = displayHeight + 'px';
    
    // 同样为预览 Canvas 启用抗锯齿
    const previewCtx = modalPreviewCanvas.getContext('2d');
    previewCtx.imageSmoothingEnabled = true;
    previewCtx.imageSmoothingQuality = 'high';
    
    // 复制原始 Canvas 的内容到模态框 Canvas（需要缩放）
    if (originalMaskCanvas && originalMaskCanvas.width > 0) {
        maskCtx.drawImage(originalMaskCanvas, 0, 0, naturalWidth, naturalHeight);
    }
    
    if (originalPreviewCanvas && originalPreviewCanvas.width > 0) {
        previewCtx.drawImage(originalPreviewCanvas, 0, 0, naturalWidth, naturalHeight);
    }
    
    // 绑定交互事件
    bindModalCanvasEvents(modalImg, modalMaskCanvas, modalPreviewCanvas, index, naturalWidth, naturalHeight, displayWidth, displayHeight);
}

// 绑定模态框 Canvas 事件
function bindModalCanvasEvents(modalImg, modalMaskCanvas, modalPreviewCanvas, index, naturalWidth, naturalHeight, displayWidth, displayHeight) {
    let isDrawing = false;
    let startX, startY;
    let lastX, lastY; // 记录上一个位置，用于连线
    let currentTool = 'blur'; // 默认工具
    
    const ctx = modalMaskCanvas.getContext('2d');
    
    // 计算缩放比例
    const scaleX = naturalWidth / displayWidth;
    const scaleY = naturalHeight / displayHeight;
    
    const getPos = (e) => {
        const imgRect = modalImg.getBoundingClientRect();
        const displayX = e.clientX - imgRect.left;
        const displayY = e.clientY - imgRect.top;
        
        if (displayX < 0 || displayX >= imgRect.width || displayY < 0 || displayY >= imgRect.height) {
            return { x: -1, y: -1 };
        }
        
        // 关键修复：将显示坐标转换为原始尺寸坐标
        return {
            x: displayX * scaleX,
            y: displayY * scaleY
        };
    };
    
    modalMaskCanvas.onmousedown = (e) => {
        isDrawing = true;
        const {x, y} = getPos(e);
        startX = x;
        startY = y;
        lastX = x;
        lastY = y;
        
        if (currentTool === 'blur') {
            drawBrush(ctx, x, y);
            markImageComparisonReadyForApprove(index);
            syncModalToOriginal(index);
        }
    };
    
    modalMaskCanvas.onmousemove = (e) => {
        if (!isDrawing) return;
        const {x, y} = getPos(e);
        if (x === -1) return;
        
        if (currentTool === 'blur') {
            // 使用线条连接，增强连续性
            drawSmoothLine(ctx, lastX, lastY, x, y);
            lastX = x;
            lastY = y;
            markImageComparisonReadyForApprove(index);
            syncModalToOriginal(index);
        } else if (currentTool === 'rect') {
            // 实时预览矩形（需要在显示尺寸上绘制）
            const previewCtx = modalPreviewCanvas.getContext('2d');
            previewCtx.clearRect(0, 0, modalPreviewCanvas.width, modalPreviewCanvas.height);
            previewCtx.fillStyle = 'rgba(0, 0, 0, 1)';
            previewCtx.fillRect(startX, startY, x - startX, y - startY);
        }
    };
    
    modalMaskCanvas.onmouseup = (e) => {
        if (!isDrawing) return;
        isDrawing = false;
        
        const {x, y} = getPos(e);
        
        if (currentTool === 'rect' && x !== -1) {
            // 绘制最终矩形
            ctx.fillStyle = 'rgba(0, 0, 0, 1)';
            ctx.fillRect(startX, startY, x - startX, y - startY);
            
            // 清除预览
            const previewCtx = modalPreviewCanvas.getContext('2d');
            previewCtx.clearRect(0, 0, modalPreviewCanvas.width, modalPreviewCanvas.height);
            
            markImageComparisonReadyForApprove(index);
            syncModalToOriginal(index);
        }
    };
    
    modalMaskCanvas.onmouseleave = () => {
        isDrawing = false;
    };
    
    // 保存当前工具状态
    window[`modalTool_${index}`] = currentTool;
    
    // 暴露设置工具的函数
    window.setModalTool = (tool, idx) => {
        if (idx !== index) return;
        currentTool = tool;
        window[`modalTool_${idx}`] = tool;
        
        // 更新按钮状态
        document.querySelectorAll(`#modal-tool-blur-${idx}, #modal-tool-rect-${idx}`).forEach(btn => {
            btn.classList.remove('active');
        });
        document.getElementById(`modal-tool-${tool}-${idx}`)?.classList.add('active');
    };
}

// 绘制笔刷
function drawBrush(ctx, x, y) {
    ctx.globalCompositeOperation = 'source-over';
    ctx.filter = 'none';
    ctx.fillStyle = 'rgba(0, 0, 0, 0.6)';
    
    // 关键修复：增大笔刷尺寸，减少边缘锯齿感
    const brushSize = 25;
    
    // 启用抗锯齿
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    
    ctx.beginPath();
    ctx.arc(x, y, brushSize, 0, Math.PI * 2);
    ctx.fill();
}

// 绘制平滑线条（增强连续性）
function drawSmoothLine(ctx, x1, y1, x2, y2) {
    ctx.globalCompositeOperation = 'source-over';
    ctx.filter = 'none';
    ctx.strokeStyle = 'rgba(0, 0, 0, 0.6)';
    ctx.lineWidth = 40; // 线宽是笔刷直径，确保完全覆盖
    ctx.lineCap = 'round'; // 圆头端点
    ctx.lineJoin = 'round'; // 圆角连接
    
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
}

// 同步模态框 Canvas 到原始 Canvas
function syncModalToOriginal(index) {
    const modalMaskCanvas = document.getElementById(`modal-mask-canvas-${index}`);
    const originalMaskCanvas = document.getElementById(`mask-canvas-${index}`);
    const originalPreviewCanvas = document.getElementById(`preview-canvas-${index}`);
    const resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
    const resultAutoCanvas = document.getElementById(`result-auto-canvas-${index}`);
    
    if (!modalMaskCanvas || !originalMaskCanvas) return;
    
    // 关键修复：直接 1:1 复制，无需缩放（因为内部分辨率都是原始尺寸）
    const origCtx = originalMaskCanvas.getContext('2d');
    origCtx.clearRect(0, 0, originalMaskCanvas.width, originalMaskCanvas.height);
    origCtx.drawImage(modalMaskCanvas, 0, 0);
    
    // 同步到预览 Canvas
    if (originalPreviewCanvas) {
        const previewCtx = originalPreviewCanvas.getContext('2d');
        previewCtx.clearRect(0, 0, originalPreviewCanvas.width, originalPreviewCanvas.height);
        previewCtx.drawImage(modalMaskCanvas, 0, 0);
    }
    
    // 同步到右侧结果 Canvas
    if (resultMaskCanvas) {
        const resultCtx = resultMaskCanvas.getContext('2d');
        resultCtx.clearRect(0, 0, resultMaskCanvas.width, resultMaskCanvas.height);
        resultCtx.drawImage(modalMaskCanvas, 0, 0);
    }
}

// 清除 Canvas（还原）
function clearCanvas(index) {
    const maskCanvas = document.getElementById(`mask-canvas-${index}`);
    const previewCanvas = document.getElementById(`preview-canvas-${index}`);
    const resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
    const modalMaskCanvas = document.getElementById(`modal-mask-canvas-${index}`);
    const modalPreviewCanvas = document.getElementById(`modal-preview-canvas-${index}`);
    
    if (maskCanvas) {
        const ctx = maskCanvas.getContext('2d');
        ctx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
    }
    
    if (previewCanvas) {
        const ctx = previewCanvas.getContext('2d');
        ctx.clearRect(0, 0, previewCanvas.width, previewCanvas.height);
    }
    
    if (resultMaskCanvas) {
        const ctx = resultMaskCanvas.getContext('2d');
        ctx.clearRect(0, 0, resultMaskCanvas.width, resultMaskCanvas.height);
    }
    
    if (modalMaskCanvas) {
        const ctx = modalMaskCanvas.getContext('2d');
        ctx.clearRect(0, 0, modalMaskCanvas.width, modalMaskCanvas.height);
    }
    
    if (modalPreviewCanvas) {
        const ctx = modalPreviewCanvas.getContext('2d');
        ctx.clearRect(0, 0, modalPreviewCanvas.width, modalPreviewCanvas.height);
    }
}

// ============ 通用 ============

// 图片预览函数
// 当前预览的图片列表和索引
let currentImageList = [];
let currentImageIndex = 0;
let currentImagePreviewOnClose = null;

function previewImage(src, title = '图片预览', imageList = null, index = 0, onClose = null) {
    // 如果传入了图片列表，则支持左右切换
    if (imageList && imageList.length > 1) {
        currentImageList = imageList;
        currentImageIndex = index;
    }
    // 如果传入了图片列表，则支持左右切换
    if (imageList && imageList.length > 1) {
        currentImageList = imageList;
        currentImageIndex = index;
    } else {
        currentImageList = [{ src, title }];
        currentImageIndex = 0;
    }
    currentImagePreviewOnClose = onClose;

    renderImagePreview();
}

function renderImagePreview() {
    const img = currentImageList[currentImageIndex];
    const hasPrev = currentImageIndex > 0;
    const hasNext = currentImageIndex < currentImageList.length - 1;

    showModal(img.title || '图片预览', `
        <div class="attachment-preview-modal">
            <div class="image-preview-container" style="position:relative;display:flex;align-items:center;justify-content:center;">
                ${hasPrev ? `<button class="nav-btn prev" onclick="switchImage(-1)"><i class="fas fa-chevron-left"></i></button>` : ''}
                <img src="${img.src}" alt="${img.title}" style="max-width:100%;max-height:70vh;cursor:zoom-out;" onclick="closeModal()">
                ${hasNext ? `<button class="nav-btn next" onclick="switchImage(1)"><i class="fas fa-chevron-right"></i></button>` : ''}
            </div>
            <div class="image-preview-info" style="text-align:center;margin-top:10px;color:var(--text-secondary);font-size:14px;display:flex;justify-content:center;align-items:center;gap:15px;">
                ${currentImageList.length > 1 ? `<span>${currentImageIndex + 1} / ${currentImageList.length}</span>` : ''}
                ${img.isDesensitized ? '<span style="color:var(--success-color);"><i class="fas fa-shield-alt"></i> 已脱敏</span>' : ''}
            </div>
        </div>
    `, 'xl', null, currentImagePreviewOnClose);
}

function switchImage(direction) {
    const newIndex = currentImageIndex + direction;
    if (newIndex >= 0 && newIndex < currentImageList.length) {
        currentImageIndex = newIndex;
        renderImagePreview();
    }
}

function showModal(title, content, size = '', onShow = null, onClose = null) {
    const modal = document.getElementById('modal');
    const modalContent = modal.querySelector('.modal-content');
    document.getElementById('modal-title').textContent = title;
    document.getElementById('modal-body').innerHTML = content;

    // 清除之前的大小类
    modalContent.classList.remove('modal-lg', 'modal-xl');

    // 添加新的大小类
    if (size === 'lg') {
        modalContent.classList.add('modal-lg');
    } else if (size === 'xl') {
        modalContent.classList.add('modal-xl');
    }

    modal.classList.add('active');

    // 保存关闭回调
    modal._onCloseCallback = onClose;

    // 显示后回调
    if (typeof onShow === 'function') {
        setTimeout(onShow, 50);
    }
}

function closeModal(returnToCase = false) {
    const modal = document.getElementById('modal');
    const modalContent = modal.querySelector('.modal-content');
    
    // 如果正在编辑脱敏，同步到右侧
    if (currentDesensitizeIndex !== null) {
        syncModalToOriginal(currentDesensitizeIndex);
        
        // 移除 resize 监听器
        const modalImg = document.getElementById(`modal-img-${currentDesensitizeIndex}`);
        if (modalImg && modalImg._resizeHandler) {
            window.removeEventListener('resize', modalImg._resizeHandler);
            modalImg._resizeHandler = null;
        }
        
        currentDesensitizeIndex = null;
    }
    
    modal.classList.remove('active');
    // 清除大小类
    modalContent.classList.remove('modal-lg', 'modal-xl');

    // 执行关闭回调
    if (modal._onCloseCallback) {
        const callback = modal._onCloseCallback;
        modal._onCloseCallback = null;
        setTimeout(callback, 100);
    }

    // 如果需要返回案件详情
    if (returnToCase && _currentCaseId) {
        setTimeout(() => viewCase(_currentCaseId), 100);
    }
}

// ============ 图像脱敏增强功能 ============
let currentTool = 'blur'; // blur, rect
const canvasStates = {};

// 初始化工具
function setTool(tool, index) {
    currentTool = tool;
    const item = document.getElementById(`img-item-${index}`);
    if (item) {
        item.querySelectorAll('.btn-tool').forEach(btn => btn.classList.remove('active'));
        const activeBtn = item.querySelector(`button[onclick*="setTool('${tool}', ${index})"]`);
        if (activeBtn) activeBtn.classList.add('active');
    }
}

// 初始化 Canvas
// 初始化 Canvas（仅设置尺寸，不绑定事件，因为交互在模态框中）
function initCanvas(img, index) {
    const container = document.getElementById(`canvas-container-${index}`);
    const canvas = document.getElementById(`mask-canvas-${index}`);
    const previewCanvas = document.getElementById(`preview-canvas-${index}`);
    if (!container || !canvas || !previewCanvas) return;

    const ctx = canvas.getContext('2d');
    const pCtx = previewCanvas.getContext('2d');
    
    // 关键修复：启用抗锯齿，减少边缘锯齿
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    pCtx.imageSmoothingEnabled = true;
    pCtx.imageSmoothingQuality = 'high';

    // 设置 Canvas 尺寸
    const updateCanvasSize = () => {
        const imgRect = img.getBoundingClientRect();
        const displayWidth = imgRect.width;
        const displayHeight = imgRect.height;
        
        // 关键修复：使用图片的原始尺寸作为 Canvas 内部分辨率
        const naturalWidth = img.naturalWidth || displayWidth;
        const naturalHeight = img.naturalHeight || displayHeight;
        
        if (canvas.width !== naturalWidth || canvas.height !== naturalHeight) {
            // 保存当前内容
            const tempCanvas = document.createElement('canvas');
            tempCanvas.width = canvas.width;
            tempCanvas.height = canvas.height;
            const tempCtx = tempCanvas.getContext('2d');
            tempCtx.drawImage(canvas, 0, 0);
            
            // 更新尺寸为原始尺寸
            canvas.width = naturalWidth;
            canvas.height = naturalHeight;
            previewCanvas.width = naturalWidth;
            previewCanvas.height = naturalHeight;
            
            // CSS 显示尺寸设置为显示尺寸
            canvas.style.width = displayWidth + 'px';
            canvas.style.height = displayHeight + 'px';
            canvas.style.position = 'absolute';
            canvas.style.left = '0';
            canvas.style.top = '0';
            
            previewCanvas.style.width = displayWidth + 'px';
            previewCanvas.style.height = displayHeight + 'px';
            previewCanvas.style.position = 'absolute';
            previewCanvas.style.left = '0';
            previewCanvas.style.top = '0';
            
            // 恢复内容（缩放到原始尺寸）
            ctx.drawImage(tempCanvas, 0, 0, naturalWidth, naturalHeight);
        }
        
        // 同时更新右侧 Canvas
        updateResultCanvasSize(index);
    };
    
    // 等待图片加载完成后设置尺寸
    if (img.complete) {
        updateCanvasSize();
    } else {
        img.onload = updateCanvasSize;
    }
    
    // 窗口大小改变时重新校准
    window.addEventListener('resize', () => {
        setTimeout(updateCanvasSize, 100);
    });
}

// 更新右侧 Canvas 尺寸，确保与左侧完全一致
function updateResultCanvasSize(index) {
    const resultImg = document.getElementById(`result-img-${index}`);
    const resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
    const resultAutoCanvas = document.getElementById(`result-auto-canvas-${index}`);
    
    if (!resultImg || !resultMaskCanvas) return;
    
    const imgRect = resultImg.getBoundingClientRect();
    const displayWidth = imgRect.width;
    const displayHeight = imgRect.height;
    
    // 关键修复：使用图片的原始尺寸作为 Canvas 内部分辨率
    const naturalWidth = resultImg.naturalWidth || displayWidth;
    const naturalHeight = resultImg.naturalHeight || displayHeight;
    
    // 更新右侧涂抹 Canvas（内部分辨率 = 原始尺寸）
    if (resultMaskCanvas.width !== naturalWidth || resultMaskCanvas.height !== naturalHeight) {
        resultMaskCanvas.width = naturalWidth;
        resultMaskCanvas.height = naturalHeight;
        resultMaskCanvas.style.width = displayWidth + 'px';
        resultMaskCanvas.style.height = displayHeight + 'px';
        resultMaskCanvas.style.position = 'absolute';
        resultMaskCanvas.style.left = '0';
        resultMaskCanvas.style.top = '0';
        
        // 启用抗锯齿
        const rCtx = resultMaskCanvas.getContext('2d');
        rCtx.imageSmoothingEnabled = true;
        rCtx.imageSmoothingQuality = 'high';
    }
    
    // 更新右侧自动脱敏 Canvas
    if (resultAutoCanvas) {
        if (resultAutoCanvas.width !== naturalWidth || resultAutoCanvas.height !== naturalHeight) {
            resultAutoCanvas.width = naturalWidth;
            resultAutoCanvas.height = naturalHeight;
            resultAutoCanvas.style.width = displayWidth + 'px';
            resultAutoCanvas.style.height = displayHeight + 'px';
            resultAutoCanvas.style.position = 'absolute';
            resultAutoCanvas.style.left = '0';
            resultAutoCanvas.style.top = '0';
            
            // 启用抗锯齿
            const aCtx = resultAutoCanvas.getContext('2d');
            aCtx.imageSmoothingEnabled = true;
            aCtx.imageSmoothingQuality = 'high';
        }
    }
}

function markImageComparisonReadyForApprove(index) {
    const item = document.getElementById(`img-item-${index}`);
    if (item) item.dataset.includeOnApprove = 'true';
}

function markImageComparisonPreviewOnly(index) {
    const item = document.getElementById(`img-item-${index}`);
    if (item) item.dataset.includeOnApprove = 'false';
}

// 同步 Canvas 内容到右侧结果图
function syncToResult(index, originalImg, tempCanvas = null) {
    const resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
    const maskCanvas = document.getElementById(`mask-canvas-${index}`);
    if (!resultMaskCanvas || !maskCanvas) return;

    const rCtx = resultMaskCanvas.getContext('2d');
    rCtx.clearRect(0, 0, resultMaskCanvas.width, resultMaskCanvas.height);

    // 两侧 Canvas 内部分辨率都是原始尺寸，直接 1:1 绘制
    rCtx.drawImage(maskCanvas, 0, 0);

    // 如果有临时预览（如拖动中的矩形），也画上去
    if (tempCanvas) {
        rCtx.drawImage(tempCanvas, 0, 0);
    }
}

function buildTokenizedImageUrl(url) {
    if (!url) return '';
    const token = localStorage.getItem('token') || '';
    if (!token || url.includes('token=')) return url;
    return `${url}${url.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`;
}

function applyAiGeneratedImageResult(index, result) {
    if (!result) return;
    const item = document.getElementById(`img-item-${index}`);
    const previewUrl = buildTokenizedImageUrl(result.desensitizedUrl || '');
    if (item) item.dataset.includeOnApprove = 'true';

    const resultImg = document.getElementById(`result-img-${index}`);
    if (resultImg && previewUrl) {
        resultImg.src = `${previewUrl}${previewUrl.includes('?') ? '&' : '?'}t=${Date.now()}`;
    }

    const modalImg = document.getElementById(`modal-img-${index}`);
    if (modalImg && previewUrl) {
        modalImg.onload = () => {
            setTimeout(() => initModalCanvas(index), 50);
        };
        modalImg.src = `${previewUrl}${previewUrl.includes('?') ? '&' : '?'}t=${Date.now()}`;
    }

    const status = item?.querySelector('.image-process-status');
    if (status) {
        status.textContent = 'AI智能替换';
        status.title = 'AI智能替换';
    }

    const mergedResult = { ...result, includeOnApprove: true };
    state.previewImageResults = mergeImageResultsByFileId(
        state.previewImageResults && state.previewImageResults.length > 0 ? state.previewImageResults : buildPreviewImageResults(state.currentPreviewCase),
        [mergedResult]
    );
    const desensitizedData = ensureDesensitizedDataForImagePreview();
    desensitizedData.imageResults = mergeImageResultsByFileId(desensitizedData.imageResults || [], [mergedResult]);
}

// 单张图片 AI 生成：调用 ComfyUI，并带上正文脱敏后的替换映射保持一致性。
async function triggerAIGenerate(index) {
    if (isSingleImageAiGenerating) {
        showToast('AI生图中，请稍候...', 'info');
        return;
    }

    const imgItem = document.getElementById(`img-item-${index}`);
    const fileId = imgItem?.dataset.fileId;
    if (!fileId) {
        showToast('未找到图片文件编号', 'error');
        return;
    }

    isSingleImageAiGenerating = true;
    showProcessingOverlay('AI生图中，请稍候...');
    setDesensitizeToolbarDisabled(true);
    setDesensitizeInlineStatus(index, 'AI生图中');

    try {
        const data = await api('POST', `/cases/files/${fileId}/ai-generate`, {
            knownReplacements: (state.desensitizedData && state.desensitizedData.replacements) || []
        });
        if (!data.result || !data.result.desensitizedUrl) {
            showToast('AI 生成完成，但未返回处理后图', 'warning');
            return;
        }
        applyAiGeneratedImageResult(index, data.result);
        showToast('AI生成成功', 'success');
    } catch (e) {
        console.error(e);
        showToast(e.message || 'AI 生成失败', 'error');
    } finally {
        isSingleImageAiGenerating = false;
        setDesensitizeToolbarDisabled(false);
        hideDesensitizeInlineStatus(index);
        hideProcessingOverlay();
    }
}

// 还原/清除 Canvas 涂抹
function clearCanvas(index) {
    // 检测是否在模态框中
    const isInModal = currentDesensitizeIndex === index;
    
    if (isInModal) {
        // 清除模态框中的 Canvas
        const modalMaskCanvas = document.getElementById(`modal-mask-canvas-${index}`);
        const modalPreviewCanvas = document.getElementById(`modal-preview-canvas-${index}`);
        const modalImg = document.getElementById(`modal-img-${index}`);
        
        if (modalMaskCanvas) {
            const ctx = modalMaskCanvas.getContext('2d');
            ctx.clearRect(0, 0, modalMaskCanvas.width, modalMaskCanvas.height);
        }
        
        if (modalPreviewCanvas) {
            const pCtx = modalPreviewCanvas.getContext('2d');
            pCtx.clearRect(0, 0, modalPreviewCanvas.width, modalPreviewCanvas.height);
        }
        
        // 关键修复：将模态框中的图片切换回原始图片
        if (modalImg) {
            // 从左侧小图获取原始图片 URL
            const originalImg = document.querySelector(`#canvas-container-${index} img`);
            if (originalImg) {
                modalImg.src = originalImg.src;
                
                // 等待图片加载完成后重新初始化 Canvas 尺寸
                modalImg.onload = () => {
                    setTimeout(() => {
                        initModalCanvas(index);
                    }, 50);
                };
            }
        }
        
        // 关键修复：同步清除主页面的 Canvas
        const canvas = document.getElementById(`mask-canvas-${index}`);
        const previewCanvas = document.getElementById(`preview-canvas-${index}`);
        const resultAutoCanvas = document.getElementById(`result-auto-canvas-${index}`);
        const resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
        const resultImg = document.getElementById(`result-img-${index}`);
        
        if (canvas) {
            const ctx = canvas.getContext('2d');
            ctx.clearRect(0, 0, canvas.width, canvas.height);
        }
        
        if (previewCanvas) {
            const pCtx = previewCanvas.getContext('2d');
            pCtx.clearRect(0, 0, previewCanvas.width, previewCanvas.height);
        }
        
        if (resultAutoCanvas) {
            const aCtx = resultAutoCanvas.getContext('2d');
            aCtx.clearRect(0, 0, resultAutoCanvas.width, resultAutoCanvas.height);
        }
        
        if (resultMaskCanvas) {
            const rCtx = resultMaskCanvas.getContext('2d');
            rCtx.clearRect(0, 0, resultMaskCanvas.width, resultMaskCanvas.height);
        }
        
        // 将右侧底图切换回原始图片
        if (resultImg) {
            const token = localStorage.getItem('token');
            const container = resultImg.closest('.image-comparison-item');
            if (container) {
                const originalImg = container.querySelector('.image-side.original img');
                if (originalImg) {
                    resultImg.src = originalImg.src;
                }
            }
        }
        
        markImageComparisonPreviewOnly(index);
        showToast('已还原原始图像', 'success');
    } else {
        // 主页面模式：清除所有相关 Canvas
        const canvas = document.getElementById(`mask-canvas-${index}`);
        const previewCanvas = document.getElementById(`preview-canvas-${index}`);
        const resultAutoCanvas = document.getElementById(`result-auto-canvas-${index}`);
        const resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
        const resultImg = document.getElementById(`result-img-${index}`);
        
        // 1. 清除左侧永久层
        if (canvas) {
            const ctx = canvas.getContext('2d');
            ctx.clearRect(0, 0, canvas.width, canvas.height);
        }
        
        // 2. 清除左侧临时预览层
        if (previewCanvas) {
            const pCtx = previewCanvas.getContext('2d');
            pCtx.clearRect(0, 0, previewCanvas.width, previewCanvas.height);
        }
        
        // 3. 清除右侧自动脱敏层（恢复到纯原图状态）
        if (resultAutoCanvas) {
            const aCtx = resultAutoCanvas.getContext('2d');
            aCtx.clearRect(0, 0, resultAutoCanvas.width, resultAutoCanvas.height);
        }
        
        // 4. 清除右侧手动涂抹层
        if (resultMaskCanvas) {
            const rCtx = resultMaskCanvas.getContext('2d');
            rCtx.clearRect(0, 0, resultMaskCanvas.width, resultMaskCanvas.height);
        }
        
        // 5. 关键交互：点击还原时，将右侧底图强制切换回原始图片
        if (resultImg) {
            // 重新获取 token 以确保链接有效
            const token = localStorage.getItem('token');
            // 假设 fileId 可以从全局状态或 DOM 属性中获取，这里通过查找最近的 image-side 获取
            const container = resultImg.closest('.image-comparison-item');
            if (container) {
                const originalImg = container.querySelector('.image-side.original img');
                if (originalImg) {
                    resultImg.src = originalImg.src;
                }
            }
        }
        
        markImageComparisonPreviewOnly(index);
        showToast('已还原原始图像', 'success');
    }
}

// 重新执行自动脱敏
async function autoDesensitizeImage(index, fileId) {
    // 检测是否在模态框中
    const isInModal = currentDesensitizeIndex === index;
    
    // 根据是否在模态框中选择不同的元素
    let resultImg, resultMaskCanvas, resultAutoCanvas;
    if (isInModal) {
        resultImg = document.getElementById(`modal-img-${index}`);
        resultMaskCanvas = document.getElementById(`modal-mask-canvas-${index}`);
        // 模态框中没有单独的 auto canvas，直接使用主图片
    } else {
        resultImg = document.getElementById(`result-img-${index}`);
        resultMaskCanvas = document.getElementById(`result-mask-canvas-${index}`);
        resultAutoCanvas = document.getElementById(`result-auto-canvas-${index}`);
    }
    
    if (!resultImg) return;

    showToast('正在启动 AI 视觉引擎进行自动脱敏...', 'info');
    
    // 1. 先清除手动涂抹
    clearCanvas(index);

    try {
        const token = localStorage.getItem('token');
        // 调用后端单张图像脱敏接口
        const res = await fetch(`/api/cases/files/${fileId}/desensitize`, {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${token}` }
        });

        if (res.ok) {
            const data = await res.json();
            if (data.ok && data.desensitized_url) {
                const newUrl = data.desensitized_url + '?t=' + Date.now();
                const mainItem = document.getElementById(`img-item-${index}`);
                if (mainItem) mainItem.dataset.includeOnApprove = 'true';
                
                // 创建一个临时图片来加载脱敏后的图像
                const tempImg = new Image();
                tempImg.crossOrigin = 'anonymous';
                tempImg.onload = () => {
                    if (isInModal) {
                        // 在模态框中：直接替换图片 src
                        resultImg.src = newUrl;
                        
                        // 关键修复：等待图片加载完成后重新初始化 Canvas
                        resultImg.onload = () => {
                            setTimeout(() => {
                                // 重新初始化模态框 Canvas（使用新的图片原始尺寸）
                                initModalCanvas(index);
                                syncModalToOriginal(index);
                                
                                // 额外同步：更新主页面的右侧预览图片
                                const mainResultImg = document.getElementById(`result-img-${index}`);
                                if (mainResultImg) {
                                    mainResultImg.src = newUrl;
                                }
                            }, 100);
                        };
                    } else {
                        // 在主页面中：将脱敏图像绘制到 result-auto-canvas 上
                        if (resultAutoCanvas && resultImg) {
                            resultAutoCanvas.width = resultImg.clientWidth;
                            resultAutoCanvas.height = resultImg.clientHeight;
                            const autoCtx = resultAutoCanvas.getContext('2d');
                            autoCtx.clearRect(0, 0, resultAutoCanvas.width, resultAutoCanvas.height);
                            autoCtx.drawImage(tempImg, 0, 0, resultAutoCanvas.width, resultAutoCanvas.height);
                        }
                    }
                    showToast(`自动脱敏完成！已切换到脱敏视图`, 'success');
                };
                tempImg.src = newUrl;
            } else {
                showToast('自动脱敏处理完成，但未发现明显敏感目标', 'warning');
            }
        } else {
            throw new Error('Backend processing failed');
        }
    } catch (e) {
        console.error(e);
        showToast('自动脱敏服务暂时不可用，请尝试手动涂抹', 'error');
    }
}

// ============ 头像预览 ============
function previewAvatar(input, previewId) {
    const file = input.files[0];
    if (!file) return;
    if (!file.type.startsWith('image/')) {
        showToast('请选择图片文件', 'error');
        input.value = '';
        return;
    }
    const reader = new FileReader();
    reader.onload = (e) => {
        const preview = document.getElementById(previewId);
        if (preview) {
            preview.innerHTML = `<img src="${e.target.result}" class="avatar-preview-img"><div class="avatar-preview-overlay"><i class="fas fa-camera"></i></div>`;
        }
    };
    reader.readAsDataURL(file);
}

// 折叠/展开区块
function toggleSection(sectionId) {
    const section = document.getElementById(sectionId);
    if (section) {
        section.classList.toggle('collapsed');
    }
}

function showToast(message, type = 'success') {
    const toast = document.getElementById('toast');
    const toastMessage = document.getElementById('toast-message');
    toastMessage.textContent = message;
    toast.className = 'toast show' + (type === 'error' ? ' error' : '');
    setTimeout(() => toast.classList.remove('show'), 3000);
}

// ============ 确认弹窗 ============
function showConfirm({ title = '确认操作', message = '确定要执行此操作吗？', icon = 'danger', okText = '确定', cancelText = '取消' } = {}) {
    return new Promise((resolve) => {
        const overlay = document.getElementById('confirmOverlay');
        const iconEl = document.getElementById('confirmIcon');
        const titleEl = document.getElementById('confirmTitle');
        const messageEl = document.getElementById('confirmMessage');
        const okBtn = document.getElementById('confirmOk');
        const cancelBtn = document.getElementById('confirmCancel');

        titleEl.textContent = title;
        messageEl.textContent = message;
        okBtn.textContent = okText;
        cancelBtn.textContent = cancelText;

        // 设置图标类型
        iconEl.className = 'confirm-icon';
        okBtn.className = 'confirm-btn confirm-ok';
        if (icon === 'warning') {
            iconEl.classList.add('warning');
            okBtn.classList.add('warning');
            iconEl.innerHTML = '<i class="fas fa-exclamation-circle"></i>';
        } else {
            iconEl.innerHTML = '<i class="fas fa-exclamation-triangle"></i>';
        }

        overlay.classList.add('active');

        const cleanup = (result) => {
            overlay.classList.remove('active');
            okBtn.removeEventListener('click', onOk);
            cancelBtn.removeEventListener('click', onCancel);
            overlay.removeEventListener('click', onOverlayClick);
            resolve(result);
        };

        const onOk = () => cleanup(true);
        const onCancel = () => cleanup(false);
        const onOverlayClick = (e) => { if (e.target === overlay) cleanup(false); };

        okBtn.addEventListener('click', onOk);
        cancelBtn.addEventListener('click', onCancel);
        overlay.addEventListener('click', onOverlayClick);
    });
}

// ============ 设置菜单 & 主题切换 ============
function toggleSettingsMenu() {
    const dropdown = document.getElementById('settings-dropdown');
    if (!dropdown) return;
    dropdown.classList.toggle('show');
    // 关闭通知面板
    const panel = document.getElementById('notification-panel');
    if (panel) panel.classList.remove('show');
}

// 点击外部关闭设置菜单
document.addEventListener('click', (e) => {
    const wrapper = e.target.closest('.settings-wrapper');
    if (!wrapper) {
        const dropdown = document.getElementById('settings-dropdown');
        if (dropdown) dropdown.classList.remove('show');
    }
});

function toggleTheme() {
    const html = document.documentElement;
    const isLight = html.getAttribute('data-theme') === 'light';
    const newTheme = isLight ? 'dark' : 'light';
    html.setAttribute('data-theme', newTheme);
    localStorage.setItem('theme', newTheme);
    updateThemeUI(newTheme);
}

function updateThemeUI(theme) {
    const icon = document.getElementById('theme-icon');
    const label = document.getElementById('theme-label');
    if (theme === 'light') {
        if (icon) icon.className = 'fas fa-sun';
        if (label) label.textContent = '浅色模式';
    } else {
        if (icon) icon.className = 'fas fa-moon';
        if (label) label.textContent = '深色模式';
    }
}

// 页面加载时恢复主题
(function initTheme() {
    const saved = localStorage.getItem('theme') || 'dark';
    document.documentElement.setAttribute('data-theme', saved);
    // 延迟更新UI，确保DOM已渲染
    setTimeout(() => updateThemeUI(saved), 0);
})();

function logout() {
    showConfirm({ title: '退出登录', message: '确定要退出登录吗？', icon: 'warning', okText: '退出', cancelText: '取消' }).then(confirmed => {
        if (!confirmed) return;
        localStorage.removeItem('token');
        localStorage.removeItem('user');
        window.location.href = 'login.html';
    });
}

// ============ 文件下载 ============
function downloadFile(caseId, fileId, fileName) {
    const token = localStorage.getItem('token');
    const url = `${API}/cases/${caseId}/files/${fileId}/download`;
    fetch(url, {
        headers: { 'Authorization': `Bearer ${token}` }
    }).then(res => {
        if (!res.ok) throw new Error('下载失败');
        return res.blob();
    }).then(blob => {
        const a = document.createElement('a');
        a.href = window.URL.createObjectURL(blob);
        a.download = fileName;
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(a.href);
        a.remove();
    }).catch(e => {
        showToast('文件下载失败', 'error');
    });
}

// ============ 删除已上传文件 ============
async function deleteUploadedFile(caseId, fileId, fileName) {
    if (!await showConfirm({ title: '删除附件', message: `确定要删除附件"${fileName}"吗？删除后不可恢复。`, okText: '删除' })) return;
    try {
        await api('DELETE', `/cases/${caseId}/files/${fileId}`);
        // 从 DOM 中移除该文件项
        const fileItem = document.getElementById(`file-item-${fileId}`);
        if (fileItem) {
            fileItem.style.transition = 'all 0.3s ease';
            fileItem.style.opacity = '0';
            fileItem.style.transform = 'translateX(20px)';
            setTimeout(() => fileItem.remove(), 300);
        }
        // 更新附件计数
        const filesSection = document.querySelector('.detail-files h4');
        if (filesSection) {
            const remaining = document.querySelectorAll('.file-item').length - 1;
            if (remaining <= 0) {
                const detailFiles = document.querySelector('.detail-files');
                if (detailFiles) {
                    detailFiles.innerHTML = '<h4>附件文件 (0)</h4><div style="color:var(--text-secondary);font-size:14px;margin-top:8px;">暂无附件</div>';
                }
            } else {
                filesSection.textContent = `附件文件 (${remaining})`;
            }
        }
        showToast(`附件"${fileName}"已删除`);
    } catch (e) {
        showToast(e.message || '删除附件失败', 'error');
    }
}

// 模态框外部点击关闭
document.getElementById('modal')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal') closeModal();
});

// ============ 通知系统 ============
async function loadNotifications() {
    try {
        const data = await api('GET', '/cases/notifications?unread=1');
        const notifications = data.notifications || [];
        const unreadCount = data.unreadCount || 0;
        const badge = document.getElementById('notification-badge');
        const countEl = document.getElementById('notification-count');
        const listEl = document.getElementById('notification-list');
        const readAllBtn = document.getElementById('notification-read-all-btn');

        // 徽章只显示未读数
        if (unreadCount > 0) {
            if (badge) { badge.style.display = 'flex'; badge.textContent = unreadCount > 99 ? '99+' : unreadCount; }
            if (readAllBtn) readAllBtn.style.display = 'inline';
        } else {
            if (badge) badge.style.display = 'none';
            if (readAllBtn) readAllBtn.style.display = 'none';
        }

        if (countEl) countEl.textContent = notifications.length > 0 ? `共 ${notifications.length} 条` : '';

        if (notifications.length > 0) {
            listEl.innerHTML = notifications.map(n => {
                const iconClass = n.msgType === 'reject' ? 'fa-times-circle' : 'fa-check-circle';
                const iconColor = n.msgType === 'reject' ? 'notification-icon-reject' : '';
                const readClass = n.isRead ? ' notification-read' : '';
                return `
                <div class="notification-item${readClass}" data-msg-id="${n.id}" onclick="handleNotificationClick(${n.id}, '${n.caseId}')">
                    <div class="notification-item-icon ${iconColor}">
                        <i class="fas ${iconClass}"></i>
                    </div>
                    <div class="notification-item-content">
                        <p>${n.content || n.title}</p>
                        <span class="notification-item-time">${n.time}</span>
                    </div>
                    ${!n.isRead ? '<div class="notification-unread-dot"></div>' : ''}
                </div>
            `}).join('');
        } else {
            listEl.innerHTML = '<div class="notification-empty">暂无通知</div>';
        }
    } catch (e) {
        console.error('加载通知失败:', e);
    }
}

function toggleNotifications(e) {
    e.stopPropagation();
    const panel = document.getElementById('notification-panel');
    if (panel) panel.classList.toggle('show');
    // 关闭设置菜单
    const settings = document.getElementById('settings-dropdown');
    if (settings) settings.classList.remove('show');
}

// 点击页面其他区域关闭通知面板
document.addEventListener('click', (e) => {
    const panel = document.getElementById('notification-panel');
    if (panel && panel.classList.contains('show')) {
        const wrapper = document.querySelector('.notification-wrapper');
        if (wrapper && !wrapper.contains(e.target)) {
            panel.classList.remove('show');
        }
    }
});

async function handleNotificationClick(msgId, caseId) {
    const panel = document.getElementById('notification-panel');
    if (panel) panel.classList.remove('show');

    // 标记为已读
    if (msgId) {
        try {
            await api('POST', `/cases/notifications/${msgId}/read`);
            await loadNotifications();
        } catch (_) {}
    }

    // 跳转到案例详情
    if (caseId) navigateToLibraryAndShow(caseId);
}

async function markAllNotificationsRead() {
    try {
        await api('POST', '/cases/notifications/read-all');
        await loadNotifications();
    } catch (e) {
        console.error('标记已读失败:', e);
    }
}

// 从日志/通知跳转到案例库并展示案例详情
function navigateToLibraryAndShow(caseId) {
    state.filters = { type: '', status: '', keyword: '', desensitized: '' };
    state.currentPage = 'library';

    document.querySelectorAll('.nav-item').forEach(i => i.classList.remove('active'));
    const libraryNav = document.querySelector('.nav-item[data-page="library"]');
    if (libraryNav) libraryNav.classList.add('active');
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.getElementById('library-page').classList.add('active');
    document.getElementById('page-title').textContent = '案例库';

    const filterType = document.getElementById('filter-type');
    const filterStatus = document.getElementById('filter-status');
    const filterKeyword = document.getElementById('filter-keyword');
    if (filterType) filterType.value = '';
    if (filterStatus) filterStatus.value = '';
    if (filterKeyword) filterKeyword.value = '';

    updateFilterHint();
    renderLibrary().then(() => {
        if (caseId) viewCase(caseId);
    });
}

// 启动
document.addEventListener('DOMContentLoaded', init);
