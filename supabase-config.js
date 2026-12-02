/* ═══════════════════════════════════════════════════
   supabase-config.js — AIRBRIDGE DB 설정
   ※ 아래 2개 값만 교체하면 됩니다.
═══════════════════════════════════════════════════ */

// ▼ Supabase 프로젝트 설정 (Project Settings → API)
const SUPABASE_URL = 'https://xyvrvanrzbxazuctcryp.supabase.co'; // ← 교체
const SUPABASE_KEY = 'sb_publishable_ozAReVDzPdN6BO-BlhdEnA_h43nv0Ql';                // ← 교체

// ── DB 헬퍼 (방문자용, 공개 키) ─────────────────────
// 방문자가 할 수 있는 일: 공지 읽기, 문의 작성, 내 문의 조회, 계산기 기록 쓰기
const DB = {
  h: {
    'apikey':        SUPABASE_KEY,
    'Authorization': 'Bearer ' + SUPABASE_KEY,
    'Content-Type':  'application/json'
  },

  async get(table, qs = '') {
    const r = await fetch(`${SUPABASE_URL}/rest/v1/${table}?${qs}`, { headers: this.h });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },

  // 결과를 돌려받지 않는 쓰기 (방문자는 '작성만' 가능)
  async post(table, data) {
    const r = await fetch(`${SUPABASE_URL}/rest/v1/${table}`, {
      method: 'POST', headers: Object.assign({ 'Prefer': 'return=minimal' }, this.h), body: JSON.stringify(data)
    });
    if (!r.ok) throw new Error(await r.text());
    return null;
  },

  // 서버 함수 호출 (문의 목록·문의 조회·공지 조회수)
  async rpc(fn, args) {
    const r = await fetch(`${SUPABASE_URL}/rest/v1/rpc/${fn}`, {
      method: 'POST', headers: this.h, body: JSON.stringify(args || {})
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },

  ready() {
    return SUPABASE_URL !== 'https://YOUR_PROJECT_ID.supabase.co';
  }
};

// ── 포털 헬퍼 (직원용) ─────────────────────────────
// 공지 작성·수정·삭제, 문의 관리, 통계는 포털 로그인(https://portal.airbridge.kr)으로 처리합니다.
const PORTAL_URL = 'https://portal.airbridge.kr';
const Portal = {
  async _send(method, path, body, isForm) {
    const opt = { method, credentials: 'include', headers: {} };
    if (body !== undefined) {
      if (isForm) opt.body = body;
      else { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    }
    let r;
    try { r = await fetch(PORTAL_URL + path, opt); }
    catch (e) { throw new Error('포털 서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.'); }
    if (r.status === 401) throw new Error('포털 로그인이 필요합니다. 포털(portal.airbridge.kr)에 로그인한 뒤 다시 시도해 주세요.');
    if (r.status === 403) throw new Error('이 작업 권한이 없는 계정입니다.');
    if (!r.ok) {
      let msg = '';
      try { const j = await r.json(); msg = j.error || j.message || ''; } catch (e) {}
      throw new Error(msg || ('요청 실패 (' + r.status + ')'));
    }
    if (r.status === 204) return null;
    return r.json();
  },
  // 로그인·권한 확인. 포털에 연결이 안 되면 로그인 안 된 것으로 처리
  async me() {
    try { return await this._send('GET', '/api/web/me'); }
    catch (e) { return { loggedIn: false, canManage: false }; }
  },
  get(path)         { return this._send('GET', path); },
  post(path, data)  { return this._send('POST', path, data); },
  patch(path, data) { return this._send('PATCH', path, data); },
  del(path)         { return this._send('DELETE', path); },
  // 파일 업로드 → { url, name }
  upload(file) {
    const fd = new FormData(); fd.append('file', file, file.name || ('image.' + ((file.type || '').split('/')[1] || 'png')));
    return this._send('POST', '/api/web/upload', fd, true);
  },
  // 저장 API가 배열이나 객체 중 무엇을 돌려줘도 한 행으로 맞춤
  row(r) { return Array.isArray(r) ? r[0] : r; },

  // 관리 버튼 상태 표시용: 포털 로그인 창을 새 탭으로 열고, 돌아오면 다시 확인
  openLogin(onBack) {
    window.open(PORTAL_URL + '/', '_blank', 'noopener');
    const h = () => { window.removeEventListener('focus', h); onBack && onBack(); };
    window.addEventListener('focus', h);
  }
};
