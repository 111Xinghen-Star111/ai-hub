import {api, h, t} from './core.js';
import {cardHeading,heading, icon} from './workspace-visuals.js';
import {openRepositoryImport} from './live-knowledge.js';

const badge = (name, tone='') => h('span',{class:'tileicon '+tone},icon(name));
const route = (page, label, glyph, primary=false) => h('button',{
  class:'btn'+(primary?' primary':''),'data-page':page,
},icon(glyph),label);
const manageLink = (ui, page, label, glyph='chev', primary=false) =>
  h('a',{href:ui.manage(page),class:'btn'+(primary?' primary':'')},icon(glyph),label);
const detailLine = (label,value,tone='') => h('div',{class:'healthline'},
  h('i',{class:'dot '+tone}),h('span',{},label),h('span',{class:'right small muted'},value));
const eventNames = {
  'knowledge.search':['知识检索','Knowledge search'],
  'knowledge.import_local':['导入本地资源','Imported local resources'],
  'knowledge.annotate':['更新资源标注','Resource annotation'],
  'health.check':['运行诊断','Health check'],
  'settings.save':['保存设置','Saved settings'],
  'preset.apply':['应用能力预设','Applied preset'],
};
const duration=seconds=>seconds<60?seconds+' s':seconds<3600?Math.floor(seconds/60)+' min':Math.floor(seconds/3600)+' h '+Math.floor(seconds%3600/60)+' min';

function motionSpot(hero, ui) {
  const spot=hero.querySelector('.hero-spot');
  const reduced=matchMedia('(prefers-reduced-motion:reduce)');
  let frame;
  hero.addEventListener('pointermove',event=>{
    if(event.pointerType==='touch'||reduced.matches||document.documentElement.dataset.motion==='reduced')return;
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(()=>{
      const bounds=hero.getBoundingClientRect();
      spot.style.setProperty('--spot-x',event.clientX-bounds.left-270+'px');
      spot.style.setProperty('--spot-y',event.clientY-bounds.top-270+'px');
    });
  },{passive:true});
  ui.onDispose(()=>cancelAnimationFrame(frame));
}

export async function dashboard(ui) {
  const [summary,service,sources,components,profile]=await Promise.all([
    api('overview'),api('service.status'),api('knowledge.sources'),api('knowledge.resources',{type:'component',limit:1}),api('preset.current'),
  ]);
  if(!ui.isCurrent())return;
  ui.setSummary({...summary,componentCount:components.total,pid:service.pid,rssBytes:service.rss_bytes});
  const view=document.getElementById('reference-home').content.cloneNode(true);
  const find=selector=>view.querySelector(selector);
  const fill=(selector,value)=>{find(selector).textContent=value;};
  const words=(zh,en)=>t(zh,en);
  const stats=[
    ['skills','skills',words('已发现 Skills','Discovered skills'),summary.skills,words('个',''),words('已启用','Enabled')+' '+summary.enabled_skills,words('当前客户端','Current client')],
    ['search','resources',words('知识条目','Knowledge entries'),summary.resources,words('条',''),words('本地索引','Local index'),sources.total+words(' 个数据源',' sources')],
    ['mcp','mcp',words('MCP 服务','MCP servers'),summary.enabled_mcp,'/ '+summary.mcp_servers,words('已启用','Enabled'),words('当前环境','Current environment')],
    ['status','activity',words('最近活动','Recent activity'),summary.activities.length,words('项',''),words('本机日志','Local logs'),words('最新记录','Recent events')],
  ];
  for(const [index,stat] of [...view.querySelectorAll('.stat')].entries()){
    const [page,key,label,n,unit,caption,detail]=stats[index];
    const button=h('button',{class:stat.className,'data-page':page,type:'button'});
    button.append(...stat.childNodes);
    button.querySelector('.stat-label').lastChild.textContent=label;
    const metric=button.querySelector('.stat-value span');metric.dataset.metric=key;metric.textContent=n;
    button.querySelector('.stat-value small').textContent=unit;
    button.querySelector('.stat-foot').replaceChildren(h('span',{class:'delta'},caption),h('span',{},detail));
    stat.replaceWith(button);
  }
  for(const [selector,value] of Object.entries({'.s-skill small':summary.enabled_skills,'.s-mcp small':summary.enabled_mcp,
    '.s-comp small':components.total,'.s-kb small':summary.resources}))fill(selector,value);
  const emptyLibrary=summary.resources===0;
  fill('.hero-copy .lede',emptyLibrary
    ?words('知识库还是空的。导入自己的资料，或查看本机的 Skills 和 MCP 服务。','Your library is empty. Import your own resources or explore local skills and MCP servers.')
    :words('组件、模板、Skill、知识与 MCP 在同一个工作台里被发现、组装、运行——从想法到可用能力，只需要一次检索。','Find components, templates, skills, knowledge and MCP in one workspace.'));
  find('.hero-copy').classList.add('heroCopy');
  const search=find('#heroSearch');
  search.placeholder=words('描述你想完成的事，搜索本地知识与能力…','Describe what you want to do and search local knowledge…');
  search.setAttribute('aria-label',words('搜索本地知识','Search local knowledge'));
  find('#heroSend').setAttribute('aria-label',words('搜索','Search'));
  find('#heroForm').onsubmit=event=>{event.preventDefault();void ui.go('search',{query:search.value.trim(),focusSearch:true});};
  const shortcuts=find('.quick-chips');
  if(emptyLibrary){
    shortcuts.replaceChildren(
      manageLink(ui,'library',words('导入本地资料','Import local resources'),'folder',true),
      route('skills',words('发现本机 Skills','Discover local skills'),'sparkles'),
      route('mcp',words('查看 MCP 服务','Browse MCP servers'),'plug'),
    );
    if(summary.environment==='isolated')shortcuts.append(manageLink(ui,'clients',words('选择客户端环境','Choose client environment'),'settings'));
  }else{
    for(const button of shortcuts.querySelectorAll('[data-prompt]'))button.onclick=()=>{search.value=button.dataset.prompt;search.focus();};
  }
  shortcuts.append(h('button',{type:'button',class:emptyLibrary?'btn':'chip',
    on:{click:()=>openRepositoryImport(ui,()=>dashboard(ui).catch(err=>ui.toast(err.message)))}},
    icon('link'),words('导入 GitHub 仓库','Import GitHub repository')));
  for(const element of view.querySelectorAll('[data-go]')){
    element.dataset.page=element.dataset.go==='knowledge'?'search':element.dataset.go;
    delete element.dataset.go;
  }
  const today=new Date(),locale=document.documentElement.lang;
  const day=new Intl.DateTimeFormat(locale,{month:'long',day:'numeric'}).format(today);
  const weekday=new Intl.DateTimeFormat(locale,{weekday:'short'}).format(today);
  fill('#overviewDate',day+' · '+weekday);
  fill('.bento .pill-ok',words('本机已连接','Local host connected'));
  fill('.upside-num',duration(service.uptime_seconds));
  fill('.upside-label',words('工作台已运行','Workspace uptime'));
  const latencies=summary.activities.map(row=>Number(row.duration_ms)).filter(n=>Number.isFinite(n)&&n>=0).reverse();
  const max=Math.max(...latencies,1);
  find('.sparkbars').replaceChildren(...latencies.map(n=>h('i',{style:'--h:'+Math.max(8,100*n/max)+'%'})));
  find('.spark-scale').replaceChildren(h('span',{},words('最近操作耗时','Recent operation durations')),h('span',{},words('现在','Now')));
  const services=[
    [words('工作台进程','Workspace process'),'PID '+service.pid,true],
    [words('本地知识库','Local knowledge'),summary.resources+words(' 条',' resources'),true],
    ['MCP stdio',service.enabled?words('已启用','Enabled'):words('已停用','Disabled'),service.enabled],
    [words('桌面客户端','Desktop client'),service.desktop_connections??words('未观测','Unobserved'),service.desktop_connections!=null],
  ];
  find('.svc-list').replaceChildren(...services.map(([name,value,ok])=>h('div',{class:'svc'},h('span',{class:'dot '+(ok?'ok':'warn')}),
    h('span',{class:'svc-name'},name),h('span',{class:'svc-meta'},value))));
  const activePreset=summary.current_preset;
  fill('#activePresetName',activePreset||words('未应用预设','No active preset'));
  fill('.preset-name-row div span',words('当前客户端环境','Current client environment'));
  fill('.preset-name-row .pill',activePreset?words('已应用','Active'):words('未应用','Inactive'));
  find('.preset-chips').replaceChildren(...(profile.tags||[]).slice(0,4).map(tag=>h('span',{class:'mini-chip'},tag)));
  const budget=profile.budget;
  fill('.budget-top span:first-child',words('字符预算','Character budget'));
  fill('.budget-top span:last-child',Number.isFinite(budget)?new Intl.NumberFormat().format(budget):'—');
  find('.budget-bar i').style.width='0%';
  const log=find('.bento [data-toast]');
  log.replaceWith(h('a',{class:'text-btn',href:ui.manage('logs')},words('查看全部','View all'),icon('arrow')));
  find('.activity').replaceChildren(...summary.activities.slice(0,3).map(item=>{
    const name=eventNames[item.action];
    return h('div',{class:'act-row'},h('span',{class:'act-ico '+(item.status==='ok'?'acid':'violet')},icon('activity')),
      h('div',{class:'act-main'},h('strong',{},name?t(...name):item.action),h('span',{class:'act-sub'},item.status)),
      h('span',{class:'act-time'},String(item.time||'').replace('T',' ').slice(0,16)));
  }));
  if(!summary.activities.length)find('.activity').append(h('p',{class:'empty'},words('暂无本机活动','No local activity yet')));
  const share=summary.resources?Math.round(100*Math.max(0,...sources.items.map(row=>row.resource_count))/summary.resources):0;
  find('.donut').style.setProperty('--p',share);
  fill('.donut-inner b',share+'%');
  fill('.donut-inner span',words('最大来源','Top source'));
  find('.know-meta strong').replaceChildren(String(summary.resources),h('span',{},words('条可检索',' searchable')));
  fill('.know-meta p',summary.last_sync?words('最近同步于 ','Last synchronized ')+String(summary.last_sync).slice(0,16).replace('T',' '):words('读取本机知识库中的组件、模板与原文。','Browse components, templates and source text from the local library.'));
  motionSpot(find('.hero'),ui);
  ui.main.replaceChildren(view);
}

function syncMotion(choice) {
  const reduced=choice==='reduced'||matchMedia('(prefers-reduced-motion: reduce)').matches;
  document.documentElement.dataset.motion=reduced?'reduced':'system';
  return reduced;
}
function savedMotion() {
  try{return localStorage.getItem('aihub.motion')||'system';}catch{return 'system';}
}
syncMotion(savedMotion());
matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change',()=>syncMotion(savedMotion()));

export function designPage(ui) {
  const contents=document.getElementById('reference-design').content.cloneNode(true);
  const mode=contents.querySelector('#motionPolicy');
  const report=contents.querySelector('#motionPolicyState');
  const display=()=>{report.textContent=syncMotion(mode.value)?t('减少动态效果已启用','Reduced motion enabled'):t('标准动效','Standard motion');};
  mode.value=savedMotion();display();
  mode.onchange=()=>{
    try{localStorage.setItem('aihub.motion',mode.value);}catch{ /* The current choice still applies. */ }
    display();
  };
  const preference=matchMedia('(prefers-reduced-motion: reduce)');
  preference.addEventListener('change',display);
  ui.onDispose(()=>preference.removeEventListener('change',display));
  for(const copy of contents.querySelectorAll('[data-copy]'))copy.onclick=async()=>{
    try{await navigator.clipboard.writeText(copy.dataset.copy);ui.toast(t('已复制 ','Copied ')+copy.dataset.copy);}
    catch{ui.toast(t('剪贴板不可用','Clipboard unavailable'));}
  };
  for(const button of contents.querySelectorAll('.motion-item'))button.onclick=()=>{
    if(syncMotion(mode.value))return;
    const track=button.querySelector('.motion-track'),dot=track.firstElementChild;
    dot.getAnimations().forEach(animation=>animation.cancel());
    dot.animate([{translate:'0 0'},{translate:Math.max(0,track.clientWidth-dot.offsetWidth)+'px 0'}],
      {duration:Number.parseInt(button.style.getPropertyValue('--dur'),10),easing:button.style.getPropertyValue('--ease').trim()});
  };
  contents.querySelector('.page-actions').append(route('settings',t('系统设置','Settings'),'settings'));
  ui.main.replaceChildren(contents);
}

export async function presetPage(ui) {
  const [presets,current]=await Promise.all([api('preset.list'),api('preset.current')]);
  if(!ui.isCurrent()) return;
  const list=h('div',{class:'preset-list presetPicker reveal'}),detail=h('section',{class:'card preset-editor presetDetail reveal','aria-live':'polite'});
  const selected=current.id||presets.items[0]?.id;
  function choose(p) {
    for(const option of list.children){
      const active=option.dataset.preset===p.id;
      option.classList.toggle('active',active);option.setAttribute('aria-pressed',String(active));
    }
    const manage=new URL(ui.manage('presets'),location.href);
    manage.searchParams.set('profile',p.id);
    const changes=p.changes||[];
    detail.replaceChildren(h('div',{class:'editor-head'},h('div',{},h('div',{class:'card-kicker'},'PRESET'),h('h2',{},p.name),
      h('p',{},p.description||t('可用预设','Available preset'))),p.id===current.id?h('span',{class:'pill pill-acid'},t('当前预设','Active preset')):null),
      h('div',{class:'editor-body'},h('div',{},h('h3',{class:'ed-label'},t('检索配置','Retrieval settings')),
        h('div',{class:'model-box'},h('span',{class:'model-glyph'},icon('database')),h('div',{},h('strong',{},t('本地知识库','Local knowledge')),
          h('span',{},t('每次检索 ','Results per search ')+p.top_k))),h('div',{class:'budget-panel'},
          h('div',{class:'budget-head'},t('字符预算','Character budget'),h('b',{},p.budget)),
          h('div',{class:'big-budget known-meter'}),h('p',{class:'small dim'},t('版本','Version')+' '+p.version)),
        h('div',{class:'tags',style:'margin-top:12px'},(p.tags||[]).map(tag=>h('span',{class:'tag'},tag)))),
      h('div',{},h('h3',{class:'ed-label'},t('能力组合','Capabilities'),h('span',{},changes.length+t(' 项显式规则',' rules'))),
        h('div',{class:'budget-panel'},changes.length?changes.map(rule=>h('div',{class:'detailrow'},h('span',{},rule.kind),h('strong',{},rule.id))):
          h('p',{class:'small dim'},t('此预设没有显式能力规则。','This preset has no explicit capability rules.'))))),
      h('div',{class:'editor-foot'},h('a',{class:'btn primary',href:manage.href},icon('arrow'),t('预览变更与应用','Preview changes and apply'))));
    if(!syncMotion(savedMotion()))detail.animate([{opacity:.55,translate:'0 5px'},{opacity:1,translate:'0 0'}],{duration:220,easing:'ease-out'});
  }
  for(const p of presets.items)list.append(h('button',{type:'button',class:'preset-opt presetOption','data-preset':p.id,'aria-pressed':'false',on:{click:()=>choose(p)}},
    h('div',{class:'preset-opt-top'},h('span',{class:'preset-opt-ico'},icon(p.id==='interface'?'palette':'layers')),
      h('span',{},h('strong',{class:'preset-opt-name'},p.name),h('small',{class:'preset-opt-count'},p.id===current.id?
        t('当前预设','Active preset'):(p.tags||[]).slice(0,2).join(' · ')))),
    h('p',{},p.description||(p.tags||[]).slice(0,4).join(' · ')),
    h('div',{class:'preset-dots','aria-hidden':'true'},Array.from({length:7},(_,i)=>h('i',{class:i<(p.changes?.length||0)?'on':''})),h('span',{},(p.changes?.length||0)+t(' 项规则',' rules')))));
  const initial=presets.items.find(p=>p.id===selected)||presets.items[0];
  ui.main.replaceChildren(heading('Capability composer / Presets',t('能力预设','Capability presets'),
    t('为当前客户端选择能力组合，应用前可以核对变更。','Choose a profile and review configuration changes before applying.'),
    manageLink(ui,'presets',t('管理与应用预设','Manage and apply presets'),'layers',true)),
    h('div',{class:'preset-layout presetLayout'},list,detail));
  if(initial)choose(initial);
  else detail.append(h('p',{class:'empty'},t('还没有预设。','No presets available.')));
}

export async function settingsPage(ui) {
  const [config,env]=await Promise.all([api('settings.get'),api('adapter.environments')]);
  if(!ui.isCurrent()) return;
  const row=(glyph,title,description,button)=>h('div',{class:'listrow'},badge(glyph),
    h('div',{},h('h3',{},title),h('div',{class:'small dim'},description)),h('div',{class:'end'},button));
  const selected=env.items.find(e=>e.id===env.selected);
  ui.main.replaceChildren(heading('System / Preferences',t('系统设置','Settings'),t('管理工作台外观、资料位置和客户端环境。','Manage appearance, data and client environments.')),
    h('div',{class:'settingsLayout'},
      h('section',{class:'card settingsAppearance'},h('h2',{},t('工作台外观','Workspace appearance')),
        h('div',{class:'themeSample','aria-hidden':'true'},h('i'),h('i'),h('i'),h('i')),
        row('palette',t('主题模式','Theme'),({system:t('跟随系统','System'),light:t('浅色','Light'),dark:t('深色','Dark')})[config.theme]||config.theme,
          h('button',{class:'btn',on:{click:ui.toggleTheme}},icon('sun'),t('切换主题','Toggle theme')))),
      h('section',{class:'card settingsGroup'},cardHeading('WORKSPACE',t('本地工作空间','Local workspace')),
        row('terminal',t('客户端环境','Client environment'),selected?.label||env.selected,manageLink(ui,'clients',t('管理环境','Manage clients'),'terminal')),
        row('folder',t('本地资料目录','Local data folder'),config.data_dir,manageLink(ui,'library',t('管理资料','Manage knowledge'),'folder')),
        row('database',t('备份与恢复','Backup and restore'),t('查看备份及校验结果','View backups and integrity checks'),manageLink(ui,'backup',t('打开备份','Backups'),'database')),
        row('settings',t('桌面设置','Desktop settings'),t('语言、后台运行与监控','Language, background process and monitoring'),manageLink(ui,'settings',t('打开设置','Open settings'),'settings')))));
}
