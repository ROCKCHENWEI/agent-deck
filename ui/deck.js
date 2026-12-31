'use strict';
const $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,t=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[t]));
const nameOf={claude:'Claude Code',hermes:'Hermes'};
const labels={running:'运行中',queued:'排队',starting:'启动中',opening:'开窗中',stopping:'停止中',done:'已退出',failed:'失败',stale:'失去连接',stopped:'已停止',lost:'已转移'};
const live=s=>['queued','opening','starting','running','stopping','stale'].includes(s);
let cat={cards:[],families:[]},statusData={online:false,jobs:[],layouts:[]},rows=[],cwd='',layout='window',filter='live',busy=false;
const api=async (action,params={})=>{
  const r=await window.webkit.messageHandlers.deck.postMessage({action,...params});
  if(r?.error) throw new Error(r.error);
  return r;
};
let timer;
function say(msg){
  if($('dialog').open && $('err')){$('err').textContent=msg;return}
  $('toast').hidden=false;$('toast').textContent=msg;
  clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,4200);
}
function act(fn){return async ev=>{try{await fn(ev)}catch(e){say(e.message||String(e))}}}
function on(id,fn){$(id).onclick=act(fn)}
function closeModal(){$('dialog').close()}
function modal(title,body,actions){
  $('title').textContent=title;$('body').innerHTML=body+'<p id="err"></p>';
  $('actions').replaceChildren();
  for(const [text,fn,cls] of actions){
    const btn=document.createElement('button');
    btn.textContent=text;btn.className=cls||'line';
    btn.onclick=act(async()=>{btn.disabled=true;try{await fn()}finally{btn.disabled=false}});
    $('actions').append(btn);
  }
  if(!$('dialog').open)$('dialog').showModal();
}
const cancel=['取消',closeModal];
const good=c=>!c.reason;
const findCard=s=>cat.cards.find(c=>c.key===s.key);
const invalid=s=>!findCard(s)||findCard(s).reason||s.revision!==findCard(s).revision;
const mark=a=>a==='hermes'?'<b class="he">H</b>':'<b class="cl">✳</b>';
const shortPath=path=>path.split('/').filter(Boolean).slice(-1)[0]||'/';
function useKimiToken(c){
  return c.canUseKimiToken && (cat.preset||[]).some(r=>r.key===c.key&&r.revision===c.revision&&r.kimiTokenAsKey===true);
}
function spec(c,model){
  const s={client:c.client,key:c.key,revision:c.revision,model,provider:c.name,cwd:'',label:'',task:'',custom:false};
  if(useKimiToken(c))s.kimiTokenAsKey=true;
  return s;
}
function switchTab(show){
  $('builder').hidden=show;$('instances').hidden=!show;
  $('plan').classList.toggle('active',!show);$('monitor').classList.toggle('active',show);
  if(show)renderJobs();
}
function fillAll(all){
  const chosen=[],seen=new Set();
  for(const c of cat.cards.filter(good)){
    const key=c.client+':'+(c.family==='其他'?c.key:c.family);
    if(!all&&seen.has(key))continue;
    for(const m of all?c.models:c.models.slice(0,1))chosen.push(spec(c,m));
    seen.add(key);
  }
  const saved=cat.preset||[];
  if(!all&&saved.length===chosen.length&&chosen.every((s,i)=>
    s.key===saved[i].key&&s.revision===saved[i].revision&&s.model===saved[i].model)){
    chosen.forEach((s,i)=>{if(saved[i].glmAnthropic===true&&findCard(s).canUseGlmAnthropic)s.glmAnthropic=true});
  }
  rows=chosen;render();
}
function replaceRows(fn){
  if(!rows.length){fn();return}
  modal('替换启动清单？','<p>当前未保存的窗口设置和初始任务会被替换。已运行的实例不受影响。</p>',
    [cancel,['替换',()=>{closeModal();fn()},'primary']]);
}
function render(){
  $('summary').textContent=`${cat.cards.filter(good).length} 张可选卡片 · ${new Set(cat.cards.filter(good).map(c=>c.family)).size} 家供应商 · 选择模型添加窗口`;
  const list=[...cat.families];
  if(cat.cards.some(c=>c.family==='其他'&&good(c)))list.push('其他');
  $('matrix').innerHTML=list.map(family=>{
    const cells=['claude','hermes'].map(client=>{
      const available=cat.cards.filter(c=>c.family===family&&c.client===client&&good(c));
      const options=available.flatMap(c=>c.models.map(m=>{
        const n=rows.filter(r=>r.key===c.key&&r.model===m).length;
        return `<button class="add ${n?'chosen':''}" data-key="${esc(c.key)}" data-model="${esc(m)}" title="${esc(c.name+' · '+c.host+' · 添加一个窗口')}"><span>${esc(m)}${available.length>1?`<small>${esc(c.name)} · ${esc(c.host)}</small>`:''}</span><b>${n?'×'+n:'+'}</b></button>`;
      })).join('');
      return `<div class="group">${options||`<button class="ghost" data-needed="${esc(family)}" data-client="${client}">＋ 接入</button>`}</div>`;
    }).join('');
    return `<div class="matrixRow"><div class="token"><i class="${esc(family)}">${family==='MiMo'?'Mi':esc(family[0])}</i>${esc(family)}</div>${cells}</div>`;
  }).join('');
  $('cwd').textContent=cwd.length>37?'…'+cwd.slice(-36):cwd;$('cwd').title=cwd;
  for(const t of ['window','workspace']) $(t).classList.toggle('active',layout===t);
  $('rows').innerHTML=rows.map((s,i)=>{
    const card=findCard(s), detail=[nameOf[s.client],card?.name||s.provider,s.glmAnthropic?'Anthropic':'',s.label||shortPath(s.cwd||cwd),s.task?'含任务':''].filter(Boolean).join(' · ');
    return `<div class="slot"><span class="idx">${String(i+1).padStart(2,'0')}</span>${mark(s.client)}
    <button data-i="${i}" data-op="edit" class="title" title="编辑 · ${esc(detail)}"><strong>${esc(s.model)}</strong><small>${invalid(s)?'卡片已变化 · 请编辑':esc(detail)}</small></button>
    <button class="icon" data-op="edit" data-i="${i}" title="编辑模型和任务">✎</button>
    <button class="icon" data-op="copy" data-i="${i}" title="复制窗口设置">⧉</button>
    <button class="icon" data-op="remove" data-i="${i}" title="移除">×</button></div>`;
  }).join('')||'<div class="empty">点击左侧模型添加窗口<br>同一模型可以添加多次</div>';
  $('count').textContent=rows.length;
  $('review').textContent=`核对启动清单  ·  ${rows.length} 个${layout==='window'?'窗口':'工作区'}  →`;
  for(const id of ['clear','review','save']) $(id).disabled=!rows.length;
}
function connect(){
  modal('连接 cmux',`<p>在 cmux 新建一个空白终端，粘贴并运行下面的命令，保留该终端。一个桥接进程可以管理多个窗口。</p><code>${esc(cat.bridge)}</code><p>按 Control + C 停止接收新请求。桥接只处理本机管理器的指令，不修改 cmux 的全局访问设置。</p>`,
  [['打开 cmux',()=>api('cmux')],['复制命令',async()=>{await api('copy',{text:cat.bridge});closeModal();say('已复制，粘贴到 cmux 的空白终端即可')},'primary']]);
}
async function openCC(){if(!await api('cc'))throw new Error('未找到 CC Switch 应用')}
on('matrix',e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.needed){
    const {client,needed}=b.dataset;
    const reason=cat.cards.find(c=>c.client===client&&c.family===needed)?.reason;
    modal(`接入 ${needed} · ${nameOf[client]}`,`<p>${esc(reason||'没有找到这组可用的供应商配置。')}</p><p>在 CC Switch 的 ${nameOf[client]} 页添加 ${esc(needed)} 卡片，填写密钥、${client==='claude'?'兼容 Anthropic Messages 的直连地址':'与所选 API 协议匹配的地址'}和模型 ID。保存后回到这里刷新，无需切换全局默认项。</p>`,[cancel,['打开 CC Switch',openCC,'primary']]);return;
  }
  const c=findCard(b.dataset);rows.push(spec(c,b.dataset.model));render();$('rows').scrollTop=$('rows').scrollHeight;
});


function edit(i){
  const s=rows[i], choices=cat.cards.filter(c=>good(c)&&c.client===s.client);
  if(!choices.length)throw new Error('请先在 CC Switch 中补充该客户端的供应商');
  const active=choices.find(c=>c.key===s.key)||choices[0];
  modal(`编辑窗口 ${i+1} · ${nameOf[s.client]}`,`
  <label>供应商卡片<select id="provider">${choices.map(c=>`<option value="${esc(c.key)}" ${c.key===active.key?'selected':''}>${esc(c.name+' · '+c.host+' · '+c.key.slice(-5))}</option>`).join('')}</select></label>
  <label>模型 ID <input id="model" list="ids" autocomplete="off"><datalist id="ids"></datalist></label><p id="modelNote"></p>
  <label id="glmRoute" hidden>智谱接入方式<select id="glmMode"><option value="card">按 CC Switch 卡片</option><option value="messages">GLM Coding Plan · Anthropic Messages</option></select></label>
  <label id="kimiRoute" hidden>Kimi 密钥来源<select id="kimiMode"><option value="card">按 CC Switch 默认字段</option><option value="token">从本卡 ANTHROPIC_AUTH_TOKEN 读取，作为 API Key 使用</option></select></label>
  <label>窗口别名<input id="label" maxlength="45" placeholder="例如：素材核对" value="${esc(s.label)}"></label>
  <label>项目目录<div class="flex"><input id="path" value="${esc(s.cwd)}" placeholder="${esc(cwd)}"><button class="line" id="pick">选取</button></div></label>
  <label>初始任务（可选）<textarea id="task" rows="3" maxlength="8000" placeholder="留空则只打开交互窗口，不在此处填写密钥">${esc(s.task)}</textarea></label>`,
  [cancel,['应用',async()=>{
    const c=findCard({key:$('provider').value}), model=$('model').value.trim();
    if(!model)throw new Error('请输入模型 ID');
    const next={...spec(c,model),custom:!c.models.includes(model),label:$('label').value.trim(),task:$('task').value.trim(),cwd:$('path').value.trim()};
    if(c.canUseGlmAnthropic&&$('glmMode').value==='messages')next.glmAnthropic=true;
    if(c.canUseKimiToken)next.kimiTokenAsKey=$('kimiMode').value==='token';
    await api('check',{rows:[{...next,cwd:next.cwd||cwd,layout}]});
    rows[i]=next;closeModal();render();
  },'primary']]);
  function update(keep){
    const c=findCard({key:$('provider').value});
    $('kimiRoute').hidden=!c.canUseKimiToken;
    $('kimiMode').value=(keep&&s.key===c.key?s.kimiTokenAsKey:useKimiToken(c))?'token':'card';
    $('glmRoute').hidden=!c.canUseGlmAnthropic;
    $('glmMode').value=keep&&s.key===c.key&&s.glmAnthropic?'messages':'card';
    $('ids').innerHTML=c.models.map(m=>`<option value="${esc(m)}"></option>`).join('');
    $('model').value=keep&&c.key===s.key?s.model:c.models[0];
    const hint=()=>{$('modelNote').textContent=($('glmMode').value==='messages'?'anthropic_messages':c.mode)+' · 可手填该端点支持的其他模型 ID'};
    $('glmMode').onchange=hint;hint();
  }
  $('provider').onchange=()=>update(false);update(true);
  on('pick',async()=>{const path=await api('folder');if(path)$('path').value=path});
}
on('rows',e=>{
  const b=e.target.closest('button');if(!b)return;
  const i=Number(b.dataset.i);
  if(b.dataset.op==='edit')return edit(i);
  if(b.dataset.op==='copy')rows.splice(i+1,0,{...rows[i],task:''});
  else rows.splice(i,1);
  render();
});
function resolved(){return rows.map(s=>({...s,cwd:s.cwd||cwd,layout}))}
async function save(){
  modal('保存窗口方案',`<label>方案名称<input id="saveName" maxlength="50" placeholder="例如：多模型独立审查"></label><p>保存本次模型、卡片、目录与窗口别名。不会保存初始任务或密钥。</p>`,[cancel,['保存',async()=>{
    const name=$('saveName').value.trim();
    if(statusData.layouts.includes(name))throw new Error('名称已存在，请使用其他名称');
    await api('save',{name,rows:resolved()});closeModal();say('方案已保存');await poll();
  },'primary']]);
}
async function layouts(){
  await poll();
  const names=statusData.layouts;
  modal('我的方案',names.map((name,i)=>`<div class="flex saved"><strong>${esc(name)}</strong><div class="push"></div><button data-remove="${i}" class="plain">删除</button><button class="line" data-load="${i}">载入</button></div>`).join('')||'<p>还没有保存的方案。在启动清单中选择「保存方案」。</p>',[['关闭',closeModal]]);
  $('body').onclick=act(async e=>{
    const b=e.target.closest('button');if(!b||!b.dataset)return;
    if(b.dataset.remove!=null){
      const name=names[b.dataset.remove];
      modal('删除方案？',`<p>${esc(name)} · 已运行的窗口不受影响。</p>`,[cancel,['删除',async()=>{await api('delete',{name});closeModal();await poll()},'danger']]);
    }else if(b.dataset.load!=null){
      const loaded=await api('load',{name:names[b.dataset.load]});
      closeModal();
      replaceRows(()=>{cwd=loaded[0].cwd;layout=loaded[0].layout;rows=loaded.map(s=>({...s,cwd:s.cwd===cwd?'':s.cwd}));render()});
    }
  });
}


async function review(){
  const current=await api('check',{rows:resolved()});
  await poll();
  const dirs=new Set(current.map(s=>s.cwd));
  const shared=dirs.size!==current.length||statusData.jobs.some(j=>live(j.state)&&dirs.has(j.cwd));
  const missing=Object.entries(cat.binaries).filter(([a,ready])=>!ready&&(a==='cmux'||current.some(s=>s.client===a))).map(e=>e[0]);
  const open=statusData.online&&!missing.length;
  modal(`核对 ${current.length} 个${layout==='window'?'窗口':'工作区'}`,`
   <div class="preview">${current.map((s,i)=>`<div>${i+1}. ${mark(s.client)} ${nameOf[s.client]} · ${esc(s.provider)} · <strong>${esc(s.model)}</strong> ${s.custom?'（手填）':''}
   <small>${esc(s.host)}${s.glmAnthropic?'/api/anthropic':''} · ${esc(s.cwd)}</small><small>${esc([s.label,s.task].filter(Boolean).join(' · '))}</small></div>`).join('')}</div>
   ${shared?'<p class="warn">多个窗口共用项目目录。配置独立，但编辑的是同一份文件。并行写代码时，建议逐窗选择不同的工作副本。</p>':''}
   ${current.some(s=>s.custom)?'<p>手填模型未经过供应商验证，请核对 ID。</p>':''}
   ${missing.length?`<p>未找到 ${esc(missing.join('、'))}。</p>`:''}
   <p>${open?'启动后，初始任务将交给各窗口对应的模型。':'请先连接 cmux 并检查客户端，当前尚未启动任何窗口。'}</p>`,
  [['返回编辑',closeModal],open?[`启动 ${current.length} 个`,async()=>{
    const batch=await api('launch',{rows:current});closeModal();
    rows=rows.map(s=>({...s,task:''}));render();filter='live';$('search').value='';switchTab(true);await poll();
    say(`已提交 ${batch.ids.length} 个窗口 · ${batch.batch}`);
  },'primary']:['连接说明',connect,'primary']]);
}
function renderJobs(){
  for(const b of $('filter').children)b.classList.toggle('active',b.dataset.kind===filter);
  const query=$('search').value.toLowerCase().trim();
  const shown=statusData.jobs.filter(j=>(filter==='any'||(filter==='live')===live(j.state))&&
    [j.model,j.provider,j.label,j.id,j.batch,j.cwd,nameOf[j.client]].join(' ').toLowerCase().includes(query));
  $('jobs').innerHTML=shown.map(j=>{const watch=(statusData.watches||[]).find(w=>w.current_id===j.id);return `<div class="job">${mark(j.client)}
    <div class="route"><strong>${esc(j.model)}</strong><small>${esc(nameOf[j.client]+' · '+j.provider+' · '+j.host)}</small></div>
    <div class="details">${esc(j.label||shortPath(j.cwd))}<small>${esc(j.cwd)}</small></div>
    <div class="details"><small>${esc(j.id)} · ${new Date(j.created*1000).toLocaleTimeString('zh-CN')}</small><small>批次 ${esc(j.batch)}</small></div>
    <div><span class="badge ${esc(j.state)}">${j.probe&&j.state==='done'?'联调通过':esc(labels[j.state])}</span><small>${esc(j.note)}</small>${watch?`<small>${watch.enabled?(statusData.watchdogOnline?'自动恢复开启':'监护离线'):'自动恢复关闭'} · ${esc(watch.note)}</small>`:''}</div>
    ${live(j.state)?`<button class="line" data-focus="${j.id}" ${j.canFocus&&statusData.online&&j.state!=='stale'?'':'disabled'}>定位</button><button class="danger" data-stop="${j.id}" ${j.state==='stopping'?'disabled':''}>停止</button>`:''}
    <button class="line" data-reuse="${j.id}">再开</button></div>`}).join('')||'<div class="empty">没有符合条件的实例</div>';
}
on('jobs',async e=>{
  const b=e.target.closest('button');if(!b)return;
  const {focus,stop,reuse}=b.dataset;
  if(focus){await api('focus',{id:focus});say('已请求定位');return}
  const job=statusData.jobs.find(j=>j.id===(stop||reuse));if(!job)return;
  if(stop)modal('停止这个实例？',`<p>${esc(job.id+' · '+job.model)} 的当前任务将被中断。其他窗口继续运行。</p>${(statusData.watches||[]).some(w=>w.current_id===job.id&&w.enabled)?'<p>此实例的自动恢复也会关闭。</p>':''}`,
    [cancel,['停止实例',async()=>{await api('stop',{id:stop});closeModal();await poll();say('已请求停止')},'danger']]);
  else{
    const {client,key,revision,model,provider,cwd:dir,custom,label,glmAnthropic,kimiTokenAsKey}=job;
    rows.push({client,key,revision,model,provider,cwd:dir,custom,label:job.probe?'':label,glmAnthropic,kimiTokenAsKey,task:''});
    switchTab(false);render();edit(rows.length-1);
  }
});
async function poll(){
  const result=await api('status');
  statusData=result;
  $('n').textContent=result.jobs.filter(j=>live(j.state)).length;
  $('link').textContent=result.online?'cmux 已连接':'连接 cmux';
  $('connect').classList.toggle('online',result.online);
  if(!$('instances').hidden)renderJobs();
}
async function refresh(initial=false){
  cat=await api('catalog');if(initial)cwd=cat.base;
  if(initial)fillAll(false);else render();
  await poll();
  if(!initial)say('已更新模型列表，已选窗口保留原绑定');
}
on('plan',()=>switchTab(false));on('return',()=>switchTab(false));on('monitor',async()=>{switchTab(true);await poll()});
on('refresh',()=>refresh());on('connect',connect);on('cc',openCC);on('save',save);on('layouts',layouts);
on('dismiss',closeModal);on('review',review);
on('each',()=>replaceRows(()=>fillAll(false)));on('all',()=>replaceRows(()=>fillAll(true)));on('clear',()=>replaceRows(()=>{rows=[];render()}));
on('cwd',async()=>{const v=await api('folder');if(v){cwd=v;render()}});
for(const t of ['window','workspace'])on(t,()=>{layout=t;render()});
on('filter',e=>{if(e.target.dataset.kind){filter=e.target.dataset.kind;renderJobs()}});
$('search').oninput=renderJobs;
async function init(){
  const test=await api('mode');
  try{
    await refresh(true);
    if(test){
      const checked=await api('check',{rows:resolved()});
      const result={windows:checked.length,buttons:document.querySelectorAll('.add').length,width:document.body.scrollWidth};
      const assert=(ok,name)=>{if(!ok)throw new Error(name)};
      const initial=[...rows];
      const kimi=checked.findIndex(s=>s.kimiTokenAsKey);
      if(kimi>=0){
        edit(kimi);
        assert(!$('kimiRoute').hidden&&$('kimiMode').value==='token','Kimi source');
        closeModal();
        result.kimiRoute='Token to API Key';
      }
      const routed=checked.findIndex(s=>s.glmAnthropic);
      if(routed>=0){
        edit(routed);
        assert(!$('glmRoute').hidden&&$('glmMode').value==='messages','GLM mode');
        closeModal();
        $('rows').querySelectorAll('[data-op="copy"]')[routed].click();
        assert(rows[routed+1].glmAnthropic===true,'GLM copy');
        result.glmRoute='Anthropic Messages';
      }
      fillAll(true);assert(rows.length===result.buttons,'model selection');
      $('rows').querySelector('[data-op="copy"]').click();
      assert(rows.length===result.buttons+1,'copy');
      edit(0);assert($('dialog').open && $('model').value===rows[0].model,'edit');closeModal();
      rows=initial;render();await review();assert($('dialog').open && $('body').querySelector('.warn'),'review');closeModal();
      switchTab(true);switchTab(false);result.editor='OK';
      await api('preview',{result});
    }
  }catch(e){
    $('summary').textContent='读取失败 · '+e.message;
    if(test)await api('preview',{result:String(e)});
  }
  if(!test)setInterval(async()=>{if(!busy&&!document.hidden){busy=true;try{await poll()}catch(e){$('link').textContent='连接异常'}finally{busy=false}}},3000);
}
init();
