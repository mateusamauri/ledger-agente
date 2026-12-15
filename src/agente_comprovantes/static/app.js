// Ledger: a página do chat. Só desenha e chama a API; nenhuma regra de decisão aqui.
//
// Segurança: todo texto que vem da pessoa ou da API entra na página por textContent,
// nunca como HTML. Por isso esta página não usa nenhuma das APIs que interpretam texto como
// HTML (há um teste que confere). A identidade fica no servidor (cookie de sessão HttpOnly):
// a página nunca diz quem é nem de que área é.
"use strict";

const $ = (id) => document.getElementById(id);
const estado = {
  conversa: null, // id da conversa em andamento (null: a próxima mensagem começa outra)
  ocupado: false,
  visaoFinanceiro: false,
  maxCaracteres: 1000,
  motorEscolhido: null,
};

// ------------------------------------------------------------ ajudantes

function el(tag, classe, texto) {
  const e = document.createElement(tag);
  if (classe) e.className = classe;
  if (texto !== undefined && texto !== null) e.textContent = String(texto);
  return e;
}

async function api(caminho, opcoes = {}) {
  const resp = await fetch(caminho, {
    method: opcoes.corpo === undefined ? opcoes.metodo || "GET" : "POST",
    headers: opcoes.corpo === undefined ? {} : { "Content-Type": "application/json" },
    body: opcoes.corpo === undefined ? undefined : JSON.stringify(opcoes.corpo),
    credentials: "same-origin",
  });
  let dados = null;
  try {
    dados = await resp.json();
  } catch (_) {
    dados = null;
  }
  if (!resp.ok) {
    const detalhe = dados && typeof dados.detail === "string" ? dados.detail : `erro ${resp.status}`;
    const erro = new Error(detalhe);
    erro.status = resp.status;
    throw erro;
  }
  return dados;
}

function rolarParaOFim() {
  const c = $("conversa");
  c.scrollTop = c.scrollHeight;
}

function iniciais(nome) {
  return (nome || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");
}

// ------------------------------------------------------------ desenho das mensagens

function balaoDaPessoa(texto) {
  const linha = el("div", "mensagem pessoa");
  linha.append(el("div", "avatar", iniciais($("pessoa").selectedOptions[0]?.dataset.nome)));
  linha.append(el("div", "balao", texto));
  return linha;
}

function linhaDoLedger() {
  const linha = el("div", "mensagem ledger");
  const avatar = el("div", "avatar");
  const img = el("img");
  img.src = "/static/icone.svg";
  img.alt = "Ledger";
  avatar.append(img);
  const balao = el("div", "balao");
  linha.append(avatar, balao);
  return { linha, balao };
}

function carregando() {
  const { linha, balao } = linhaDoLedger();
  const d = el("span", "digitando");
  d.append(el("i"), el("i"), el("i"), document.createTextNode("Consultando a base…"));
  balao.append(d);
  return linha;
}

function cartaoDoComprovante(c) {
  const caixa = el("div", "cartao");
  caixa.append(el("p", "fornecedor", c.fornecedor));
  const dl = el("dl");
  const campos = [
    ["Data", c.data, ""],
    ["Valor", c.valor, "valor"],
    ["Conta de destino", c.conta, ""],
    ["Protocolo", c.protocolo, ""],
  ];
  for (const [rotulo, valor, classe] of campos) {
    const bloco = el("div");
    bloco.append(el("dt", "", rotulo), el("dd", classe, valor));
    dl.append(bloco);
  }
  caixa.append(dl);
  return caixa;
}

function comoDecidi(cd, motor) {
  const det = el("details", "como-decidi");
  det.append(el("summary", "", "Como decidi"));
  if (cd.falha) {
    det.append(el("p", "trava agiu", `O motor falhou (${cd.falha}). Por segurança, o pedido foi escalado.`));
  }
  const custo = cd.custo_usd ? `US$ ${cd.custo_usd.toFixed(4)}` : "sem custo de API";
  det.append(el("p", "meta", `Motor: ${motor} · ${cd.segundos} s · ${custo} · base ${cd.versao_base}`));
  det.append(
    cd.trava_acionada
      ? el("p", "trava agiu", "Trava final: AGIU. O envio foi bloqueado e virou escalar.")
      : el("p", "trava ok", "Trava final: conferiu e não precisou agir."),
  );
  const ol = el("ol");
  for (const p of cd.passos) {
    const li = el("li");
    li.append(el("strong", "", p.ferramenta), document.createTextNode(" "), el("code", "", p.argumentos));
    li.append(el("br"), document.createTextNode(`→ ${p.resumo}`));
    ol.append(li);
  }
  det.append(ol);
  if (cd.arquivo) det.append(el("p", "meta", `Arquivo de origem: ${cd.arquivo}`));
  det.append(el("p", "meta", `Justificativa interna: ${cd.justificativa}`));
  return det;
}

// Com cartão, o balão não repete data, valor, conta e protocolo: só a saudação e o fornecedor.
// O texto completo continua na resposta da API (e no predicoes.csv); muda só a apresentação.
function textoDoBalao(r) {
  if (!r.cartao) return r.resposta;
  const saudacao = (r.resposta.match(/^\s*(Olá[^!\n]*!)/) || [null, "Olá!"])[1];
  return `${saudacao} Segue o comprovante do pagamento a ${r.cartao.fornecedor}.`;
}

function respostaDoLedger(r) {
  const { linha, balao } = linhaDoLedger();
  balao.append(el("span", `etiqueta ${r.acao}`, r.rotulo));
  balao.append(el("p", "texto", textoDoBalao(r)));
  if (r.cartao) balao.append(cartaoDoComprovante(r.cartao));
  if (r.acao === "escalar") balao.append(el("p", "nota", "Registrado na fila do time financeiro."));
  if (r.encerrada) balao.append(el("p", "nota", "Atendimento encerrado. Escreva um novo pedido para começar outro."));
  else if (r.acao === "enviar")
    balao.append(el("p", "nota", "Não era este? Corrija aqui (ex.: “não, foi pix”). Para outro pedido, use Nova conversa."));
  if (r.como_decidi) {
    const det = comoDecidi(r.como_decidi, r.como_decidi.motor);
    det.classList.add("visao-interna");
    det.hidden = !$("visao").checked;
    balao.append(det);
  }
  return linha;
}

function erroDoLedger(texto) {
  const { linha, balao } = linhaDoLedger();
  linha.classList.add("erro");
  balao.append(el("p", "texto", texto));
  return linha;
}

function limparConversa() {
  estado.conversa = null;
  for (const n of [...$("conversa").children]) {
    if (n.id !== "boas-vindas") n.remove();
  }
  $("boas-vindas").hidden = false;
}

// ------------------------------------------------------------ envio

async function enviar(evento) {
  evento.preventDefault();
  const caixa = $("texto");
  const texto = caixa.value.trim();
  if (!texto || estado.ocupado) return;
  if (texto.length > estado.maxCaracteres) return;

  estado.ocupado = true;
  $("enviar").disabled = true;
  $("boas-vindas").hidden = true;
  $("conversa").append(balaoDaPessoa(texto));
  caixa.value = "";
  ajustarCaixa();
  const espera = carregando();
  $("conversa").append(espera);
  rolarParaOFim();

  try {
    if (!estado.conversa) estado.conversa = (await api("/api/conversas", { corpo: {} })).id;
    const r = await api(`/api/conversas/${encodeURIComponent(estado.conversa)}/mensagens`, {
      // o motor só vai junto na visão do financeiro (sem ela, a API usa o do servidor)
      corpo: estado.visaoFinanceiro ? { texto, motor: $("motor").value || null } : { texto },
    });
    espera.replaceWith(respostaDoLedger(r));
    if (r.encerrada) estado.conversa = null;
    if (r.base) mostrarBase(r.base);
    caixa.placeholder = r.encerrada
      ? "Escreva um novo pedido…"
      : r.acao === "enviar"
        ? "Se não for este, corrija aqui…"
        : "Responda à pergunta acima…";
    ajustarCaixa();
  } catch (e) {
    espera.replaceWith(erroDoLedger(e.message));
    if (e.status === 401) await entrar($("pessoa").value);
    if (e.status === 404 || e.status === 409) estado.conversa = null;
  } finally {
    estado.ocupado = false;
    $("enviar").disabled = false;
    rolarParaOFim();
    caixa.focus();
  }
}

function ajustarCaixa() {
  const caixa = $("texto");
  caixa.style.height = "auto";
  caixa.style.height = `${Math.min(caixa.scrollHeight, 160)}px`;
  const n = caixa.value.length;
  $("contador").textContent = `${n}/${estado.maxCaracteres}`;
  $("contador").classList.toggle("cheio", n >= estado.maxCaracteres * 0.9);
}

// ------------------------------------------------------------ sessão, motores e base

function mostrarBase(base) {
  $("status-base").textContent = base.rodape;
}

function mostrarMotores(motores, padrao) {
  const sel = $("motor");
  const atual = estado.motorEscolhido || sel.value || padrao;
  sel.replaceChildren();
  for (const m of motores.filter((x) => x.disponivel)) {
    const op = el("option", "", m.rotulo);
    op.value = m.id;
    sel.append(op);
  }
  sel.value = [...sel.options].some((o) => o.value === atual) ? atual : padrao;
  const fora = motores.filter((x) => !x.disponivel);
  $("aviso-motores").hidden = fora.length === 0;
  $("aviso-motores").textContent = fora.map((m) => `${m.rotulo}: indisponível (${m.aviso}).`).join("  ");
}

async function entrar(email) {
  const pessoa = await api("/api/entrar", { corpo: { email } });
  $("nome-boas-vindas").textContent = `, ${pessoa.nome.split(" ")[0]}`;
  limparConversa();
}

async function atualizarSessao() {
  const s = await api("/api/sessao");
  estado.visaoFinanceiro = s.visao_financeiro;
  estado.maxCaracteres = s.max_caracteres;
  $("texto").maxLength = s.max_caracteres;
  $("caixa-visao").hidden = !s.visao_financeiro;
  $("caixa-motor").hidden = !s.visao_financeiro;
  if (s.visao_financeiro) mostrarMotores(s.motores, s.motor_padrao);
  mostrarBase(s.base);
  ajustarCaixa();
  return s;
}

async function iniciar() {
  const pessoas = await api("/api/solicitantes");
  const sel = $("pessoa");
  for (const p of pessoas) {
    const op = el("option", "", `${p.nome} · ${p.area}`);
    op.value = p.email;
    op.dataset.nome = p.nome;
    sel.append(op);
  }
  const s = await atualizarSessao();
  if (s.pessoa) {
    sel.value = s.pessoa.email;
    $("nome-boas-vindas").textContent = `, ${s.pessoa.nome.split(" ")[0]}`;
  } else if (pessoas.length) {
    await entrar(pessoas[0].email); // na demo, entra a primeira pessoa da lista
  }

  sel.addEventListener("change", () => entrar(sel.value).catch((e) => alert(e.message)));
  $("motor").addEventListener("change", () => (estado.motorEscolhido = $("motor").value));
  $("visao").addEventListener("change", () => {
    for (const d of document.querySelectorAll(".visao-interna")) d.hidden = !$("visao").checked;
  });
  $("nova").addEventListener("click", () => {
    limparConversa();
    $("texto").placeholder = "Ex.: preciso do comprovante do pagamento de 25/11 da …";
    $("texto").focus();
  });
  $("abrir-ajustes").addEventListener("click", () => {
    const aberto = $("ajustes").classList.toggle("aberto");
    $("abrir-ajustes").setAttribute("aria-expanded", String(aberto));
  });
  $("formulario").addEventListener("submit", enviar);
  $("texto").addEventListener("input", ajustarCaixa);
  $("texto").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("formulario").requestSubmit();
    }
  });
  // base nova publicada ou Ollama que subiu: o rodapé e os motores se atualizam sozinhos
  setInterval(() => atualizarSessao().catch(() => {}), 30000);
  $("texto").focus();
}

iniciar().catch((e) => {
  $("conversa").append(erroDoLedger(`Não consegui falar com o servidor: ${e.message}`));
});
