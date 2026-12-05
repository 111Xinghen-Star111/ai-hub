import {api,h,t,capabilitySource} from './core.js';
import {applySingleToggle,toggleLabel} from './capabilities.js';
import {cardHeading,icon,heading} from './workspace-visuals.js';
import {showSkillReading} from './skill-reading.js';
import {mcpPurpose,openRepositoryImport} from './live-knowledge.js';

const unknown=()=>t('未观测','Unobserved');
const control=(label,click,more={})=>h('button',{class:'btn',type:'button',on:{click},...more},label);
const managed=(ui,page,label)=>h('a',{class:'btn',href:ui.manage(page)},icon('settings'),label);
const importRepository=ui=>control(t('导入 GitHub 仓库','Import GitHub repository'),()=>openRepositoryImport(ui));
const skillPurpose=row=>t(row.description_zh||row.description,row.description)||'';
const matchesPurpose=(row,query,purpose)=>[row.name||row.id,row.description,purpose(row)].some(value=>value?.toLowerCase().includes(query));
function setting(row) {
  return row.enabled===true?t('已启用','Enabled'):row.enabled===false?t('已禁用','Disabled'):t('仅发现','Discovered');
}
function recognition(row) {
  if(row.client_state==='recognized_in_probe') return t('独立客户端已识别','Recognized in an independent client');
  if(row.client_state==='pending_reload') return t('等待客户端重载','Awaiting client reload');
  return unknown();
}
const line=(label,value,id)=>h('div',{class:'detailrow'},h('span',{class:'muted'},label),h('strong',{id},value));
const failure=(err,retry)=>h('div',{class:'notice',role:'alert'},err.message,' ',control(t('重试','Retry'),retry));
const duration=n=>n<60?n+' s':n<3600?Math.floor(n/60)+' min '+n%60+' s':Math.floor(n/3600)+' h '+Math.floor(n%3600/60)+' min';
const amount=(label,value)=>h('div',{class:'summaryItem'},h('span',{},label),h('b',{},value));
function svg(tag,attrs,content) {
  const el=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
  if(content!=null)el.textContent=content;
  return el;
}

async function agentSkills(ui) {
  const {groups,warnings,supported}=await api('skills.discover_agents');
  if(!ui.isCurrent())return;
  const groupLabel=group=>group.label||t('共享 Skills','Shared Skills');
  const scopes={
    user:t('个人','User'), project:t('项目','Project'), plugin:t('插件','Plugin'),
    admin:t('系统','System'), custom:t('自定义','Custom')
  };
  let selected='all',detailNumber=0;
  const search=h('input',{type:'search',placeholder:t('搜索 Skill…','Search skills…'),'aria-label':t('搜索 Skill','Search skills')});
  const results=h('div',{class:'capabilityGrid agentSkillGroups','aria-live':'polite'});
  const filters=h('div',{class:'filter-chips',role:'group','aria-label':t('按 Agent 筛选','Filter by agent')},
    [['all',t('全部','All')],...groups.map(group=>[group.id,groupLabel(group)])].map(([id,label])=>
      control(label,()=>{selected=id;draw();},{class:'filter','data-agent-filter':id})));

  async function open(group,row,button) {
    const turn=++detailNumber;
    const label=button.textContent;
    button.disabled=true;
    button.textContent=t('正在读取…','Reading…');
    const current=()=>ui.isCurrent()&&turn===detailNumber;
    try {
      const item=await api('skills.agent_detail',{agent:group.id,id:row.id});
      if(!current())return;
      const reader=h('div',{},h('pre',{class:'code',tabindex:'0'},item.content));
      const detail=h('section',{},h('h2',{},item.name),h('p',{class:'muted'},skillPurpose(item)),
        line(t('归属','Agent'),groupLabel(group)),
        h('h3',{},t('发现位置','Discovery locations')),
        h('ul',{class:'agentSkillLocations'},item.locations.map(location=>h('li',{},
          h('span',{class:'muted'},[scopes[location.scope]||location.scope,location.environment||location.plugin].filter(Boolean).join(' · ')),
          h('code',{},location.path)))),
        h('section',{class:'readerSurface'},h('h3',{},'SKILL.md'),reader));
      ui.openDrawer(item.name,detail);
      const active=()=>current()&&reader.isConnected;
      const archive=await capabilitySource('skill',row.id,active).catch(()=>null);
      if(!active())return;
      const normalize=value=>value.replace(/\r\n/g,'\n').trimEnd();
      const matches=archive&&normalize(archive.content)===normalize(item.content);
      await showSkillReading(reader,{resource:matches?archive.resource:{description:skillPurpose(item)},content:item.content},active);
    }catch(err){if(current())ui.toast(err.message);}
    finally {button.disabled=false;button.textContent=label;}
  }

  function draw() {
    const query=search.value.trim().toLowerCase();
    for(const button of filters.children){
      const active=button.dataset.agentFilter===selected;
      button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));
    }
    const sections=groups.filter(group=>selected==='all'||group.id===selected).flatMap(group=>{
      const items=group.items.filter(row=>matchesPurpose(row,query,skillPurpose));
      if(query&&!items.length)return [];
      const shown=selected==='all'&&!query?items.slice(0,3):items;
      const browse=shown.length<items.length?control(t('查看全部','View all'),()=>{
        selected=group.id;
        draw();
        filters.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
      },{class:'text-btn agentSkillBrowse','data-browse-agent':group.id,
        'aria-label':t('查看全部来自 ','View all skills from ')+groupLabel(group)}):null;
      return h('section',{class:'agentSkillGroup','data-agent-group':group.id},
        h('div',{class:'agentSkillHeading'},h('h2',{},groupLabel(group)),h('span',{class:'tag'},items.length),browse),
        items.length?h('div',{class:'skill-grid'},shown.map(row=>h('article',{class:'skill-card capabilityCard','data-agent-skill':row.id},
          h('div',{class:'skill-top'},h('span',{class:'skill-icon'},icon('puzzle'))),
          h('h3',{},row.name),h('p',{},skillPurpose(row)),
          h('div',{class:'skill-tags'},[...new Set(row.locations.map(location=>location.scope))].map(scope=>
            h('span',{class:'skill-cat'},scopes[scope]||scope))),
          h('div',{class:'skill-foot'},control(t('查看正文','Read skill'),event=>open(group,row,event.currentTarget),{class:'text-btn'}))))):
          h('p',{class:'empty'},t('这个 Agent 尚未发现本机 Skill。','No local skills were found for this agent.')));
    });
    results.replaceChildren(...(sections.length?sections:[h('p',{class:'empty'},t('没有匹配的 Skill。','No matching skills.'))]));
  }

  search.addEventListener('input',draw);
  ui.main.replaceChildren(heading('Capabilities / Skills','Skills',
    t('自动扫描本机和已登记的项目，按 Agent 整理 Skill。','Find skills on this device and in registered projects, grouped by agent.'),
    control(t('重新扫描','Rescan'),()=>ui.retry(),{id:'rescanAgentSkills'}),
    h('button',{class:'btn','data-page':'skill-config'},icon('settings'),t('Codex 配置','Codex settings')),
    h('button',{class:'btn','data-page':'library'},icon('book'),t('Skill 资源库','Skill resources')),importRepository(ui)),
    ...warnings.map(environment=>h('p',{class:'notice'},t('未能读取 Codex 环境','Could not read Codex environment')+' · '+environment)),
    h('div',{class:'toolbar'},filters,h('label',{class:'field field-sm'},icon('search'),search)),
    results,
    h('details',{class:'agentSkillSupport'},h('summary',{},t('支持扫描的 Agent','Supported agents')),
      h('p',{class:'muted'},supported.join(' · '))));
  draw();
}

async function inventoryPage(view,ui,env) {
  const skill=view==='skills';
  const list=()=>api(view+'.list',{environment:env.id,skill_purpose:skill&&t(true,false)});
  let data=await list();
  if(!ui.isCurrent())return;
  let filter='all',query='',detailNumber=0;
  const glyph=skill?'puzzle':'plug';
  const tabs=h('div',{class:'filter-chips'}),grid=h('div',{class:(skill?'skill-grid':'mcp-grid')+' capabilityGrid','aria-live':'polite'}),search=h('input',{type:'search',placeholder:skill?t('搜索 Skill…','Search skills…'):t('搜索 MCP 服务…','Search MCP servers…'),'aria-label':t('筛选能力','Filter capabilities')});
  const summary=h('div',{class:'summary-strip reveal',style:'--d:50ms'});
  const busy=new Set();
  function switches(row,afterChange) {
    const supported=row.toggle_supported??(row.mutable!==false||env.writable===false);
    const writable=row.toggle_writable??(supported&&env.writable!==false);
    const reason=!supported?t('此来源由外部管理','This source is managed externally'):!writable?t('当前环境不允许写入此条目','This item cannot be changed in the current environment'):'';
    return h('div',{class:'capability-switches'},(row.enabled==null?[true,false]:[!row.enabled]).map(enabled=>control(toggleLabel(enabled),async event=>{
      if(busy.has(row.id))return;
      const button=event.currentTarget;
      busy.add(row.id);button.disabled=true;button.setAttribute('aria-busy','true');
      try{
        await applySingleToggle(env.id,skill?'skill':'mcp',row,enabled,async result=>{
          if(!ui.isCurrent())return;
          ui.toast(result.status==='pending_reload'?t('配置已保存，等待 Codex 重新加载。','Configuration saved. Awaiting a Codex reload.'):t('配置已核对。','Configuration checked.'));
          data=await list();
          if(!ui.isCurrent())return;
          busy.delete(row.id);draw();
          if(afterChange)await afterChange();
          else (grid.querySelector(`[data-toggle="${CSS.escape(row.id)}"]`)||tabs.querySelector('[aria-pressed=true]'))?.focus({preventScroll:true});
        },false);
      }catch(err){if(ui.isCurrent())ui.toast(err.message);}
      finally{
        busy.delete(row.id);
        for(const item of ui.main.querySelectorAll('[data-toggle]')){
          if(item.dataset.toggle===row.id){item.disabled=!!reason;item.removeAttribute('aria-busy');}
        }
        if(button.isConnected){button.disabled=!!reason;button.removeAttribute('aria-busy');}
      }
    },{class:'btn capability-toggle',disabled:!!reason||busy.has(row.id),title:reason||null,'data-toggle':row.id,
      'aria-label':toggleLabel(enabled)+' '+(row.name||row.id)})));
  }
  async function openDetail(row) {
    const turn=++detailNumber;
    try {
      const res=await api(view+'.get',{id:row.id,environment:env.id,skill_purpose:skill&&t(true,false)});
      if(!ui.isCurrent()||turn!==detailNumber)return;
      const d=res.item||res, probe=res.last_probe||d.last_probe;
      const reader=h('section',{class:'readerSurface'},h('h3',{},skill?'SKILL.md':t('来源正文','Source document')),
        h('p',{class:'muted',role:'status'},t('正在读取本地原文…','Reading local source…')));
      const purpose=skill?skillPurpose(d):mcpPurpose(d);
      const detail=h('section',{},h('span',{class:'tileicon'},icon(skill?'puzzle':'plug')),h('h2',{},d.name||d.id),
        purpose?h('p',{class:'muted'},purpose):null,line(t('环境','Environment'),env.label),line(t('配置状态','Configuration'),setting(d)),
        line(t('客户端识别','Client recognition'),recognition(d)),line(t('当前桌面连接','Current desktop connection'),unknown()),
        line(t('来源','Source'),d.source||'—'));
      detail.append(switches(d,()=>openDetail(row)));
      detail.append(reader);
      if(!skill){
        if(d.config)detail.append(h('details',{},h('summary',{},t('配置摘录（已脱敏）','Redacted configuration excerpt')),
          h('pre',{class:'code'},JSON.stringify(d.config,null,2))));
        detail.append(h('h3',{},t('最近一次独立协议检测','Latest independent protocol check')));
        if(probe){
          detail.append(line(t('检测结果','Result'),probe.status),line(t('检测时间','Observed at'),probe.observed_at||'—'));
          if(Number.isFinite(probe.duration_ms)) detail.append(line(t('本次耗时','Duration'),probe.duration_ms+' ms'));
          if(probe.stages?.length)detail.append(h('ul',{},probe.stages.map(s=>h('li',{},s.stage+' · '+s.status))));
          if(probe.tools?.length)detail.append(h('div',{class:'tags'},probe.tools.map(tool=>h('span',{class:'tag'},tool.name))));
        } else detail.append(h('p',{class:'muted'},t('还没有独立协议检测记录。','No independent protocol check has been recorded.')));
      }
      detail.append(managed(ui,view,t('管理与诊断','Manage and diagnose')));ui.openDrawer(d.name||d.id,detail);
      const current=()=>ui.isCurrent()&&turn===detailNumber&&reader.isConnected;
      let archived,error;
      try{archived=await capabilitySource(skill?'skill':'mcp',row.id,current);}
      catch(err){error=err.message;}
      if(!current())return;
      if(skill&&archived?.content){
        const surface=h('div');
        reader.lastElementChild.replaceWith(surface);
        await showSkillReading(surface,archived,current);
        return;
      }
      const body=archived?.content||d.content;
      reader.lastElementChild.replaceWith(body?h('pre',{class:'code',tabindex:'0'},body):
        h('p',{class:'muted'},error||t('当前条目可查看配置和检测记录。来源正文尚未归档。','Configuration and checks are available. The source document has not been archived.')));
    }catch(err){if(ui.isCurrent())ui.toast(err.message);}
  }
  function draw() {
    const enabledCount=data.items.filter(row=>row.enabled===true).length;
    summary.replaceChildren(amount(t('已发现','Discovered'),data.items.length),amount(t('已启用','Enabled'),enabledCount),
      amount(t('已禁用','Disabled'),data.items.filter(row=>row.enabled===false).length),
      amount(t('独立客户端已识别','Recognized in an independent client'),data.items.filter(row=>row.client_state==='recognized_in_probe').length));
    const options=[['all',t('全部','All')],['on',t('已启用','Enabled')],['off',t('已禁用','Disabled')],['found',t('仅发现','Discovered')]];
    if(!tabs.children.length)tabs.append(...options.map(([key,label])=>control(label,()=>{filter=key;draw();},{class:'filter','data-filter':key})));
    for(const tab of tabs.children){
      const active=tab.dataset.filter===filter;
      tab.classList.toggle('active',active);tab.setAttribute('aria-pressed',String(active));
    }
    const selected=data.items.filter(row=>matchesPurpose(row,query,skill?skillPurpose:mcpPurpose)&&
      (filter==='all'||(filter==='on'&&row.enabled===true)||(filter==='off'&&row.enabled===false)||(filter==='found'&&row.enabled==null)));
    const cards=selected.map((row,i)=> {
      const delay='--d:'+(i%6*32+70)+'ms';
      const state=h('span',{class:skill?'skill-state '+(row.enabled===true?'on':''):'mcp-state'},
        h('i',{class:'dot '+(row.enabled===true?'ok':row.enabled===false?'warn':'')}),setting(row));
      const open=control(t('查看详情','Details'),()=>openDetail(row),{class:skill?'text-btn':'mcp-action'});
      if(skill)return h('article',{class:'skill-card capabilityCard reveal'+(row.enabled===false?' disabled':''),style:delay},
        h('div',{class:'skill-top'},h('span',{class:'skill-icon'},icon(glyph)),h('span',{class:'skill-ver'},row.version||row.scope||'')),
        h('h3',{},row.name||row.id),h('p',{},skillPurpose(row)||row.source||row.id),
        h('div',{class:'skill-tags'},h('span',{class:'skill-cat'},row.scope||env.label),h('span',{class:'skill-source'},recognition(row))),
        h('div',{class:'skill-foot'},state,open,switches(row)));
      const purpose=mcpPurpose(row);
      return h('article',{class:'mcp-card capabilityCard reveal'+(row.enabled===false?' offline':''),style:delay},
        h('div',{class:'mcp-head'},h('span',{class:'mcp-glyph'},icon('plug')),h('div',{class:'mcp-id'},
          h('h3',{},row.name||row.id),h('span',{},[row.transport,row.scope].filter(Boolean).join(' · '))),
          h('a',{class:'icon-btn sm',href:ui.manage('mcp'),'aria-label':t('配置管理','Configuration')},icon('sliders'))),
        purpose?h('p',{class:'mcp-purpose'},purpose):null,
        h('div',{class:'mcp-status'},state,h('span',{class:'mcp-tool-count'},recognition(row))),
        h('div',{class:'mcp-foot'},open,h('a',{class:'mcp-action',href:ui.manage('mcp')},icon('tool'),t('配置与协议检查','Configure and check')),switches(row)));
    });
    grid.replaceChildren(...(cards.length?cards:[h('p',{class:'filter-empty empty'},t('当前条件下没有项目。','No matching items.'))]));
    if(!skill)grid.append(h('a',{class:'mcp-add',href:ui.manage('mcp')},icon('plus'),h('strong',{},t('添加服务','Add service')),h('span',{},t('打开配置管理','Open configuration'))));
  }
  search.oninput=()=>{query=search.value.trim().toLowerCase();draw();};
  ui.main.replaceChildren(heading(skill?'Capabilities / Skills':'Integrations / Model Context Protocol',skill?t('Skills','Skills'):t('MCP 服务','MCP servers'),
    env.label,skill?h('button',{class:'btn','data-page':'skills'},icon('layers'),t('按 Agent 浏览','Browse by agent')):null,
    h('button',{class:'btn','data-page':skill?'library':'mcp-library'},icon('book'),skill?t('Skill 资源库','Skill resources'):t('MCP 资源库','MCP resources')),
    importRepository(ui),managed(ui,view,skill?t('导入 Skill','Import skill'):t('配置服务','Configure services'))),
    summary,!skill&&env.id==='isolated'?h('p',{class:'notice'},
      t('当前查看的是独立 Codex 环境。要查看已有的 MCP 配置，可切换到当前用户或已登记的项目环境。','You’re viewing the isolated Codex environment. To see existing MCP settings, select your user or a registered project environment.'),' ',
      h('a',{href:ui.manage('clients')},t('选择客户端环境','Choose client environment'))):null,
    ...(env.writable===false||skill&&data.items.some(row=>row.toggle_supported&&row.toggle_writable===false)?[h('p',{class:'notice'},
      env.writable===false?t('当前环境为只读。','This environment is read-only.'):t('部分 Skill 需要客户端主配置的写入授权。','Some skills require write access to the client configuration.'),' ',
      h('a',{href:ui.manage('clients')},t('前往客户端管理授权写入','Allow changes in Clients')))]:[]),
    h('div',{class:'toolbar reveal',style:'--d:65ms'},tabs,h('label',{class:'field field-sm'},icon('search'),search)),grid);
  draw();
}

async function statusPage(ui,env) {
  let lastCheck=null,paused=false;
  const samples=[];
  const metrics=h('div',{class:'status-metrics runtimeMetrics'});
  const diagnostics=h('section',{class:'card reveal',style:'--d:160ms'});
  const health=h('section',{class:'card health-card reveal',style:'--d:55ms'});
  const memory=h('section',{class:'card chart-card reveal',style:'--d:135ms'});
  const logs=h('div',{class:'log-stream'});
  const pause=control(t('暂停','Pause'),()=>{
    paused=!paused;pause.textContent=paused?t('恢复','Resume'):t('暂停','Pause');
    if(!paused)void refreshLogs();
  },{class:'text-btn'});
  const logCard=h('section',{class:'card log-card reveal',style:'--d:185ms'},cardHeading('LIVE LOGS',t('实时日志','Live logs'),pause),logs,
    h('div',{class:'log-foot'},h('span',{},h('i',{class:'live-dot'}),t('本机日志','Local logs')),managed(ui,'logs',t('在新面板打开','Open log manager'))));
  const refresh=control(t('刷新状态','Refresh status'),()=>read().catch(showFailure),{id:'refreshStatus'});
  const check=control(t('全面检测','Run checks'),async()=>{
    check.disabled=true;
    try{lastCheck=await api('health.check');if(ui.isCurrent())showChecks();}
    catch(err){if(ui.isCurrent())diagnostics.replaceChildren(failure(err,()=>check.click()));}
    finally{check.disabled=false;}
  },{id:'checkHealth',class:'btn primary'});
  function showFailure(err){if(ui.isCurrent()){ui.connection?.(false);diagnostics.replaceChildren(failure(err,()=>read().catch(showFailure)));}}
  function showChecks(){
    const rows=lastCheck?[...lastCheck.databases.map(db=>[db.name,db.status==='ok','SQLite']),
      [t('客户端配置','Client configuration'),lastCheck.adapter?.valid,t('当前环境','Current environment')]]:[];
    const good=rows.filter(row=>row[1]===true).length;
    const ratio=rows.length?good/rows.length:0;
    const ring=svg('svg',{class:'health-ring',viewBox:'0 0 140 140','aria-hidden':'true'});
    ring.append(svg('circle',{class:'hr-bg',cx:70,cy:70,r:58}),
      svg('circle',{class:'hr-fg',cx:70,cy:70,r:58,style:'stroke-dashoffset:'+(364.4*(1-ratio))}));
    health.replaceChildren(cardHeading('HEALTH',t('整体健康度','Overall health'),h('span',{class:'pill '+(ratio===1?'pill-ok':'')},
      lastCheck?t('最近检测','Last check'):t('待检测','Awaiting check'))),
      h('div',{class:'health-ring-wrap'},ring,h('div',{class:'health-center'},h('b',{},lastCheck?good+'/'+rows.length:'—'),h('span',{},t('检查通过','Checks passed')))),
      h('p',{class:'health-note'},lastCheck?String(lastCheck.time||'').replace('T',' ').slice(0,19):t('运行检测后显示实际结果','Run a check to see the results')),
      h('div',{class:'health-legend'},h('span',{},h('i',{class:'dot ok'}),t('正常 ','Passed ')+good),
        h('span',{},h('i',{class:'dot warn'}),t('待核对 ','Review ')+(rows.length-good))));
    diagnostics.replaceChildren(cardHeading('CHECKS',t('服务检查','Service checks')));
    if(!rows.length){diagnostics.append(h('p',{class:'muted'},t('点击「全面检测」检查本地数据库与客户端配置。','Run checks to verify local databases and client configuration.')));return;}
    diagnostics.append(h('div',{class:'check-list'},rows.map(([name,ok,caption])=>
      h('div',{class:'check-row'},h('span',{class:'check-ico'},icon(ok?'check':'alert')),
        h('div',{class:'check-main'},h('strong',{},name),h('small',{},caption)),h('span',{class:'check-state '+(ok?'ok':'warn')},
          h('i',{class:'dot '+(ok?'ok':'warn')}),ok?t('通过','Passed'):t('待核对','Review'))))));
  }
  async function refreshLogs(){
    if(paused)return;
    try{
      const data=await api('logs',{limit:10});
      if(!ui.isCurrent()||paused)return;
      logs.replaceChildren(...data.items.map(row=>h('div',{class:'log-line'},h('span',{class:'log-t'},String(row.time||'').slice(11,19)),
        h('span',{class:'log-l '+(row.status==='ok'?'ok':'warn')},row.status==='ok'?'INFO':String(row.status||'').toUpperCase()),
        h('span',{},row.action,Number.isFinite(row.duration_ms)?h('em',{},row.duration_ms+' ms'):null))));
      if(!data.items.length)logs.append(h('p',{class:'empty'},t('暂无本机日志','No local logs yet')));
    }catch{
      if(ui.isCurrent()&&!paused)logs.replaceChildren(h('p',{class:'empty'},t('未能读取本机日志','Local logs unavailable')));
    }
  }
  function drawMemory(svc){
    samples.push(svc.rss_bytes/1048576);
    if(samples.length>24)samples.shift();
    const low=Math.min(...samples)-1,high=Math.max(...samples)+1;
    const points=samples.map((v,i)=>[12+i/Math.max(1,samples.length-1)*616,109-(v-low)/(high-low)*92]);
    const [x,y]=points.at(-1);
    const chart=svg('svg',{class:'memoryChart',viewBox:'0 0 640 120',role:'img','aria-label':t('本次工作台进程内存采样','Current workspace process memory samples')});
    for(const y of [12,60,108])chart.append(svg('line',{x1:12,x2:628,y1:y,y2:y,stroke:'var(--line-2)'}));
    if(points.length>1)chart.append(svg('polyline',{points:points.map(point=>point.join(',')).join(' '),fill:'none',stroke:'var(--accent)','stroke-width':2}));
    chart.append(svg('circle',{cx:x,cy:y,r:4,fill:'var(--accent)'}));
    memory.replaceChildren(h('div',{class:'chart-head'},h('div',{},h('div',{class:'card-kicker'},'PROCESS RSS'),h('h2',{class:'card-title'},t('资源曲线','Resource trend'))),
      h('div',{class:'mini-tabbar chart-tabs'},h('button',{class:'active',type:'button','aria-pressed':'true'},t('内存','Memory')))),
      h('div',{class:'chart-wrap'},h('div',{class:'chart-axis'},h('span',{},high.toFixed(0)),h('span',{},((high+low)/2).toFixed(0)),h('span',{},low.toFixed(0))),chart,
        h('div',{class:'chart-x'},h('span',{},t('本次打开','This visit')),h('span',{},samples.length+t(' 个采样点',' samples')),h('span',{},t('现在','Now')))));
  }
  const tile=(g,label,value,unit,caption,id)=>h('div',{class:'metric-tile summaryItem reveal'},
    h('span',{class:'metric-label'},icon(g),label),h('b',{class:'metric-value'},h('span',{id,style:'font:inherit;color:inherit'},value),unit?h('span',{},unit):null),
    h('span',{class:'metric-sub'},caption));
  async function read(){
    refresh.disabled=true;
    try{
      const svc=await api('service.status');if(!ui.isCurrent())return;
      ui.connection?.(true);
      metrics.replaceChildren(
        tile('cpu',t('进程','Process'),svc.pid,'',t('工作台 PID','Workspace PID'),'servicePid'),
        tile('server',t('内存','Memory'),(svc.rss_bytes/1048576).toFixed(1),'MiB','RSS',''),
        tile('clock',t('已运行','Uptime'),duration(svc.uptime_seconds),'',t('本次启动','Current process'),''),
        tile('shield',t('桌面连接','Desktop connections'),svc.desktop_connections??unknown(),'',svc.enabled?t('stdio 已启用','stdio enabled'):t('stdio 已禁用','stdio disabled'),'desktopConnections'),
        memory);
      drawMemory(svc);
    }finally{refresh.disabled=false;}
  }
  ui.main.replaceChildren(heading('Observability / Runtime',t('运行状态','Service status'),env.label,refresh,check),
    h('div',{class:'status-top'},health,metrics),h('div',{class:'status-lower'},diagnostics,logCard));
  showChecks();await Promise.all([read(),refreshLogs()]);
  if(!ui.isCurrent())return;
  const refreshVisible=()=>{
    if(ui.isCurrent()&&!document.hidden&&!refresh.disabled){void read().catch(showFailure);void refreshLogs();}
  };
  const timer=setInterval(refreshVisible,10000);
  document.addEventListener('visibilitychange',refreshVisible);
  ui.onDispose(()=>{clearInterval(timer);document.removeEventListener('visibilitychange',refreshVisible);});
}

async function topology(ui,env) {
  const [inv,resources,profile]=await Promise.all([api('adapter.inventory',{environment:env.id}),api('knowledge.resources',{limit:1}),api('preset.current',{environment:env.id})]);
  if(!ui.isCurrent())return;
  const chart=svg('svg',{class:'graph',viewBox:'0 0 720 420',role:'group','aria-label':t('当前环境的配置关系','Configuration relationships')});
  const nodes=[
    [112,86,t('本地知识库','Knowledge'),resources.total+t(' 条资源',' resources'),'search'],
    [360,52,env.label,t('当前环境','Current environment'),'clients'],
    [608,86,'Skill',inv.skills.filter(r=>r.enabled===true).length+' / '+inv.skills.length,'skills'],
    [112,310,t('资源中心','Resources'),resources.total+t(' 条索引',' indexed'),'repository'],
    [608,310,'MCP',inv.mcp.filter(r=>r.enabled===true).length+' / '+inv.mcp.length,'mcp'],
    [360,358,profile.name||t('未应用预设','No active preset'),t('当前预设','Active preset'),'presets'],
  ];
  for(const [x,y] of nodes)chart.append(svg('path',{class:'flowline',d:'M360 202 Q'+x+' 202 '+x+' '+y,stroke:'var(--accent)',opacity:'.6',fill:'none'}));
  function node(x,y,label,sub,center=false) {
    const g=svg('g',{class:'node'});
    g.append(svg('title',{},label),svg('rect',{x:x-82,y:y-28,width:164,height:56,rx:10,fill:'var(--panel)',stroke:center?'var(--accent)':'var(--border)'}),
      svg('text',{x,y:y-2,'text-anchor':'middle',fill:'var(--text)','font-size':13},label.length>20?label.slice(0,19)+'…':label),
      svg('text',{x,y:y+16,'text-anchor':'middle',fill:'var(--muted)','font-size':11},sub));
    return g;
  }
  chart.append(node(360,202,'AI Hub',t('本地工作台','Local workspace'),true));
  for(const [x,y,label,sub,page] of nodes){
    const admin=['repository','clients'].includes(page);
    const a=svg('a',{href:admin?ui.manage(page):'#'+page,'aria-label':label});
    if(!admin)a.addEventListener('click',e=>{e.preventDefault();ui.go(page);});
    a.append(node(x,y,label,sub));chart.append(a);
  }
  ui.main.replaceChildren(heading('System / Graph',t('能力拓扑','Capability topology'),t('查看当前环境的资源、能力配置与预设。','Explore resources, configuration and presets in the selected environment.')),
    h('div',{class:'card topology'},chart),h('p',{class:'notice'},t('连线表示配置关系。Skill 和 MCP 显示已启用数与发现总数。','Lines show configuration relationships. Counts show enabled and discovered capabilities.')));
}
export async function renderServices(view,ui) {
  try{
    if(view==='agent-skills'){await agentSkills(ui);return;}
    const envs=await api('adapter.environments');
    const env=envs.items.find(x=>x.id===envs.selected);
    if(!env)throw Error(t('未找到当前客户端环境。','The selected client environment was not found.'));
    if(!ui.isCurrent())return;
    if(view==='status')await statusPage(ui,env);
    else if(view==='topology')await topology(ui,env);
    else await inventoryPage(view,ui,env);
  }catch(err){
    if(ui.isCurrent())ui.main.replaceChildren(failure(err,()=>ui.retry?ui.retry():renderServices(view,ui)));
  }
}
