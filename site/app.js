(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const brl = (v, d = 2) => "R$ " + Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
  const usd = (v) => "US$ " + Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sizeLabel = (s) => (s >= 1000 ? "R$ " + (s / 1000).toLocaleString("pt-BR") + " mil" : brl(s, 0));
  const pct = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%";

  let data, size, chain;

  function cls(q) {
    if (!q || q.gap_pct === null) return "n";
    if (q.status === "thin") return "b";
    if (q.gap_pct >= -0.5) return "g";
    if (q.gap_pct >= -2) return "w";
    return "b";
  }
  function pill(q) {
    if (!q || q.status === "no_route") return '<span class="pill n">sem rota</span>';
    if (q.status === "error") return '<span class="pill n">indisponível</span>';
    if (q.status === "thin") return '<span class="pill b">sem liquidez</span>';
    return `<span class="pill ${cls(q)}">${pct(q.gap_pct)}</span>`;
  }
  const chainName = (c) => (data.chains && data.chains[c]) || c;
  const rank = (q) => (q.status === "ok" ? q.gap_pct : q.status === "thin" ? -1000 + q.gap_pct : -1e9);

  function renderMeta() {
    const t = new Date(data.generated_at);
    const ago = Math.round((Date.now() - t) / 60000);
    $("meta").innerHTML = `Atualizado <b>${t.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" })}</b>` +
      ` (${ago <= 1 ? "agora" : "há " + ago + " min"}) · Dólar de referência <b>${brl(data.reference.rate, 4)}</b>`;
    $("ref-src").textContent = `${data.reference.source}, ${data.reference.time}`;
    $("stale").hidden = ago <= 60;
  }

  function renderSizes() {
    $("sizes").innerHTML = data.sizes_brl.map((s) =>
      `<button role="tab" aria-selected="${s === size}" data-s="${s}">${sizeLabel(s)}</button>`).join("");
    $("sizes").querySelectorAll("button").forEach((b) => b.onclick = () => { size = Number(b.dataset.s); render(); });
  }

  function renderSide(kind) {
    const rows = data.quotes.filter((q) => q.kind === kind && q.size_brl === size).sort((a, b) => rank(b) - rank(a));
    const bestOk = rows.find((q) => q.status === "ok");
    $(kind).innerHTML = rows.map((q) => {
      const coin = kind === "buy" ? q.to : q.from;
      const best = q === bestOk;
      let out = "—";
      if (q.amount_out !== null) out = kind === "buy" ? `${brl(q.amount_out)} <small>em ${esc(coin)}</small>` : `${usd(q.amount_out)} <small>em USDC</small>`;
      const route = q.route && q.route.length ? q.route.slice(0, 3).map(esc).join(" · ") + (q.route.length > 3 ? " +" + (q.route.length - 3) : "") : "";
      return `<div class="row${best ? " best" : ""}">
        <div class="coin">${esc(coin)} <span style="font-weight:400;color:var(--muted)">em ${esc(chainName(q.chain))}</span>${best ? '<span class="tag">Melhor rota</span>' : ""}
          <small>${route || "&nbsp;"}</small></div>
        <div class="out">${out}</div>
        ${pill(q)}
      </div>`;
    }).join("");
    const first = rows[0];
    if (first) {
      if (kind === "buy") $("buy-in").textContent = usd(first.amount_in) + " em USDC (" + sizeLabel(size) + ")";
      else $("sell-in").textContent = sizeLabel(size) + " em stablecoin";
    }
  }

  function renderDollar() {
    const card = $("dollar-card");
    if (!data.exchanges) { card.hidden = true; return; }
    const opts = [];
    for (const q of data.quotes.filter((x) => x.kind === "sell" && x.size_brl === size)) {
      opts.push({ label: `${q.from} → USDC`, where: chainName(q.chain), onchain: true,
        usd: q.status === "ok" ? q.amount_out : null, status: q.status });
    }
    for (const e of data.exchanges.filter((x) => x.size_brl === size)) {
      opts.push({ label: `${e.asset}`, where: e.name, onchain: false,
        usd: e.status === "ok" ? e.usd_out : null, status: e.status });
    }
    const good = opts.filter((o) => o.usd !== null).sort((a, b) => b.usd - a.usd);
    const bad = opts.filter((o) => o.usd === null);
    const best = good[0];
    $("dollar-in").textContent = sizeLabel(size);
    $("dollar").innerHTML = good.concat(bad).map((o) => {
      const tag = o.onchain ? '<span class="kind on">onchain</span>' : '<span class="kind ex">corretora</span>';
      let right, out = "—";
      if (o.usd === null) {
        right = o.status === "error" ? '<span class="pill n">indisponível</span>'
          : o.status === "no_route" ? '<span class="pill n">sem rota</span>' : '<span class="pill b">sem liquidez</span>';
      } else {
        const price = size / o.usd;
        out = `${usd(o.usd)} <small>R$ ${price.toLocaleString("pt-BR", { minimumFractionDigits: 4, maximumFractionDigits: 4 })} por dólar</small>`;
        const diff = (o.usd / best.usd - 1) * 100;
        right = o === best ? '<span class="pill g">mais barato</span>' : `<span class="pill ${diff >= -0.5 ? "g" : diff >= -2 ? "w" : "b"}">${pct(diff)}</span>`;
      }
      return `<div class="row${o === best ? " best" : ""}">
        <div class="coin">${esc(o.where)}${tag}<small>${esc(o.label)}</small></div>
        <div class="out">${out}</div>${right}</div>`;
    }).join("");
  }

  function renderMatrix() {
    const swaps = data.quotes.filter((q) => q.kind === "swap" && q.size_brl === size);
    const chains = [...new Set(swaps.map((q) => q.chain))];
    if (!chains.includes(chain)) chain = chains[0];
    $("chains").innerHTML = chains.map((c) =>
      `<button role="tab" aria-selected="${c === chain}" data-c="${esc(c)}">${esc(chainName(c))}</button>`).join("");
    $("chains").querySelectorAll("button").forEach((b) => b.onclick = () => { chain = b.dataset.c; renderMatrix(); });
    const here = swaps.filter((q) => q.chain === chain);
    const coins = [...new Set(here.flatMap((q) => [q.from, q.to]))];
    let html = `<tr><th class="side">de ↓ / para →</th>${coins.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
    for (const a of coins) {
      html += `<tr><th class="side">${esc(a)}</th>`;
      for (const b of coins) {
        if (a === b) { html += '<td class="self">—</td>'; continue; }
        const q = here.find((x) => x.from === a && x.to === b);
        const txt = !q || q.gap_pct === null ? "sem rota" : q.status === "thin" ? "sem liquidez" : pct(q.gap_pct);
        const title = q && q.route ? q.route.map(esc).join(", ") : "";
        html += `<td class="${cls(q)}" title="${title}">${txt}</td>`;
      }
      html += "</tr>";
    }
    $("matrix").innerHTML = html;
  }

  function renderInsight() {
    const qs = data.quotes.filter((q) => q.size_brl === size);
    const fair = qs.filter((q) => q.status === "ok" && q.gap_pct >= -1).length;
    const thin = qs.filter((q) => q.status === "thin").length;
    $("insight").innerHTML = `Em operações de <b>${sizeLabel(size)}</b>, <b>${fair} de ${qs.length}</b> rotas ficam a menos de 1% do valor justo` +
      (thin ? ` e <b>${thin}</b> não têm liquidez para esse tamanho.` : ".");
  }

  function renderCoins() {
    $("coins").innerHTML = data.coins.map((c) => {
      const short = c.address.slice(0, 6) + "…" + c.address.slice(-4);
      return `<div class="coinbox"><b>${esc(c.symbol)}</b> · ${esc(c.issuer)} · ${esc(chainName(c.chain))}<br>
        <a href="${esc(c.explorer)}" target="_blank" rel="noopener">${esc(short)}</a><br>
        <span class="src">${c.official ? "Endereço do site do emissor" : "Endereço de fonte independente"} · <a href="${esc(c.source)}" target="_blank" rel="noopener" style="font-family:inherit">fonte</a></span></div>`;
    }).join("");
  }

  function render() { renderMeta(); renderSizes(); renderInsight(); renderDollar(); renderSide("buy"); renderSide("sell"); renderMatrix(); }

  fetch("data/quotes.json?t=" + Date.now(), { cache: "no-store" })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((d) => { data = d; size = d.sizes_brl.includes(50000) ? 50000 : d.sizes_brl[0]; renderCoins(); render(); })
    .catch(() => { $("meta").textContent = "Não foi possível carregar as cotações agora. Tente de novo em alguns minutos."; });
  setInterval(() => data && renderMeta(), 60000);
})();
