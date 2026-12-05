import {api, h, t, setAppearance} from './core.js';
import {icon} from './workspace-visuals.js';
import {dashboard, designPage, presetPage, settingsPage} from './workspace-pages.js';
import {renderKnowledge, openResource, renderLibraryDetail} from './live-knowledge.js';
import {renderServices} from './live-services.js';

const groups=[
  [['工作台','Workspace'],[['home','dashboard','概览','Overview'],['components','layers','组件','Components'],
    ['templates','template','模板','Templates'],['skills','sparkles','Skills','Skills'],['search','book','知识库','Knowledge']]],
  [['集成','Integrations'],[['mcp','plug','MCP','MCP'],['status','activity','运行状态','Service status']]],
  [['配置','Configuration'],[['presets','sliders','能力预设','Presets'],['design','palette','设计语言','Design language'],['docs','code','开发指南','Developer guide']]],
];
const routes=[...groups.flatMap(g=>g[1]),['library','library','Skill 资源库','Skill resources'],
  ['skill-config','sparkles','Codex Skill 配置','Codex Skill settings'],
  ['mcp-library','plug','MCP 资源库','MCP resources'],
  ['topology','network','能力拓扑','Topology'],['settings','settings','系统设置','Settings']];
const aliases={overview:'home',knowledge:'search',guide:'docs'};
const $=id=>document.getElementById(id);
const manage=route=>'./manage.html?from='+encodeURIComponent(active)+'#'+encodeURIComponent(route);
let context, dispose=[], epoch=0, active='home', toastTimer, previousFocus;
const componentOrigins=new Map();
let componentOriginSerial=0;

function toast(message) {
  clearTimeout(toastTimer); $('toast').textContent=message; $('toast').hidden=false;
  toastTimer=setTimeout(()=>{$('toast').hidden=true;},3500);
}
function connection(ok) {
  $('connection').replaceChildren(h('i',{class:'live-dot'}),ok?t('本机已连接','Local host connected'):t('连接未建立','Disconnected'));
  $('connection').classList.toggle('disconnected',!ok);
  if(!ok||!$('footConnection').dataset.ready)$('footConnection').textContent=ok?t('本机已连接','Local host connected'):t('连接未建立','Disconnected');
  if(!ok)delete $('footConnection').dataset.ready;
}
function closeLayers() {
  if($('drawerOverlay').hidden && $('overlay').hidden) return;
  for(const id of ['drawerOverlay','overlay']) { $(id).classList.remove('open'); $(id).inert=true; $(id).hidden=true; }
  $('shell').inert=false;
  if(previousFocus?.isConnected) previousFocus.focus({preventScroll:true});
}
function openDrawer(title,content) {
  closeLayers(); previousFocus=document.activeElement;
  $('drawerLabel').textContent=title; $('drawerBody').replaceChildren(content);
  $('drawerOverlay').hidden=false; $('drawerOverlay').inert=false; $('drawerOverlay').classList.add('open'); $('shell').inert=true; $('closeDrawer').focus();
}
function setSummary(summary) {
  $('environment').textContent=summary.environment_label; $('version').textContent='v'+summary.version;
  $('footerPreset').textContent=summary.current_preset||t('本地工作空间','Local workspace');
  if(Number.isFinite(summary.rssBytes)){
    $('footConnection').replaceChildren(h('span',{},'PID '+summary.pid),h('span',{},t('内存 ','RSS ')+(summary.rssBytes/1048576).toFixed(1)+' MiB'));
    $('footConnection').dataset.ready='true';
  }
  const counts={components:summary.componentCount};
  for(const [route,count] of Object.entries(counts)) {
    const slot=$('nav').querySelector(`[data-count-for="${route}"]`);
    if(slot&&count!=null)slot.textContent=count;
  }
  const indicator=$('nav').querySelector('[data-page=status] .nav-dot');
  if(indicator)indicator.hidden=!summary.issues;
}
function nav(route) {
  if(!$('navMarker')) {
    $('nav').classList.add('has-indicator');
    $('nav').replaceChildren(h('div',{id:'navMarker',class:'shared-indicator','aria-hidden':'true'}),
      ...groups.flatMap(([name,items])=>[h('div',{class:'nav-label'},t(...name)),
        ...items.map(([id,glyph,zh,en])=>h('button',{class:'nav-item','data-page':id,title:t(zh,en),'aria-label':t(zh,en)},
          icon(glyph),h('span',{},t(zh,en)),id==='components'?h('span',{'data-count-for':id,class:'nav-count'}):null,
          id==='status'?h('span',{class:'nav-dot',hidden:true,'aria-label':t('有配置需核对','Configuration needs review')}):null))]));
  }
  const navRoute={'skill-config':'skills','mcp-library':'mcp','component-detail':'components','template-detail':'templates'}[route]||route;
  for(const button of document.querySelectorAll('#nav .nav-item,.mobile-nav .mn-item[data-page]')) {
    const selected=button.dataset.page===navRoute;
    button.classList.toggle('active',selected);
    if(selected) button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  }
  positionNavMarker();
  const entry=routes.find(r=>r[0]===route);
  $('crumb').textContent=entry?t(entry[2],entry[3]):route==='template-detail'?t('模板详情','Template details'):t('组件详情','Component details');
  $('environmentLink').href=manage('clients');
}
function positionNavMarker() {
  const button=$('nav').querySelector('.active'), marker=$('navMarker');
  if(!marker)return;
  marker.hidden=!button;
  if(!button)return;
  marker.style.width=`${button.offsetWidth}px`;
  marker.style.height=`${button.offsetHeight}px`;
  marker.style.transform=`translate(${button.offsetLeft}px,${button.offsetTop}px)`;
}
async function go(requested,opts={}) {
  const code=++epoch, normalized=aliases[requested]||requested;
  const detail=/^(component|template)\/([a-f0-9]{32})(\/code)?$/.exec(normalized);
  const route=detail?detail[1]+'-detail':routes.some(r=>r[0]===normalized)?normalized:'home';
  dispose.splice(0).forEach(fn=>fn()); closeLayers(); active=route;
  setRail(false);
  const destination=detail?normalized:route;
  const entry=location.hash.slice(1)===destination?history.state:null;
  const restored=opts.restoreHistory?componentOrigins.get(entry?.componentOrigin):null;
  nav(route); history.replaceState(entry,'',location.pathname+location.search+'#'+destination);
  const main=$('main'),page=h('section',{class:'view active page',id:'view-'+route});
  main.dataset.route=route;
  main.setAttribute('aria-busy','true'); main.dataset.state='loading'; main.replaceChildren(page);
  page.append(h('p',{class:'muted',role:'status'},t('正在读取本机数据…','Reading local data…')));
  main.scrollTop=0;
  const openDetail=(kind,id,showCode=false)=>{
    const next=kind+'/'+id+(showCode?'/code':'');
    if(next===destination||!ui.isCurrent())return;
    const origin=++componentOriginSerial;
    componentOrigins.set(origin,{scroll:main.scrollTop,knowledge:ui.captureKnowledge?.(),resource:id});
    history.replaceState({...history.state,componentOrigin:origin},'');
    history.pushState({componentParent:true},'','#'+next);
    void go(next);
  };
  const backDetail=()=>entry?.componentParent?history.back():go(detail?.[1]==='template'?'templates':'components');
  const ui={main:page,isCurrent:()=>code===epoch,onDispose:fn=>dispose.push(fn),retry:()=>go(destination,opts),openDrawer,openDetail,
    backDetail,go,toast,manage,setSummary,toggleTheme,connection,opts,restoredKnowledge:restored?.knowledge};
  context=ui;
  try {
    if(route==='home') await dashboard(ui);
    else if(route==='design') await designPage(ui);
    else if(route==='presets') await presetPage(ui);
    else if(route==='settings') await settingsPage(ui);
    else if(detail) await renderLibraryDetail(detail[1],detail[2],Boolean(detail[3]),ui);
    else if(route==='skills') await renderServices('agent-skills',ui);
    else if(route==='skill-config') await renderServices('skills',ui);
    else if(['mcp','status','topology'].includes(route)) await renderServices(route,ui);
    else await renderKnowledge(route,ui);
    if(!ui.isCurrent()) return;
    if(restored){
      main.scrollTo({top:restored.scroll,behavior:'instant'});
      page.querySelector(`[data-resource="${CSS.escape(restored.resource)}"]`)?.focus({preventScroll:true});
    }
    const ok=!page.querySelector('[role=alert]');
    main.dataset.state=ok?'ready':'error'; connection(ok);
    if(ok && route==='status' && opts.check) page.querySelector('#checkHealth')?.click();
  } catch(err) {
    if(!ui.isCurrent()) return;
    main.dataset.state='error'; connection(false);
    page.replaceChildren(h('section',{class:'card docbody',role:'alert'},h('h1',{},t('无法读取本机数据','Could not read local data')),
      h('p',{},err.message),h('button',{class:'btn',on:{click:ui.retry}},icon('refresh'),t('重试','Retry'))));
  } finally {
    if(ui.isCurrent()) main.setAttribute('aria-busy','false');
  }
}
async function toggleTheme() {
  try {
    const theme=document.documentElement.dataset.theme==='light'?'dark':'light';
    setAppearance(await api('settings.save',{theme}));
    if(active==='settings') await go('settings');
  } catch(err) {toast(err.message);}
}
function commands(navigationOnly=false) {
  closeLayers(); previousFocus=document.activeElement;
  const label=navigationOnly?t('搜索页面','Find pages'):t('搜索页面或本地知识','Find pages or local knowledge');
  const input=h('input',{type:'search',maxlength:512,placeholder:label+'…','aria-label':label});
  const list=h('div',{class:'palette-list cmdlist'}),dialog=$('modal');
  const dismiss=h('button',{class:'icon-btn sm',title:t('关闭','Close'),'aria-label':t('关闭','Close'),on:{click:closeLayers}},h('kbd',{},'Esc'));
  dialog.replaceChildren(h('div',{class:'palette-search'},icon('search'),input,dismiss),list,
    h('div',{class:'palette-foot'},h('span',{},h('kbd',{},'↑'),h('kbd',{},'↓'),t('选择','Select')),h('span',{},h('kbd',{},'↵'),t('打开','Open')),h('span',{class:'palette-brand'},'AIHub')));
  let timer,seq=0;
  const item=(title,kind,glyph,fn)=>h('button',{class:'palette-item cmditem',on:{click:()=>{closeLayers();fn();}}},icon(glyph),
    h('span',{class:'p-main'},h('strong',{},title),h('small',{},kind)));
  const update=()=>{
    const id=++seq,query=input.value.trim(),lower=query.toLowerCase();
    clearTimeout(timer);
    list.replaceChildren(...routes.filter(r=>r.slice(2).join(' ').toLowerCase().includes(lower))
      .map(([id,glyph,zh,en])=>item(t(zh,en),t('页面','Page'),glyph,()=>go(id))));
    if(!query||navigationOnly) return;
    timer=setTimeout(async()=>{
      try {
        const data=await api('knowledge.search',{query,limit:6,mode:'keyword',budget:2100});
        if(id!==seq || $('overlay').hidden || !input.isConnected) return;
        list.append(...data.items.map(r=>item(r.title,t('资源','Resource'),'file',()=>openResource(r.id,context).catch(e=>toast(e.message)))));
        if(!list.children.length) list.append(h('p',{class:'empty'},t('没有匹配结果','No matches')));
      } catch(err) {if(id===seq && input.isConnected)list.append(h('p',{class:'notice'},err.message));}
    },220);
  };
  input.addEventListener('input',update);
  dialog.onkeydown=e=>{
    const buttons=[...list.querySelectorAll('button')];
    const i=buttons.indexOf(document.activeElement);
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault(); const next=e.key==='ArrowDown'?i+1:(i<1?buttons.length-1:i-1);buttons[next%buttons.length]?.focus();
    } else if(e.key==='Enter' && e.target===input){e.preventDefault();buttons[0]?.click();}
  };
  setRail(false); update(); $('overlay').hidden=false; $('overlay').inert=false; $('overlay').classList.add('open'); $('shell').inert=true; input.focus();
}
const mobile=matchMedia('(max-width:760px)');
function setRail(open) {
  $('rail').classList.toggle('open',open);
  $('rail').inert=mobile.matches&&!open;
  if(open) $('railScrim').hidden=false;
  $('railScrim').classList.toggle('open',open);
  for(const id of ['mobileCollapse','moreNav']) $(id).setAttribute('aria-expanded',String(open));
}
for(const id of ['mobileCollapse','moreNav']) $(id).onclick=()=>setRail(!$('rail').classList.contains('open'));
$('railScrim').onclick=()=>setRail(false);
mobile.addEventListener('change',()=>{setRail(false);positionNavMarker();});
$('openSearch').onclick=()=>commands();
$('notifications').onclick=async()=>{
  const ui=context;
  try {
    const current=await api('service.status');
    if(!ui?.isCurrent()) return;
    openDrawer(t('通知','Notifications'),h('section',{},h('h2',{},t('服务通知','Service notifications')),
      h('p',{class:'notice'},current.last_alert?[current.last_alert.time,current.last_alert.type].filter(Boolean).join(' · '):t('当前没有运行告警。','No runtime alerts.')),
      h('button',{class:'btn','data-page':'status'},t('查看运行状态','Service status'))));
  } catch(err) {toast(err.message);}
};
$('closeDrawer').onclick=closeLayers;
for(const id of ['overlay','drawerOverlay']) $(id).onclick=e=>{if(e.target===$(id)) closeLayers();};
document.addEventListener('click',e=>{
  const target=e.target.closest('[data-page]');
  if(target && !e.defaultPrevented){e.preventDefault();void go(target.dataset.page);}
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){closeLayers();setRail(false);return;}
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();commands();return;}
  const layer=!$('overlay').hidden?$('modal'):!$('drawerOverlay').hidden?$('drawerOverlay'):null;
  if(layer&&e.key==='Tab'){
    const focusable=[...layer.querySelectorAll('button:not(:disabled),input,a[href],select,textarea,[tabindex="0"]')].filter(n=>n.getClientRects().length);
    const first=focusable[0],last=focusable.at(-1);
    if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus();}
    else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus();}
  }
});
const initial=location.hash.slice(1);
try {setAppearance(await api('settings.get'));} catch { /* Each view displays its own connection error. */ }
await go(initial);
new ResizeObserver(positionNavMarker).observe($('nav'));
if(active!=='home') Promise.all([api('overview'),api('knowledge.resources',{type:'component',limit:1}),api('service.status')])
  .then(([summary,components,service])=>setSummary({...summary,componentCount:components.total,pid:service.pid,rssBytes:service.rss_bytes})).catch(()=>{});
window.addEventListener('hashchange',()=>go(location.hash.slice(1),{restoreHistory:true}));
window.addEventListener('pageshow',e=>{if(e.persisted)go(location.hash.slice(1));});
