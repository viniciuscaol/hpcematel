(() => {
  const $ = (id) => document.getElementById(id);
  const dialog = $("dialog-panico");
  let historico = [];
  function gauge(id, valorId, valor) {
    const n = Math.max(0, Math.min(100, Number(valor || 0)));
    $(id).style.background = `conic-gradient(var(--color-primary,#2C3E8C) ${n * 3.6}deg,#e5e7eb 0deg)`;
    $(valorId).textContent = `${n.toFixed(1)}%`;
  }
  function duracao(seg) {
    const d=Math.floor(seg/86400), h=Math.floor(seg%86400/3600), m=Math.floor(seg%3600/60);
    return `${d}d ${h}h ${m}min`;
  }
  function desenharGrafico() {
    const c=$("monitor-chart"), ctx=c.getContext("2d"), w=c.width=c.clientWidth*devicePixelRatio, h=c.height=180*devicePixelRatio;
    ctx.clearRect(0,0,w,h); if(!historico.length)return;
    const max=100, pad=22*devicePixelRatio;
    [["cpu","#2C3E8C"],["memoria","#16a34a"],["java_cpu","#dc2626"],["java_memoria","#d97706"]].forEach(([k,cor])=>{
      const pontos=historico.map((p,i)=>({valor:p[k],indice:i})).filter(p=>p.valor!==null&&p.valor!==undefined&&Number.isFinite(Number(p.valor)));
      if(!pontos.length)return;
      ctx.beginPath();ctx.strokeStyle=cor;ctx.lineWidth=2*devicePixelRatio;
      pontos.forEach((p,i)=>{const x=pad+p.indice*(w-2*pad)/Math.max(1,historico.length-1),y=h-pad-(Number(p.valor)/max)*(h-2*pad);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});
      ctx.stroke();
    });
  }
  async function atualizar() {
    try {
      const [s,h]=await Promise.all([fetch("/api/monitoramento/status"),fetch("/api/monitoramento/historico?minutos=60")]);
      if(!s.ok||!h.ok)throw new Error("Falha ao consultar monitoramento");
      const d=await s.json();historico=await h.json();
      $("monitor-status").textContent=d.online?"Servidor conectado":"Servidor indisponível";
      $("abrir-panico").disabled=!d.panic_configurado;
      $("abrir-panico").textContent=d.panic_configurado?"ACIONAR EMERGÊNCIA":"EMERGÊNCIA NÃO CONFIGURADA";
      $("monitor-status").className="monitor-status "+(d.online?"online":"offline");
      if(!d.online){$("cpu-host").textContent=d.erro||"Sem conexão";return}
      gauge("gauge-cpu","cpu-valor",d.cpu);gauge("gauge-ram","ram-valor",d.memoria);
      $("cpu-host").textContent=d.host;$("ram-detalhe").textContent=`${d.memoria_usada_mb} MB de ${d.memoria_total_mb} MB`;
      $("host").textContent=d.host;$("load").textContent=(d.load||[]).join(" / ");$("uptime").textContent=duracao(d.uptime_segundos||0);
      $("swap").textContent=`${d.swap_total_mb-(d.swap_livre_mb||0)} / ${d.swap_total_mb} MB`;
      const java=d.java;
      $("java-pid").textContent=java?java.pid:"Não encontrado";
      $("java-cpu").textContent=java?`${Number(java.cpu).toFixed(1)}%`:"--";
      $("java-ram").textContent=java?`${java.memoria_mb} MB (${Number(java.memoria_percentual).toFixed(1)}%)`:"--";
      $("java-threads").textContent=java?java.threads:"--";
      $("processos").innerHTML=(d.processos||[]).slice(0,8).map(p=>`<tr><td>${String(p.nome).replace(/[&<>"]/g,"")}</td><td>${p.pid}</td><td>${p.cpu.toFixed(1)}%</td><td>${p.memoria.toFixed(1)}%</td></tr>`).join("")||'<tr><td colspan="4">Sem dados</td></tr>';
      desenharGrafico();
    } catch(e) {$("monitor-status").textContent="Falha na consulta";$("monitor-status").className="monitor-status offline"}
  }
  const OPERADORAS=["CLARO","VIVO","TIM"];
  const cores={CLARO:"#16a34a",VIVO:"#2563eb",TIM:"#dc2626"};
  let resumoRede=null,historicoRede=null;
  function desenharMiniGrafico(canvas, series, cor, segunda=null) {
    if(!canvas)return;
    const largura=Math.max(120,canvas.clientWidth||240),altura=54,escala=window.devicePixelRatio||1;
    canvas.width=largura*escala;canvas.height=altura*escala;
    const ctx=canvas.getContext("2d");ctx.scale(escala,escala);ctx.clearRect(0,0,largura,altura);
    const conjuntos=[{dados:series||[],cor},...(segunda?[{dados:segunda.dados||[],cor:segunda.cor}]:[])];
    const todos=conjuntos.flatMap(s=>s.dados.map(p=>Number(p[1])).filter(Number.isFinite));
    if(!todos.length){ctx.fillStyle="#9ca3af";ctx.font="11px sans-serif";ctx.fillText("Sem histórico disponível",4,30);return;}
    const max=Math.max(...todos,1),min=Math.min(0,...todos),amplitude=Math.max(1,max-min);
    conjuntos.forEach(s=>{
      const pontos=s.dados.filter(p=>Number.isFinite(Number(p[1])));
      if(!pontos.length)return;
      ctx.beginPath();ctx.strokeStyle=s.cor;ctx.lineWidth=2;
      pontos.forEach((p,i)=>{
        const x=4+(i/Math.max(1,pontos.length-1))*(largura-8);
        const y=altura-5-((Number(p[1])-min)/amplitude)*(altura-12);
        if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
      });
      ctx.stroke();
    });
  }
  function obterEstadoOperadora(wan) {
    const dados=resumoRede||{},latencias=(dados.latencia||[]).filter(x=>x.labels.wan===wan).map(x=>x.valor).filter(Number.isFinite);
    const perdas=(dados.perda||[]).filter(x=>x.labels.wan===wan).map(x=>x.valor).filter(Number.isFinite);
    const disponibilidade=(dados.disponibilidade||[]).filter(x=>x.labels.wan===wan).map(x=>x.valor).filter(Number.isFinite);
    const trafego=(dados.trafego||[]).filter(x=>x.labels.wan===wan);
    const media=latencias.length?latencias.reduce((a,b)=>a+b,0)/latencias.length:null;
    const perda=perdas.length?Math.max(...perdas):null;
    const online=disponibilidade.length?Math.min(...disponibilidade)>=1:(perda!==null?perda<100:latencias.length>0);
    const taxa={download:0,upload:0};
    trafego.forEach(x=>{if(x.labels.direction==="download")taxa.download=x.valor;if(x.labels.direction==="upload")taxa.upload=x.valor;});
    return {latencia:media,perda,online,taxa};
  }
  function serieHistorica(tipo,wan,direcao=null) {
    const grupos=(historicoRede&&historicoRede[tipo])||[];
    const item=grupos.find(x=>x.labels.wan===wan&&(!direcao||x.labels.direction===direcao));
    return item?item.valores:[];
  }
  function renderizarCardsRede() {
    const container=$("rede-cards");if(!container)return;
    container.innerHTML=OPERADORAS.map(wan=>{
      const x=obterEstadoOperadora(wan),lat=x.latencia===null?"--":x.latencia.toFixed(1)+" ms";
      const perda=x.perda===null?"--":x.perda.toFixed(1)+"%";
      const estado=x.online?"Conectada":"Indisponível";
      const classe=x.online?"online":"offline";
      return `<article class="rede-wan-card ${classe}">
        <div class="rede-wan-topo"><h4>${wan}</h4><span class="rede-wan-status">${estado}</span></div>
        <div class="rede-wan-indicadores">
          <div><span>Latência média</span><strong>${lat}</strong></div>
          <div><span>Perda de pacotes</span><strong>${perda}</strong></div>
        </div>
        <div class="rede-wan-graficos">
          <div class="rede-wan-grafico"><div><span>Latência · 60 min</span><canvas id="rede-lat-${wan}" aria-label="Histórico de latência da ${wan}"></canvas></div></div>
          <div class="rede-wan-grafico"><div><span>Tráfego · Mbps</span><canvas id="rede-traf-${wan}" aria-label="Histórico de tráfego da ${wan}"></canvas></div>
            <div class="rede-wan-taxas"><span>↓ ${x.taxa.download.toFixed(2)} Mbps</span><span>↑ ${x.taxa.upload.toFixed(2)} Mbps</span></div>
          </div>
        </div>
      </article>`;
    }).join("");
    OPERADORAS.forEach(wan=>{
      desenharMiniGrafico($("rede-lat-"+wan),serieHistorica("latencia",wan),cores[wan]);
      desenharMiniGrafico($("rede-traf-"+wan),serieHistorica("trafego",wan,"download"),cores[wan],
        {dados:serieHistorica("trafego",wan,"upload"),cor:"#0ea5e9"});
    });
  }
  async function atualizarRede() {
    const status=$("rede-status");
    try {
      const resposta=await fetch("/api/monitoramento/rede");
      if(!resposta.ok)throw new Error("Consulta indisponível");
      const dados=await resposta.json();
      if(!dados.online)throw new Error(dados.erro||"Prometheus indisponível");
      resumoRede=dados;
      status.textContent="Prometheus conectado";status.className="monitor-status online";
      renderizarCardsRede();
    } catch(e) {
      status.textContent="Rede indisponível";status.className="monitor-status offline";
      const container=$("rede-cards");
      if(container)container.innerHTML='<p class="monitor-rede-vazio">Não foi possível consultar o Prometheus.</p>';
    }
  }
  async function atualizarHistoricoRede() {
    try {
      const resposta=await fetch("/api/monitoramento/rede/historico?minutos=60");
      if(!resposta.ok)throw new Error("Histórico indisponível");
      const dados=await resposta.json();
      if(!dados.online)throw new Error(dados.erro||"Histórico indisponível");
      historicoRede=dados;renderizarCardsRede();
    } catch(e) {
      historicoRede=null;renderizarCardsRede();
    }
  }
  const formPanico = $("form-panico");
  const camposPanico = $("panico-campos");
  const sucessoPanico = $("panico-sucesso");
  function prepararDialogoPanico() {
    formPanico.reset();
    $("panico-mensagem").textContent = "";
    camposPanico.hidden = false;
    sucessoPanico.hidden = true;
  }
  $("abrir-panico").addEventListener("click",()=>{ prepararDialogoPanico(); dialog.showModal(); });
  $("cancelar-panico").addEventListener("click",()=>dialog.close());
  $("panico-ok").addEventListener("click",()=>{ prepararDialogoPanico(); dialog.close(); });
  $("form-panico").addEventListener("submit",async e=>{
    e.preventDefault();
    const form=e.currentTarget;
    const botao=e.submitter||form.querySelector('button[type="submit"]');
    const dados=new FormData(form);
    botao.disabled=true;
    $("panico-mensagem").textContent="Executando...";
    try{
      const resposta=await fetch("/api/monitoramento/panico",{method:"POST",body:dados});
      const dadosResposta=await resposta.json();
      if(!resposta.ok) {
        $("panico-mensagem").textContent=dadosResposta.mensagem||dadosResposta.detail||"Não foi possível executar a ação.";
        return;
      }
      $("panico-sucesso-mensagem").textContent=dadosResposta.mensagem||"Comando de emergência executado.";
      camposPanico.hidden = true;
      sucessoPanico.hidden = false;
    }catch(_){
      $("panico-mensagem").textContent="Não foi possível concluir a solicitação. Verifique o status antes de tentar novamente.";
    }finally{
      botao.disabled=false;
    }
  });
  window.addEventListener("resize",()=>{desenharGrafico();renderizarCardsRede();});atualizar();atualizarRede();atualizarHistoricoRede();setInterval(atualizar,5000);setInterval(atualizarRede,15000);setInterval(atualizarHistoricoRede,60000);
})();