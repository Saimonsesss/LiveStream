// ====== CONFIG DE APP/ENDPOINTS ======
const APP = 'evento';
const api = (p) => `/api/${APP}${p.startsWith('/') ? '' : '/'}${p.replace(/^\/+/, '')}`;

// ============== utils ==============
function esc(s){
  return String(s ?? '').replace(/[&<>"'`=\/]/g, c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;','\'':'&#39;','/':'&#x2F;','`':'&#x60;','=':'&#x3D;'
  })[c]);
}

// ============== carga principal ==============
async function loadData(){
  try{
    // ← ahora llama a /api/evento/data en vez de /data
    const res = await fetch(api('/data'), { cache:'no-store' });
    const payload = await res.json();

    const en_vivo = Array.isArray(payload.en_vivo)
      ? payload.en_vivo
      : (payload.en_pista ? [payload.en_pista] : []);

    renderLiveList(en_vivo);
    renderTop5(payload.top5 || []);
  }catch(e){
    renderLiveList([]);
    renderTop5([]);
  }
}

// ============== render: EN VIVO (hasta 2) ==============
function renderLiveList(rows){
  const tb = document.getElementById('liveBody');
  if(!tb) return;
  tb.innerHTML = '';

  const SHOW = 2; // exactamente 2
  const visible = (rows || []).slice(0, SHOW);

  for(let i=0; i<SHOW; i++){
    const r = visible[i];
    const tr = document.createElement('tr');
    if(r){
      tr.innerHTML = `
        <td>${esc(r.nombre)}</td>
        <td class="mono">${esc(r.ultima ?? '-')}</td>
        <td class="mono">${esc(r.mejor ?? '-')}</td>  
      `;
    }else{
      tr.innerHTML = `
        <td style="color:#9fb0c1">—</td>
        <td class="mono" style="color:#9fb0c1">—</td>
        <td class="mono" style="color:#9fb0c1">—</td>
      `;
    }
    tb.appendChild(tr);
  }
}

// ============== render: TOP 5 ==============
function renderTop5(rows){
  const tb = document.getElementById('top5Body');
  if(!tb) return;
  tb.innerHTML = '';

  if(!rows.length){
    const tr = document.createElement('tr');
    tr.innerHTML = `<td colspan="3" style="color:#9fb0c1;text-align:center;">Sin tiempos aún…</td>`;
    tb.appendChild(tr);
    return;
  }

  rows.forEach(r=>{
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td class="mono">${r.pos}</td>
      <td>${esc(r.nombre)}</td>
      <td class="mono">${esc(r.mejor)}</td>`;
    tb.appendChild(tr);
  });
}

// ============== reset (logo) ==============
document.getElementById('resetBtn')?.addEventListener('click', async ()=>{
  try{
    // ← ahora llama a /api/evento/reset en vez de /reset
    await fetch(api('/reset'), { method:'POST' });
    await loadData();
  }catch{}
});

// ====== TOBAR: reset + menú ======
(function setupTopbar() {
  const resetLogo = document.getElementById('resetLogo');
  const menuToggle = document.getElementById('menuToggle');
  const appMenu = document.getElementById('appMenu');

  // Reset con logo izquierdo
  if (resetLogo) {
    resetLogo.style.cursor = 'pointer';
    resetLogo.addEventListener('click', async () => {
      try { await fetch(api('/reset'), { method: 'POST' }); }
      catch (_) {}
      // refresco visual según cada app
      if (typeof refreshAll === 'function') refreshAll();
      if (typeof loadData === 'function') loadData();
    });
  }

  // Abrir / cerrar menú con logo derecho
  function closeMenu() { appMenu?.classList.add('hidden'); }
  function toggleMenu() { appMenu?.classList.toggle('hidden'); }

  if (menuToggle && appMenu) {
    menuToggle.style.cursor = 'pointer';
    menuToggle.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleMenu();
    });

    // Cierra al hacer click fuera o al presionar ESC
    document.addEventListener('click', (e) => {
      if (!appMenu.contains(e.target) && e.target !== menuToggle) closeMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeMenu();
    });
  }
})();

// ============== boot ==============
loadData();
setInterval(loadData, 2000);
