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
  const nomeDestino = (v) => ({central:"Central",cloudflare:"Cloudflare",google:"Google"}[String(v).toLowerCase()] || String(v));
  function preencherTabela(id, linhas, colunas, vazio) {
    const corpo=$(id); corpo.replaceChildren();
    if(!linhas.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=colunas;td.textContent=vazio;tr.append(td);corpo.append(tr);return;}
    linhas.forEach(valores=>{const tr=document.createElement("tr");valores.forEach(valor=>{const td=document.createElement("td");td.textContent=valor;tr.append(td);});corpo.append(tr);});
  }
  async function atualizarRede() {
    const status=$("rede-status");
    try {
      const resposta=await fetch("/api/monitoramento/rede");
      if(!resposta.ok)throw new Error("Consulta indisponível");
      const d=await resposta.json();
      if(!d.online)throw new Error(d.erro||"Prometheus indisponível");
      status.textContent="Prometheus conectado";status.className="monitor-status online";
      const mapa={};
      (d.latencia||[]).forEach(x=>{const k=x.labels.wan+"|"+x.labels.target;mapa[k]=mapa[k]||{wan:x.labels.wan,target:x.labels.target};mapa[k].latencia=x.valor;});
      (d.perda||[]).forEach(x=>{const k=x.labels.wan+"|"+x.labels.target;mapa[k]=mapa[k]||{wan:x.labels.wan,target:x.labels.target};mapa[k].perda=x.valor;});
      (d.disponibilidade||[]).forEach(x=>{const k=x.labels.wan+"|"+x.labels.target;mapa[k]=mapa[k]||{wan:x.labels.wan,target:x.labels.target};mapa[k].disponivel=x.valor;});
      const qualidade=Object.values(mapa).sort((a,b)=>String(a.wan).localeCompare(String(b.wan))||String(a.target).localeCompare(String(b.target))).map(x=>[
        String(x.wan||"--"),nomeDestino(x.target||"--"),
        Number.isFinite(x.latencia)?x.latencia.toFixed(1)+" ms":"--",
        Number.isFinite(x.perda)?x.perda.toFixed(1)+"%":"--",
        x.disponivel===undefined?"--":(x.disponivel>=1?"Respondendo":"Sem resposta")
      ]);
      preencherTabela("rede-qualidade",qualidade,5,"Sem métricas de qualidade disponíveis.");
      const trafego={};
      (d.trafego||[]).forEach(x=>{const wan=x.labels.wan||"--";trafego[wan]=trafego[wan]||{download:0,upload:0};if(x.labels.direction==="download")trafego[wan].download=x.valor;if(x.labels.direction==="upload")trafego[wan].upload=x.valor;});
      const linhas=Object.keys(trafego).sort().map(w=>[w,trafego[w].download.toFixed(2)+" Mbps",trafego[w].upload.toFixed(2)+" Mbps"]);
      preencherTabela("rede-trafego",linhas,3,"Sem métricas de tráfego disponíveis.");
    } catch(e) {
      status.textContent="Rede indisponível";status.className="monitor-status offline";
      preencherTabela("rede-qualidade",[],5,"Não foi possível consultar o Prometheus.");
      preencherTabela("rede-trafego",[],3,"Não foi possível consultar o Prometheus.");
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
  window.addEventListener("resize",desenharGrafico);atualizar();atualizarRede();setInterval(atualizar,5000);setInterval(atualizarRede,15000);
})();