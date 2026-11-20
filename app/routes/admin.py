from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from bson import ObjectId

from app.services import assinatura_service, custo_ia_service
from app.services.mongo_service import get_db

router = APIRouter()

# Fonte única do login de admin. Estava repetido aqui, em main.py e no
# assinatura_service — mudar o login em um só lugar deixaria o dono com
# cortesia mas sem painel (ou o contrário).
_ADMIN_LOGIN = assinatura_service.LOGIN_ADMIN
_MENSALIDADE_BRL = 24.99

_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Admin — MTB Nutrition</title>
  <style>
    :root { --green:#128c7e; --green2:#25d366; --bg:#f0f2f5; --card:#fff; --text:#1a1a2e; --muted:#888; --border:#e0e0e0; }
    * { box-sizing:border-box; margin:0; padding:0; }
    body { font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; background:var(--bg); color:var(--text); min-height:100vh; }

    nav { background:var(--green); color:#fff; padding:14px 20px; display:flex; align-items:center; gap:12px; box-shadow:0 2px 8px rgba(0,0,0,.2); }
    nav .logo { font-size:1.15rem; font-weight:700; }
    nav .badge-admin { background:rgba(255,255,255,.22); color:#fff; font-size:.7rem; font-weight:800; text-transform:uppercase; letter-spacing:.8px; padding:3px 9px; border-radius:20px; }
    nav .nav-links { margin-left:auto; display:flex; gap:16px; align-items:center; }
    nav .nav-links a { color:#fff; text-decoration:none; font-size:.88rem; opacity:.85; }
    nav .nav-links a:hover { opacity:1; text-decoration:underline; }

    main { max-width:700px; margin:0 auto; padding:24px 16px 80px; }
    h1 { font-size:1.25rem; font-weight:800; margin-bottom:4px; }
    .sub-title { color:var(--muted); font-size:.85rem; margin-bottom:20px; }

    /* Stats */
    .custo-box { background:var(--card); border-radius:12px; padding:16px 18px; margin-bottom:22px; box-shadow:0 1px 4px rgba(0,0,0,.08); }
    .custo-head { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:12px; }
    .custo-head h2 { font-size:1rem; color:var(--text); }
    .custo-head span { font-weight:400; color:var(--muted); font-size:.85rem; }
    .custo-total { display:flex; gap:18px; flex-wrap:wrap; padding:10px 0 14px; border-bottom:1px solid var(--border); margin-bottom:12px; }
    .custo-total div { font-size:.8rem; color:var(--muted); }
    .custo-total b { display:block; font-size:1.25rem; color:var(--text); font-weight:800; }
    .custo-tab { width:100%; border-collapse:collapse; font-size:.82rem; }
    .custo-tab th { text-align:left; color:var(--muted); font-weight:700; font-size:.7rem; text-transform:uppercase; letter-spacing:.5px; padding:6px 8px; }
    .custo-tab td { padding:6px 8px; border-top:1px solid var(--border); }
    .custo-tab td.num { text-align:right; font-variant-numeric:tabular-nums; }
    .margem-ok { color:#1b7a3d; font-weight:700; }
    .margem-ruim { color:#c0392b; font-weight:800; }
    .custo-sub { font-size:.72rem; color:var(--muted); margin:14px 0 6px; text-transform:uppercase; letter-spacing:.5px; font-weight:700; }
    .custo-vazio { font-size:.85rem; color:var(--muted); }
    .stats { display:grid; grid-template-columns:repeat(5,1fr); gap:10px; margin-bottom:20px; }
    .stat { background:var(--card); border-radius:10px; padding:12px 14px; box-shadow:0 1px 4px rgba(0,0,0,.08); }
    .stat .val { font-size:1.6rem; font-weight:800; color:var(--green); }
    .stat .lbl { font-size:.7rem; color:var(--muted); margin-top:1px; }

    /* Cards de usuário */
    .user-list { display:flex; flex-direction:column; gap:12px; }
    .user-card { background:var(--card); border-radius:12px; padding:16px; box-shadow:0 1px 4px rgba(0,0,0,.08); }
    .user-head { display:flex; align-items:center; gap:10px; margin-bottom:12px; }
    .user-avatar { width:40px; height:40px; border-radius:50%; background:var(--green); color:#fff; display:flex; align-items:center; justify-content:center; font-weight:800; font-size:1rem; flex-shrink:0; }
    .user-info { flex:1; min-width:0; }
    .user-login { font-family:monospace; font-weight:700; font-size:.9rem; }
    .user-nome { font-size:.82rem; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .user-tel { font-size:.78rem; color:var(--muted); margin-top:1px; }
    .user-cadastro { font-size:.72rem; color:var(--muted); margin-top:2px; }
    .pending-banner { background:#fff8e1; border:1.5px solid #f59e0b; border-radius:10px; padding:12px 16px; margin-bottom:18px; font-size:.88rem; color:#92400e; display:none; }
    .pending-banner b { font-size:1rem; }

    .user-rows { display:flex; flex-direction:column; gap:8px; }
    .user-row { display:flex; align-items:center; justify-content:space-between; gap:8px; }
    .user-row-label { font-size:.75rem; color:var(--muted); font-weight:600; text-transform:uppercase; letter-spacing:.4px; flex-shrink:0; }

    .badge { display:inline-flex; align-items:center; gap:4px; padding:3px 9px; border-radius:20px; font-size:.72rem; font-weight:700; white-space:nowrap; }
    .badge.on   { background:#e6f9f0; color:#128c7e; }
    .badge.off  { background:#fef2f2; color:#c0392b; }
    .badge.pend { background:#fff8e1; color:#e67e22; }

    .btn-sm { border:none; border-radius:20px; padding:5px 14px; font-size:.78rem; font-weight:700; cursor:pointer; transition:all .15s; white-space:nowrap; flex-shrink:0; }
    .btn-habilitar { background:#27ae60; color:#fff; }
    .btn-habilitar:hover { background:#219a52; }
    .btn-bloquear  { background:#e74c3c; color:#fff; }
    .btn-bloquear:hover  { background:#c0392b; }
    .btn-pago-on   { background:#e74c3c; color:#fff; }
    .btn-pago-on:hover   { background:#c0392b; }
    .btn-pago-off  { background:#27ae60; color:#fff; }
    .btn-pago-off:hover  { background:#219a52; }
    .btn-chat-on   { background:var(--green2); color:#fff; }
    .btn-chat-on:hover   { background:#1db954; }
    .btn-chat-off  { background:#95a5a6; color:#fff; }
    .btn-chat-off:hover  { background:#7f8c8d; }
    .btn-sm:disabled { opacity:.45; cursor:not-allowed; }
    .sel-limite { border:1.5px solid var(--border); border-radius:8px; padding:5px 8px; font-size:.78rem; font-weight:600; color:var(--text); background:#fff; cursor:pointer; }
    .sel-limite:disabled { opacity:.45; cursor:not-allowed; }
    .inp-ftp { width:78px; border:1.5px solid var(--border); border-radius:8px; padding:5px 8px; font-size:.78rem; font-weight:600; color:var(--text); text-align:right; }
    .ftp-un { font-size:.78rem; color:var(--muted); }

    .toast { position:fixed; bottom:24px; left:50%; transform:translateX(-50%); background:#1a1a2e; color:#fff; padding:10px 22px; border-radius:10px; font-size:.88rem; opacity:0; pointer-events:none; transition:opacity .3s; z-index:9999; white-space:nowrap; }
    .toast.show { opacity:1; }

    @media(max-width:480px) {
      .stats { grid-template-columns:repeat(2,1fr); }
    }
  </style>
</head>
<body>
<nav>
  <span class="logo">MTB Nutrition</span>
  <span class="badge-admin">Admin</span>
  <div class="nav-links">
    <a href="/">Portal</a>
    <a href="/logout">Sair</a>
  </div>
</nav>
<main>
  <h1>Administração</h1>
  <p class="sub-title">Gerencie pagamento, acesso, chat e FTP por usuário.</p>

  <div id="pending-banner" class="pending-banner"></div>
  <div class="stats" id="stats"></div>

  <section class="custo-box">
    <div class="custo-head">
      <h2>Custo de IA <span id="custo-mes"></span></h2>
      <button class="btn-sm btn-chat-on" onclick="carregarCusto()">Atualizar</button>
    </div>
    <div id="custo-corpo"><p class="custo-vazio">Carregando…</p></div>
  </section>

  <div class="user-list" id="user-list"></div>
</main>
<div class="toast" id="toast"></div>

<script>
const USERS = __USERS_JSON__;

function acessoAtivo(u) { return u.telefone_verificado === true; }
function chatAtivo(u)   { return (u.features || {}).chat !== false; }
function pagamentoOk(u) { return u.pagamento_confirmado === true; }

function iniciais(u) {
  const n = (u.nome || u.login || '?');
  return n.split(' ').map(p => p[0]).slice(0,2).join('').toUpperCase();
}

function statusAss(u) { return (u.assinatura || {}).status || 'expirada'; }

function renderStats() {
  const total     = USERS.length;
  const emTrial   = USERS.filter(u => statusAss(u) === 'trial').length;
  // Cortesia não é receita: o admin e quem foi liberado de graça não pagam.
  const assinando = USERS.filter(u => statusAss(u) === 'ativa').length;
  const cortesia  = USERS.filter(u => statusAss(u) === 'cortesia').length;
  const perdidos  = USERS.filter(u => ['expirada','cancelada'].includes(statusAss(u))).length;
  const mrr       = (assinando * 24.99).toFixed(2).replace('.', ',');
  document.getElementById('stats').innerHTML = `
    <div class="stat"><div class="val">${total}</div><div class="lbl">Usuários</div></div>
    <div class="stat"><div class="val">${assinando}</div><div class="lbl">Assinantes</div></div>
    <div class="stat"><div class="val">R$ ${mrr}</div><div class="lbl">Receita/mês</div></div>
    <div class="stat"><div class="val">${emTrial}</div><div class="lbl">Em teste</div></div>
    <div class="stat"><div class="val">${cortesia}</div><div class="lbl">Cortesia</div></div>
    <div class="stat"><div class="val">${perdidos}</div><div class="lbl">Vencidos</div></div>`;
}

function renderCard(u) {
  const acesso  = acessoAtivo(u);
  const chat    = chatAtivo(u);
  const pago    = pagamentoOk(u);
  const badgeAcesso = acesso
    ? '<span class="badge on">✓ Habilitado</span>'
    : '<span class="badge pend">⏳ Aguardando</span>';
  const badgeChat = chat
    ? '<span class="badge on">✓ Ativo</span>'
    : '<span class="badge off">✗ Inativo</span>';
  const badgePagamento = pago
    ? '<span class="badge on">✓ Pago</span>'
    : '<span class="badge pend">⏳ Pendente</span>';
  const btnAcesso = acesso
    ? `<button class="btn-sm btn-bloquear"  id="ba-${u.id}" onclick="toggleAcesso('${u.id}',true)">Bloquear</button>`
    : `<button class="btn-sm btn-habilitar" id="ba-${u.id}" onclick="toggleAcesso('${u.id}',false)">Habilitar</button>`;
  const btnChat = chat
    ? `<button class="btn-sm btn-chat-off" id="bc-${u.id}" onclick="toggleChat('${u.id}',true)">Desativar</button>`
    : `<button class="btn-sm btn-chat-on"  id="bc-${u.id}" onclick="toggleChat('${u.id}',false)">Ativar</button>`;
  const btnPagamento = pago
    ? `<button class="btn-sm btn-pago-on"  id="bp-${u.id}" onclick="togglePagamento('${u.id}',true)">Marcar pendente</button>`
    : `<button class="btn-sm btn-pago-off" id="bp-${u.id}" onclick="togglePagamento('${u.id}',false)">Marcar pago</button>`;
  // Sem configuração = padrão (20/semana). "Ilimitado" agora é uma escolha
  // explícita (0), não o que acontece por esquecimento.
  const limRaw = (u.features || {}).chat_limite_semana;
  const lim = (typeof limRaw === 'number') ? limRaw : '';
  const opcoes = [3,5,10,20,30,50].map(n =>
    `<option value="${n}" ${lim === n ? 'selected' : ''}>${n}/semana</option>`).join('');
  const selLimite = `<select class="sel-limite" onchange="setLimite('${u.id}', this.value, this)">
    <option value="" ${lim === '' ? 'selected' : ''}>Padrão (20/sem)</option>
    ${opcoes}
    <option value="0" ${lim === 0 ? 'selected' : ''}>Ilimitado</option></select>`;

  const ass = u.assinatura || {};
  const st = statusAss(u);
  const dias = ass.dias;
  const rotulos = {
    trial:     `<span class="badge pend">🎁 Teste — ${dias != null ? dias + 'd' : ''}</span>`,
    ativa:     `<span class="badge on">💚 Ativa até ${ass.ate || '—'}</span>`,
    cortesia:  '<span class="badge on">♾️ Cortesia</span>',
    expirada:  '<span class="badge off">⏳ Vencida</span>',
    cancelada: '<span class="badge off">✕ Cancelada</span>',
  };
  const badgeAss = rotulos[st] || rotulos.expirada;

  // O admin é cortesia por regra de login — não há o que alterar no cartão dele.
  let btnsAss;
  if (u.admin) {
    btnsAss = '<span style="font-size:.75rem;color:var(--muted)">conta que opera a plataforma</span>';
  } else if (st === 'ativa' || st === 'cortesia') {
    btnsAss = `<button class="btn-sm btn-bloquear" onclick="setAssinatura('${u.id}','expirar')">Encerrar</button>`;
  } else {
    btnsAss = `<button class="btn-sm btn-habilitar" onclick="setAssinatura('${u.id}','renovar')">+30 dias</button>
       <button class="btn-sm btn-chat-on" onclick="setAssinatura('${u.id}','trial')">+14d teste</button>
       <button class="btn-sm btn-chat-on" onclick="setAssinatura('${u.id}','cortesia')">♾️ Cortesia</button>`;
  }

  return `<div class="user-card" id="row-${u.id}">
    <div class="user-head">
      <div class="user-avatar">${iniciais(u)}</div>
      <div class="user-info">
        <div class="user-login">${u.login}</div>
        <div class="user-nome">${u.nome || '—'}</div>
        <div class="user-tel">${u.tel || '—'}</div>
        ${u.criado_em ? `<div class="user-cadastro">📅 Cadastro: ${u.criado_em}</div>` : ''}
      </div>
    </div>
    <div class="user-rows">
      <div class="user-row">
        <span class="user-row-label">Assinatura</span>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">${badgeAss}${btnsAss}</div>
      </div>
      <div class="user-row">
        <span class="user-row-label">Pagamento</span>
        <div style="display:flex;align-items:center;gap:8px">${badgePagamento}${btnPagamento}</div>
      </div>
      <div class="user-row">
        <span class="user-row-label">WhatsApp</span>
        <div style="display:flex;align-items:center;gap:8px">${badgeAcesso}${btnAcesso}</div>
      </div>
      <div class="user-row">
        <span class="user-row-label">Chat</span>
        <div style="display:flex;align-items:center;gap:8px">${badgeChat}${btnChat}</div>
      </div>
      <div class="user-row">
        <span class="user-row-label">Perguntas</span>
        <div style="display:flex;align-items:center;gap:8px">${selLimite}</div>
      </div>
      <div class="user-row">
        <span class="user-row-label">FTP</span>
        <div style="display:flex;align-items:center;gap:6px">
          <input type="number" class="inp-ftp" id="ftp-${u.id}" min="50" max="700" step="1" value="${u.ftp || ''}" placeholder="—"><span class="ftp-un">W</span>
          <button class="btn-sm btn-habilitar" id="bf-${u.id}" onclick="setFTP('${u.id}')">Salvar</button>
        </div>
      </div>
    </div>
  </div>`;
}

function renderAll() {
  renderStats();
  document.getElementById('user-list').innerHTML = USERS.map(renderCard).join('');
  const pendPag = USERS.filter(u => !pagamentoOk(u));
  const banner = document.getElementById('pending-banner');
  if (pendPag.length > 0) {
    banner.style.display = 'block';
    const nomes = pendPag.map(u => u.nome || u.login).join(', ');
    banner.innerHTML = `<b>⏳ ${pendPag.length} usuário${pendPag.length > 1 ? 's' : ''} com pagamento pendente:</b> ${nomes}<br><span style="font-size:.8rem">Confira o comprovante no WhatsApp e clique em <b>Marcar pago</b> no cartão do usuário.</span>`;
  } else {
    banner.style.display = 'none';
  }
}

async function setAssinatura(id, acao) {
  const res = await fetch('/admin/assinatura', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: id, acao})
  });
  if (!res.ok) { showToast('Erro ao alterar assinatura.'); return; }
  const d = await res.json();
  const u = USERS.find(x => x.id === id);
  u.assinatura = {status: d.status, ate: d.ate || null,
                  dias: d.status === 'trial' ? 14 : (d.status === 'ativa' ? 30 : 0)};
  if (d.status === 'ativa') u.pagamento_confirmado = true;
  document.getElementById('row-' + id).outerHTML = renderCard(u);
  renderStats();
  showToast({trial:'Teste concedido até ' + (d.ate || ''),
             ativa:'Acesso liberado até ' + (d.ate || ''),
             expirada:'Assinatura encerrada.'}[d.status] || 'Assinatura atualizada.');
}

async function toggleAcesso(id, currentAtivo) {
  const btn = document.getElementById('ba-' + id);
  btn.disabled = true;
  const novoAtivo = !currentAtivo;
  const res = await fetch('/admin/toggle-acesso', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: id, ativo: novoAtivo})
  });
  if (res.ok) {
    const u = USERS.find(x => x.id === id);
    u.telefone_verificado = novoAtivo;
    document.getElementById('row-' + id).outerHTML = renderCard(u);
    renderStats();
    showToast(novoAtivo ? 'Usuário habilitado.' : 'Usuário bloqueado.');
  } else { btn.disabled = false; showToast('Erro ao atualizar acesso.'); }
}

async function togglePagamento(id, currentPago) {
  const btn = document.getElementById('bp-' + id);
  btn.disabled = true;
  const novoPago = !currentPago;
  const res = await fetch('/admin/toggle-pagamento', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: id, pago: novoPago})
  });
  if (res.ok) {
    const d = await res.json();
    const u = USERS.find(x => x.id === id);
    u.pagamento_confirmado = novoPago;
    u.assinatura = novoPago
      ? {status:'ativa', ate: d.pago_ate, dias: 30}
      : {status:'cancelada'};
    document.getElementById('row-' + id).outerHTML = renderCard(u);
    renderStats();
    showToast(novoPago ? `Acesso liberado até ${d.pago_ate}.` : 'Assinatura cancelada.');
  } else { btn.disabled = false; showToast('Erro ao atualizar pagamento.'); }
}

async function toggleChat(id, currentAtivo) {
  const btn = document.getElementById('bc-' + id);
  btn.disabled = true;
  const novoAtivo = !currentAtivo;
  const res = await fetch('/admin/toggle-chat', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: id, ativo: novoAtivo})
  });
  if (res.ok) {
    const u = USERS.find(x => x.id === id);
    u.features = u.features || {};
    u.features.chat = novoAtivo;
    document.getElementById('row-' + id).outerHTML = renderCard(u);
    renderStats();
    showToast(novoAtivo ? 'Chat ativado.' : 'Chat desativado.');
  } else { btn.disabled = false; showToast('Erro ao atualizar chat.'); }
}

async function setLimite(id, valor, sel) {
  sel.disabled = true;
  const limite = valor === '' ? null : parseInt(valor, 10);
  const res = await fetch('/admin/chat-limite', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: id, limite})
  });
  sel.disabled = false;
  if (res.ok) {
    const u = USERS.find(x => x.id === id);
    u.features = u.features || {};
    if (limite === null) delete u.features.chat_limite_semana;
    else u.features.chat_limite_semana = limite;
    showToast(limite === null ? 'Perguntas ilimitadas.' : `Limite: ${limite} pergunta(s)/semana.`);
  } else { showToast('Erro ao salvar limite.'); }
}

async function setFTP(id) {
  const inp = document.getElementById('ftp-' + id);
  const btn = document.getElementById('bf-' + id);
  const ftp = parseInt(inp.value, 10);
  if (!(ftp >= 50 && ftp <= 700)) { showToast('FTP entre 50 e 700 W.'); return; }
  btn.disabled = true;
  const res = await fetch('/admin/ftp', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: id, ftp})
  });
  btn.disabled = false;
  if (res.ok) {
    USERS.find(x => x.id === id).ftp = ftp;
    showToast(`FTP ${ftp} W salvo. Reenvie a semana ao Garmin.`);
  } else {
    const d = await res.json().catch(() => ({}));
    showToast(d.erro || 'Erro ao salvar FTP.');
  }
}

function brl(v) { return 'R$ ' + Number(v).toFixed(2).replace('.', ','); }

async function carregarCusto() {
  const corpo = document.getElementById('custo-corpo');
  try {
    const r = await fetch('/admin/custo-ia');
    if (!r.ok) throw new Error('http');
    const d = await r.json();
    document.getElementById('custo-mes').textContent = '— ' + d.mes;

    if (!d.usuarios.length) {
      corpo.innerHTML = '<p class="custo-vazio">Nenhuma chamada de IA registrada neste mês.</p>';
      return;
    }

    // Receita conta só quem paga — cortesia entra como custo, não como perda.
    const receita = d.pagantes * d.mensalidade_brl;
    const linhas = d.usuarios.map(u => {
      const margem = u.cortesia
        ? '<span style="color:var(--muted)">cortesia</span>'
        : `<span class="${u.margem_brl < 0 ? 'margem-ruim' : 'margem-ok'}">${brl(u.margem_brl)}</span>`;
      return `<tr>
        <td>${u.login}${u.cortesia ? ' ♾️' : ''}</td>
        <td class="num">${u.chamadas}</td>
        <td class="num">${brl(u.custo_brl)}</td>
        <td class="num">${margem}</td>
      </tr>`;
    }).join('');

    const feats = d.features.map(f => `<tr>
        <td>${f.feature}</td>
        <td class="num">${f.chamadas}</td>
        <td class="num">${(f.tokens/1000).toFixed(1)}k</td>
        <td class="num">${brl(f.custo_brl)}</td>
      </tr>`).join('');

    corpo.innerHTML = `
      <div class="custo-total">
        <div>Custo total<b>${brl(d.total.custo_brl)}</b></div>
        <div>Chamadas<b>${d.total.chamadas}</b></div>
        <div>Custo médio/usuário<b>${brl(d.total.custo_brl / d.usuarios.length)}</b></div>
        <div>Margem sobre ${brl(receita)}<b class="${receita - d.total.custo_brl < 0 ? 'margem-ruim' : 'margem-ok'}">${brl(receita - d.total.custo_brl)}</b></div>
      </div>
      <div class="custo-sub">Por usuário (margem = ${brl(d.mensalidade_brl)} − custo)</div>
      <table class="custo-tab">
        <thead><tr><th>Usuário</th><th class="num">Chamadas</th><th class="num">Custo</th><th class="num">Margem</th></tr></thead>
        <tbody>${linhas}</tbody>
      </table>
      <div class="custo-sub">Por funcionalidade</div>
      <table class="custo-tab">
        <thead><tr><th>Funcionalidade</th><th class="num">Chamadas</th><th class="num">Tokens</th><th class="num">Custo</th></tr></thead>
        <tbody>${feats}</tbody>
      </table>`;
  } catch (e) {
    corpo.innerHTML = '<p class="custo-vazio">Não consegui carregar o custo de IA.</p>';
  }
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2500);
}

renderAll();
carregarCusto();
</script>
</body>
</html>"""


async def _require_admin(request: Request):
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        return None
    db = get_db()
    u = await db.users.find_one({"_id": ObjectId(user_id)}, {"login": 1})
    # Mesma normalização da cortesia: sem ela, um login gravado com maiúscula
    # teria acesso permanente mas levaria 403 no painel.
    if not u or not assinatura_service.e_admin(u):
        return None
    return u


@router.get("", response_class=HTMLResponse)
async def admin_page(request: Request):
    admin = await _require_admin(request)
    if not admin:
        return HTMLResponse("<h3>Acesso negado.</h3>", status_code=403)

    db = get_db()
    cursor = db.users.find(
        {},
        {
            "login": 1, "nome": 1, "telefone": 1, "telefone_verificado": 1,
            "features": 1, "criado_em": 1, "pagamento_confirmado": 1, "assinatura": 1,
            "ftp": 1,
        },
    )
    usuarios = await cursor.to_list(length=None)

    import json

    def _ass(u: dict) -> dict:
        est = assinatura_service.estado(u)
        ate = est.get("pago_ate") if est["status"] == "ativa" else est.get("trial_fim")
        return {
            "status": est["status"],
            "dias":   est["dias"],
            "ate":    ate.strftime("%d/%m/%Y") if ate else None,
        }

    dados = [
        {
            "id": str(u["_id"]),
            "login": u.get("login", ""),
            "nome": u.get("nome", ""),
            "tel": u.get("telefone", ""),
            "telefone_verificado": bool(u.get("telefone_verificado", False)),
            "pagamento_confirmado": bool(u.get("pagamento_confirmado", False)),
            "assinatura": _ass(u),
            "admin": u.get("login") == _ADMIN_LOGIN,
            "features": u.get("features", {}),
            "ftp": u.get("ftp"),
            "criado_em": u["criado_em"].strftime("%d/%m/%Y %H:%M") if u.get("criado_em") else "",
        }
        for u in usuarios
    ]
    # Quem precisa de ação primeiro: trial acabando e vencidos no topo, depois
    # pagamento pendente, depois o resto por data de cadastro.
    _URGENCIA = {"expirada": 0, "trial": 1, "cancelada": 2, "ativa": 3}
    dados.sort(key=lambda x: (_URGENCIA.get(x["assinatura"]["status"], 9),
                              x["assinatura"]["dias"] if x["assinatura"]["dias"] is not None else 999,
                              x["criado_em"]))
    users_json = json.dumps(dados, ensure_ascii=False)
    html = _HTML.replace("__USERS_JSON__", users_json)
    return HTMLResponse(html)


@router.get("/custo-ia")
async def custo_ia(request: Request, mes: str | None = None):
    """Margem: quanto cada assinante custa em IA contra os R$ 24,99 que paga.

    Sem isto o primeiro sinal de margem negativa seria a fatura da Anthropic.
    """
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    mes = mes or custo_ia_service.mes_atual()
    por_usuario = await custo_ia_service.custo_por_usuario(mes)
    por_feature = await custo_ia_service.custo_por_feature(mes)
    total = await custo_ia_service.total_do_mes(mes)

    # Nome do usuário junto do custo — um ObjectId não diz nada ao admin.
    db = get_db()
    ids = [ObjectId(uid) for uid in por_usuario if uid != "sem_usuario"]
    perfis = {}
    if ids:
        cursor = db.users.find({"_id": {"$in": ids}},
                               {"login": 1, "nome": 1, "assinatura": 1})
        perfis = {str(u["_id"]): u async for u in cursor}

    usuarios = []
    for uid, dados in por_usuario.items():
        perfil = perfis.get(uid, {})
        cortesia = assinatura_service.e_cortesia(perfil)
        usuarios.append({
            "user_id":  uid,
            "login":    perfil.get("login") or perfil.get("nome") or uid[:8],
            "cortesia": cortesia,
            # Margem só faz sentido para quem paga. Para cortesia o número
            # relevante é o custo puro — é o que a operação gasta, não prejuízo.
            "margem_brl": None if cortesia else round(_MENSALIDADE_BRL - dados["custo_brl"], 2),
            **dados,
        })
    usuarios.sort(key=lambda x: x["custo_brl"], reverse=True)

    pagantes = [u for u in usuarios if not u["cortesia"]]
    custo_cortesia = round(sum(u["custo_brl"] for u in usuarios if u["cortesia"]), 2)

    return JSONResponse({
        "mes": mes,
        "mensalidade_brl": _MENSALIDADE_BRL,
        "total": total,
        "usuarios": usuarios,
        "pagantes": len(pagantes),
        "custo_cortesia_brl": custo_cortesia,
        "features": por_feature,
    })


@router.post("/toggle-acesso")
async def toggle_acesso(request: Request):
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    body = await request.json()
    user_id = body.get("user_id")
    ativo = body.get("ativo")

    if not user_id or not isinstance(ativo, bool):
        return JSONResponse({"erro": "Parâmetros inválidos."}, status_code=400)

    try:
        oid = ObjectId(user_id)
    except Exception:
        return JSONResponse({"erro": "user_id inválido."}, status_code=400)

    db = get_db()
    await db.users.update_one({"_id": oid}, {"$set": {"telefone_verificado": ativo}})
    return JSONResponse({"ok": True, "ativo": ativo})


@router.post("/toggle-pagamento")
async def toggle_pagamento(request: Request):
    """Confere o comprovante do Pix: libera 30 dias, ou desfaz a liberação.

    "Marcar pago" deixou de ser um selo visual — agora move a assinatura para
    `ativa` com vencimento em 30 dias. Se ainda houver saldo (trial em curso ou
    renovação antecipada), os dias restantes são somados.
    """
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    body = await request.json()
    user_id = body.get("user_id")
    pago = body.get("pago")

    if not user_id or not isinstance(pago, bool):
        return JSONResponse({"erro": "Parâmetros inválidos."}, status_code=400)

    try:
        oid = ObjectId(user_id)
    except Exception:
        return JSONResponse({"erro": "user_id inválido."}, status_code=400)

    db = get_db()
    await db.users.update_one({"_id": oid}, {"$set": {"pagamento_confirmado": pago}})

    if pago:
        info = await assinatura_service.confirmar_pagamento(user_id)
        pago_ate = info["pago_ate"].strftime("%d/%m/%Y")
    else:
        # Desmarcar é correção de erro do admin (comprovante falso, valor
        # errado): cancela o acesso em vez de deixar 30 dias soltos.
        await assinatura_service.cancelar(user_id)
        pago_ate = None

    return JSONResponse({"ok": True, "pago": pago, "pago_ate": pago_ate})


@router.post("/assinatura")
async def alterar_assinatura(request: Request):
    """Ações manuais de suporte: conceder trial, expirar ou reativar."""
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    body = await request.json()
    user_id = body.get("user_id")
    acao = body.get("acao")

    if not user_id or acao not in ("trial", "expirar", "renovar", "cortesia"):
        return JSONResponse({"erro": "Parâmetros inválidos."}, status_code=400)
    try:
        oid = ObjectId(user_id)
    except Exception:
        return JSONResponse({"erro": "user_id inválido."}, status_code=400)

    # A cortesia do admin vem do login e não é editável: um clique errado aqui
    # trancaria o dono para fora da própria plataforma.
    alvo = await get_db().users.find_one({"_id": oid}, {"login": 1})
    if (alvo or {}).get("login") == _ADMIN_LOGIN:
        return JSONResponse(
            {"erro": "A conta que opera a plataforma tem acesso permanente."},
            status_code=400)

    if acao == "cortesia":
        await assinatura_service.dar_cortesia(user_id, motivo="liberado pelo admin")
        return JSONResponse({"ok": True, "status": "cortesia"})

    if acao == "trial":
        dias = body.get("dias")
        bloco = await assinatura_service.reabrir_trial(
            user_id, int(dias) if isinstance(dias, int) and dias > 0 else assinatura_service.TRIAL_DIAS)
        return JSONResponse({"ok": True, "status": "trial",
                             "ate": bloco["trial_fim"].strftime("%d/%m/%Y")})
    if acao == "expirar":
        await assinatura_service.marcar_expirada(user_id)
        return JSONResponse({"ok": True, "status": "expirada"})

    info = await assinatura_service.confirmar_pagamento(user_id)
    return JSONResponse({"ok": True, "status": "ativa",
                         "ate": info["pago_ate"].strftime("%d/%m/%Y")})


@router.post("/toggle-chat")
async def toggle_chat(request: Request):
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    body = await request.json()
    user_id = body.get("user_id")
    ativo = body.get("ativo")

    if not user_id or not isinstance(ativo, bool):
        return JSONResponse({"erro": "Parâmetros inválidos."}, status_code=400)

    try:
        oid = ObjectId(user_id)
    except Exception:
        return JSONResponse({"erro": "user_id inválido."}, status_code=400)

    db = get_db()
    await db.users.update_one({"_id": oid}, {"$set": {"features.chat": ativo}})
    return JSONResponse({"ok": True, "ativo": ativo})


@router.post("/chat-limite")
async def chat_limite(request: Request):
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    body = await request.json()
    user_id = body.get("user_id")
    limite = body.get("limite")

    # None = volta ao padrão (LIMITE_PADRAO_SEMANA); 0 = ilimitado explícito.
    if not user_id or (limite is not None and (not isinstance(limite, int) or limite < 0)):
        return JSONResponse({"erro": "Parâmetros inválidos."}, status_code=400)

    try:
        oid = ObjectId(user_id)
    except Exception:
        return JSONResponse({"erro": "user_id inválido."}, status_code=400)

    db = get_db()
    if limite is None:
        await db.users.update_one({"_id": oid}, {"$unset": {"features.chat_limite_semana": ""}})
    else:
        await db.users.update_one({"_id": oid}, {"$set": {"features.chat_limite_semana": limite}})
    return JSONResponse({"ok": True, "limite": limite})


@router.post("/ftp")
async def definir_ftp(request: Request):
    """FTP informado pelo admin. Passa pelo mesmo `salvar_ftp` da tela de zonas:
    recalcula as zonas, preserva o alvo escolhido para o relógio e atualiza a
    legenda dos treinos que ainda vão acontecer. Pode baixar o FTP — o "só sobe"
    vale para a estimativa automática, não para quem informa o número."""
    admin = await _require_admin(request)
    if not admin:
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    body = await request.json()
    user_id = body.get("user_id")
    ftp = body.get("ftp")

    if not user_id or isinstance(ftp, bool) or not isinstance(ftp, int):
        return JSONResponse({"erro": "Parâmetros inválidos."}, status_code=400)

    try:
        oid = ObjectId(user_id)
    except Exception:
        return JSONResponse({"erro": "user_id inválido."}, status_code=400)

    if not await get_db().users.find_one({"_id": oid}, {"_id": 1}):
        return JSONResponse({"erro": "Usuário não encontrado."}, status_code=404)

    from app.services.config_service import salvar_ftp
    try:
        r = await salvar_ftp(user_id, ftp, origem="admin")
    except ValueError as exc:
        return JSONResponse({"erro": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "ftp": r["ftp"]})
