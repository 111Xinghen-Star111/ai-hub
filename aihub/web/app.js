import {state,t,h,icon,btn,iconBtn,api,loading,failure,modal,input,txt,setAppearance,problem} from './core.js';
import {library,openResource} from './knowledge.js';
import {clientPage,capabilityPage} from './capabilities.js';
import {presetPage} from './presets.js';
import {overviewPage,logsPage,settingsPage,backupPage} from './ops.js';

const groups=[
  [['工作区','Workspace'],[['overview','home','总览','Overview'],['library','library','知识库','Knowledge'],['components','component','组件与模板','Components & templates'],['repository','repo','资源仓库','Resources']]],
  [['能力管理','Capabilities'],[['skills','skill','Skill 管理','Skills'],['mcp','mcp','MCP 管理','MCP servers'],['presets','preset','能力预设','Presets'],['clients','client','客户端管理','Clients']]],
  [['系统','System'],[['logs','logs','运行监控','Monitoring'],['backup','backup','备份恢复','Backups'],['settings','settings','设置','Settings']]]
];
const all=groups.flatMap(x=>x[1]);
const params=new URLSearchParams(location.search);
const originPage=params.get('from');
const returnTo=originPage&&/^[a-z]+$/.test(originPage)?'./#'+originPage:null;
if(returnTo) document.documentElement.classList.add('workspace-tool');
let renderId=0;
function commandPanel(){
  const m=modal(t('全局搜索与命令','Search and commands'));
  const field=input('',{type:'search',placeholder:t('搜索知识或跳转到页面','Search knowledge or open a page'),'aria-label':t('全局搜索','Global search')});
  const list=h('div',{class:'spaced'});m.body.append(field,list);
  let seq=0,timer;
  const select=(text,ic,fn)=>h('button',{class:'result-row',on:{click:()=>{m.close();Promise.resolve(fn()).catch(problem);}}},icon(ic),text);
  async function update(){
    const id=++seq;
    const q=field.value.trim();
    const routes=all.filter(r=>r.slice(2).join(' ').toLowerCase().includes(q.toLowerCase()));
    list.replaceChildren(...routes.map(r=>select(t(r[2],r[3]),r[1],()=>state.go(r[0]))));
    if(q){
      const result=await api('knowledge.search',{query:q,limit:6,budget:1200});
      if(id!==seq||!m.el.isConnected)return;
      list.append(...result.items.map(r=>select(txt(r.title,r.source),'file',()=>openResource(r.id))));
      if(!list.children.length)list.append(h('p',{class:'muted'},t('没有匹配的资源或页面','No matching resources or pages')));
    }
  }
  field.addEventListener('input',()=>{++seq;clearTimeout(timer);timer=setTimeout(()=>update().catch(problem),160);});
  m.el.addEventListener('close',()=>{++seq;clearTimeout(timer);});
  update().catch(problem);field.focus();
}
const pages={overview:overviewPage,library:()=>library('library',state.args),components:()=>library('components',state.args),
  repository:()=>library('repository',state.args),skills:()=>capabilityPage('skills',state.args),
  mcp:()=>capabilityPage('mcp',state.args),clients:clientPage,presets:()=>presetPage(state.args),logs:()=>logsPage(state.args),
  backup:backupPage,settings:settingsPage};
async function render(){
  const id=++renderId;
  const title=all.find(r=>r[0]===state.route)||all[0];
  const rail=h('aside',{class:'sidebar'},h('div',{class:'brand'},h('span',{class:'brand-mark','aria-hidden':'true'}),h('strong',{},'AI Hub')),
    h('nav',{class:'rail-nav','aria-label':t('主导航','Main navigation')},groups.map(([name,entries])=>h('section',{class:'nav-group'},
      h('h2',{},t(...name)),entries.map(([route,ic,zh,en])=>h('button',{class:'nav-item',type:'button','data-page':route,
        'aria-current':state.route===route?'page':null,on:{click:()=>state.go(route)}},icon(ic),t(zh,en)))))),
    h('a',{class:'rail-foot',href:'./'},icon('back'),t('返回工作台','Back to workspace')));
  const layout=h('div',{class:'layout'});
  const toggle=()=>layout.classList.toggle('nav-open');
  const menu=iconBtn(t('导航菜单','Navigation menu'),'menu',toggle);menu.classList.add('mobile-only');
  const command=h('button',{class:'command-launch','aria-label':t('全局搜索','Global search'),on:{click:commandPanel}},
    icon('search'),h('span',{class:'label'},t('全局搜索','Search')),h('kbd',{},'Ctrl K'));
  const main=h('main',{id:'main',class:'page',tabindex:'-1','aria-busy':'true'},loading());
  layout.append(rail,h('button',{class:'mobile-backdrop','aria-label':t('关闭导航','Close navigation'),on:{click:toggle}}),
    h('div',{class:'workspace'},h('header',{class:'topbar'},h('div',{class:'crumb'},menu,h('span',{},'AI Hub'),h('span',{class:'sep'},'/'),h('b',{},t(title[2],title[3]))),
      h('div',{class:'top-actions'},command,iconBtn(t('刷新页面','Refresh view'),'refresh',()=>render()))),main));
  document.getElementById('shell').replaceChildren(layout);
  if(returnTo){
    rail.remove();
    layout.querySelector('.mobile-backdrop')?.remove();
    layout.querySelector('.topbar').replaceChildren(h('a',{class:'button',href:returnTo},icon('back'),
      t('返回工作台','Back to workspace')),h('div',{class:'toolTrail'},
      h('span',{class:'trailGroup'},t('本地管理 /','Local management /')),h('strong',{},t(title[2],title[3]))));
  }
  try{
    const nodes=await pages[state.route]();
    if(id!==renderId)return;
    main.replaceChildren(...(Array.isArray(nodes)?nodes:[nodes]));
  }catch(err){if(id===renderId)main.replaceChildren(failure(err,render));}
  finally{main.setAttribute('aria-busy','false');}
}
state.go=(route,args={})=>{
  state.route=pages[route]?route:'overview';state.args=args;
  history.replaceState({route:state.route,args},'',location.pathname+location.search+'#'+state.route);
  return render();
};
state.refresh=render;
async function watchChanges(){
  const views=['overview','clients','skills','mcp','presets'];
  let hash='';
  while(document.visibilityState!=='unloaded'){
    if(document.hidden||!views.includes(state.route)){
      await new Promise(resolve=>setTimeout(resolve,2000));
      continue;
    }
    try{
      const observed=await api('adapter.watch',{hash,seconds:15});
      hash=observed.hash;
      if(observed.changed&&views.includes(state.route)){
        const dialog=document.querySelector('dialog[open]');
        if(dialog)dialog.addEventListener('close',()=>render(),{once:true});
        else await render();
      }
    }catch{
      await new Promise(resolve=>setTimeout(resolve,5000));
    }
  }
}
window.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){
    e.preventDefault();if(!document.querySelector('dialog[open]'))commandPanel();
  }
});
const initial=location.hash.slice(1);
try{setAppearance(await api('settings.get'));}catch{}
const initialArgs=history.state?.args||{};
if(initial==='presets'&&params.has('profile'))initialArgs.profile=params.get('profile');
await state.go(pages[initial]?initial:'overview',initialArgs);
void watchChanges();
