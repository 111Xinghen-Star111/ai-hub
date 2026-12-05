export const state = {lang:'zh',theme:'system',route:'overview',args:{},settings:{},go:null,refresh:null};
document.documentElement.classList.add('js');
export const t = (zh,en) => state.lang.startsWith('en') ? en : zh;
const fragment = new URLSearchParams(location.hash.slice(1));
const incoming = fragment.get('token');
if (incoming) {
  fragment.delete('token');
  history.replaceState(history.state,'',location.pathname+location.search+(fragment.size?'#'+fragment:''));
  try { sessionStorage.setItem('aihub.session',incoming); } catch {}
}
let token = incoming;
try { token ||= sessionStorage.getItem('aihub.session'); } catch {}
export async function api(action,args={}) {
  if (!token) throw Error(t('请从 AI Hub 桌面启动器重新打开工作区，以建立本机会话。','Reopen the workspace from the AI Hub desktop launcher to establish a local session.'));
  const response = await fetch('/api/'+encodeURIComponent(action),{method:'POST',credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify(args)});
  let body;
  try { body=await response.json(); } catch { throw Error(t('本地服务返回了无法读取的响应。','The local service returned an unreadable response.')); }
  if (!response.ok || !body.ok) throw Error(typeof body.error==='string'?body.error:body.error?.message || t('本地服务请求失败。','The local service request failed.'));
  return body.result;
}
export async function readFullText(resource,current=()=>true) {
  let offset=0,version=resource.version;
  const chunks=[];
  while(current()){
    const page=await api('knowledge.read',{id:resource.id,version,offset,limit:64000});
    if(!current())return null;
    version??=page.resource?.version;
    const body=String(page.content??'');
    chunks.push(body);
    if(!page.truncated)return chunks.join('');
    if(!body.length||page.offset!==offset)throw Error(t('无法继续读取正文','Could not continue reading the source'));
    offset+=[...body].length;
  }
  return null;
}
export async function capabilitySource(kind,id,current=()=>true) {
  const found=await api('knowledge.resources',{source:kind+'-source',tag:kind+':'+id,limit:1});
  const resource=found.items.find(item=>item.downloaded);
  if(!resource||!current())return null;
  const content=await readFullText(resource,current);
  return content===null?null:{resource,content};
}
export function h(tag,attrs={},...children) {
  const n=document.createElement(tag);
  for(const [key,value] of Object.entries(attrs||{})){
    if(value===null || value===undefined || value===false) continue;
    if(key==='class') n.className=value;
    else if(key==='on' && typeof value==='object') for(const [event,listener] of Object.entries(value)) n.addEventListener(event,listener);
    else if(key==='checked' || key==='disabled' || key==='selected') n[key]=Boolean(value);
    else n.setAttribute(key,String(value));
  }
  for(const child of children.flat(Infinity)) {
    if(child!==null && child!==undefined && child!==false) n.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return n;
}
const icons={home:'e80f',library:'e8f1',component:'e8a9',repo:'e8b7',skill:'e943',mcp:'e703',preset:'e9e9',client:'e7f4',logs:'e9d9',backup:'e777',settings:'e713',search:'e721',menu:'e700',theme:'e793',refresh:'e72c',add:'e710',import:'e8b5',export:'e8b6',chevron:'e76c',close:'e711',folder:'e8b7',file:'e8a5',code:'e943',image:'eb9f',clock:'e823',check:'e73e',alert:'e7ba',error:'e783',star:'e734',starred:'e735',copy:'e8c8',edit:'e70f',remove:'e74d',back:'e72b',next:'e72a',eye:'e890',lock:'e72e',link:'e71b',list:'e8fd',help:'e897',save:'e74e',play:'e768',stop:'e71a',history:'e81c',disk:'eda2',globe:'e774',terminal:'e756',filter:'e71c',down:'e70d',layer:'e81e',mail:'e715',tag:'e8ec',health:'e95e',restore:'e777',info:'e946',download:'e896',moon:'e708',sun:'e706',pin:'e718'};
export const icon = name=>h('span',{class:'icon','aria-hidden':'true'},String.fromCharCode(parseInt(icons[name]||icons.file,16)));
export const txt = (title,sub)=>h('span',{class:'text'},h('b',{},title),sub?h('small',{},sub):null);
export const sub = text=>h('div',{class:'sub'},text);
export const chip = (label,tone='')=>h('span',{class:'chip '+tone},label);
export function fmt(value){
  if(value===null || value===undefined || value==='') return t('未知','Unknown');
  if(typeof value==='boolean') return value?t('是','Yes'):t('否','No');
  if(Array.isArray(value)) return value.map(fmt).join(', ') || '—';
  if(typeof value==='object') return JSON.stringify(value);
  return String(value);
}
export function date(value) {
  if(!value) return t('尚无记录','Not recorded');
  const d=new Date(typeof value==='number' && value<1e12?value*1000:value);
  return Number.isNaN(d.getTime())?fmt(value):new Intl.DateTimeFormat(state.lang==='en'?'en-GB':'zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(d);
}
export function bytes(n) {
  if(!Number.isFinite(n)) return '—';
  let i=0;
  while(n>=1024 && i<4){n/=1024;i++;}
  return n.toLocaleString(undefined,{maximumFractionDigits:i?1:0})+' '+['B','KiB','MiB','GiB','TiB'][i];
}
export const items = data => Array.isArray(data)?data:(data?.items||[]);
export const json = data => h('pre',{class:'plain'},JSON.stringify(data,null,2));
export const disclosure = (title,body)=>h('details',{class:'disclosure'},h('summary',{},title),body);
export function facts(entries) {
  return h('dl',{class:'facts'},entries.map(([label,v])=>[h('dt',{},label),h('dd',{},v instanceof Node?v:fmt(v))]));
}
const names = {
  ok:['正常','OK'],success:['成功','Success'],ready:['就绪','Ready'],running:['运行中','Running'],completed:['已完成','Completed'],done:['已完成','Done'],enabled:['已启用','Enabled'],disabled:['已禁用','Disabled'],configured:['已配置','Configured'],discovered:['已发现','Discovered'],installed:['已安装','Installed'],unknown:['未知','Unknown'],unobserved:['尚无观测','Unobserved'],failed:['失败','Failed'],error:['错误','Error'],missing:['缺失','Missing'],warning:['警告','Warning'],pending:['待处理','Pending'],active:['生效中','Active'],queued:['排队中','Queued'],cancelled:['已取消','Cancelled'],canceled:['已取消','Canceled'],downloaded:['已保存','Downloaded'],local:['本地','Local'],metadata_only:['仅元数据','Metadata only'],metadata:['仅元数据','Metadata only'],tools_available:['可列举工具','Tools available'],pending_reload:['待重新加载','Reload pending'],blocked:['已阻止','Blocked'],skipped:['已跳过','Skipped'],passed:['通过','Passed'],isolated:['隔离配置','Isolated environment'],global:['全局','Global'],user:['用户','User'],project:['项目','Project'],plugin:['插件','Plugin'],managed:['受管','Managed'],unavailable:['不可用','Unavailable'],incremental:['增量','Incremental'],whitelist:['白名单','Allowlist'],allowlist:['白名单','Allowlist'],full:['完整','Full'],approved:['已批准','Approved'],denied:['已拒绝','Denied'],healthy:['正常','Healthy'],available:['可用','Available'],valid:['有效','Valid'],unchanged:['无变更','Unchanged'],updated:['已更新','Updated'],created:['已创建','Created'],partial:['部分完成','Partial'],not_observable:['不可观测','Unobservable']
};
export const localName = value => names[value]?t(...names[value]):fmt(value);
export function status(value) {
  const v=String(value??'unknown').toLowerCase();
  const tone=/^(ok|ready|enabled|completed|done|passed|approved|success|active|healthy|available|valid|downloaded|tools_available)$/.test(v)?'good':/fail|error|blocked|denied|missing|invalid/.test(v)?'bad':/pending|warn|partial|running|queued/.test(v)?'warn':'';
  return chip(localName(v),tone);
}
let toastTimer;
export function toast(message){
  const target=document.getElementById('notice');
  target.replaceChildren(h('div',{class:'toast'},message));
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>target.replaceChildren(),5500);
}
export function problem(err,element) {
  const message=err?.message||String(err);
  const box=element?.closest('dialog')?.querySelector('.error-slot');
  if(box) box.replaceChildren(h('div',{class:'inline-error',role:'alert'},message));
  else toast(message);
}
export function btn(label,fn,{icon:name,kind='',disabled=false,aria,title}={}) {
  const b=h('button',{type:'button',class:kind==='icon'?'icon-button':kind==='text'?'text-button':'button '+kind,disabled,'aria-label':aria,title:title||(kind==='icon'?aria||label:null)},name?icon(name):null,kind==='icon'?null:label);
  b.addEventListener('click',async()=>{
    const prior=b.disabled;
    try{
      const result=fn?.(b);
      if(result instanceof Promise){b.disabled=true;b.setAttribute('aria-busy','true');await result;}
    }catch(err){problem(err,b);}
    finally{if(b.isConnected){b.disabled=prior;b.removeAttribute('aria-busy');}}
  });
  return b;
}
export const iconBtn = (label,name,fn)=>btn(label,fn,{icon:name,kind:'icon',aria:label});
export const actions = (...children)=>h('div',{class:'actions'},children);
export const panel = (title,content,action)=>h('section',{class:'panel'},title?h('div',{class:'panel-head'},h('h2',{},title),action):null,content);
export function empty(title,description,action,name='folder'){
  return h('div',{class:'empty'},icon(name),h('h3',{},title),description?h('p',{},description):null,action);
}
export const loading = ()=>h('div',{class:'loading',role:'status','aria-label':t('正在读取','Loading')},h('div',{class:'skeleton'}),h('div',{class:'skeleton'}),h('span',{class:'visually-hidden'},t('正在读取本地数据','Loading local data')));
export const failure = (err,retry)=>h('div',{class:'error-box',role:'alert'},icon('alert'),h('h3',{},t('读取失败','Unable to load')),h('p',{},err.message||String(err)),retry?btn(t('重试','Retry'),retry,{icon:'refresh'}):null);
export const head = (title,description,...commands)=>h('header',{class:'page-head'},h('div',{},h('h1',{},title),description?h('p',{},description):null),actions(...commands));
export function table(headings,rows) {
  return h('div',{class:'table-wrap'},h('table',{},h('thead',{},h('tr',{},headings.map(c=>h('th',{scope:'col'},c)))),h('tbody',{},rows.map(row=>h('tr',{},row.map(c=>h('td',{},c)))))));
}
export const linkButton = (label,fn,ic)=>h('button',{type:'button',class:'table-link',on:{click:e=>Promise.resolve(fn()).catch(err=>problem(err,e.currentTarget))}},ic?icon(ic):null,label);
export const field = (label,control,hint)=>h('label',{class:'field'},h('span',{class:'field-label'},label),control,hint?h('small',{class:'hint'},hint):null);
export function input(value='',attrs={}) { const n=h('input',{type:'text',...attrs}); n.value=value??''; return n; }
export function area(value='',attrs={}) { const n=h('textarea',{...attrs}); n.value=value??''; return n; }
export function select(options,value,aria) {
  const s=h('select',{'aria-label':aria},options.map(o=>h('option',{value:o[0]},o[1])));
  if(value!==undefined && value!==null) s.value=value;
  return s;
}
export function check(label,checked=false) {
  const control=h('input',{type:'checkbox',checked});
  return {control,el:h('label',{class:'check-label'},control,label)};
}
export const splitTags = value => value.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean);
export const need = (value,label)=>{if(!String(value??'').trim()) throw Error(t('请填写','Enter')+' '+label);return value.trim();};
export function modal(title,{wide=false}={}) {
  const before=document.activeElement;
  const body=h('div',{class:'modal-body'}),foot=h('div',{class:'modal-foot'}),errors=h('div',{class:'error-slot','aria-live':'polite'});
  const titleNode=h('h2',{id:'m-'+crypto.randomUUID()},title);
  const d=h('dialog',{class:'modal'+(wide?' wide':''),'aria-labelledby':titleNode.id},h('header',{class:'modal-head'},titleNode,iconBtn(t('关闭','Close'),'close',()=>d.close())),body,errors,foot);
  d.addEventListener('close',()=>{d.remove();if(before?.isConnected) before.focus({preventScroll:true});},{once:true});
  document.body.append(d);d.showModal();
  return {el:d,body,foot,errors,close:()=>d.close()};
}
export async function ask(title,description,{data,shared=false,label,warning=true}={}) {
  const m=modal(title);
  const content=h('div',{class:'spaced'},h('p',{class:warning?'notice-box warning':'notice-box'},description));
  if(data) content.append(data instanceof Node?data:json(data));
  const ack=check(t('我已核对配置环境及共享影响','I reviewed the environment and shared impact'));
  if(shared) content.append(ack.el);
  m.body.append(content);
  return new Promise(resolve=>{
    let accepted=false;
    const confirm=btn(label||t('确认执行','Confirm'),()=>{accepted=true;m.close();},{kind:warning?'danger':'primary',disabled:shared});
    ack.control.addEventListener('change',()=>{confirm.disabled=!ack.control.checked;});
    m.foot.append(btn(t('取消','Cancel'),m.close),confirm);
    m.el.addEventListener('close',()=>resolve(accepted),{once:true});
  });
}
export function receipt(title,data) {
  const m=modal(title,{wide:true});
  m.body.append(json(data??{}));
  m.foot.append(btn(t('关闭','Close'),m.close));
}
export async function pickPath(control,kind) {
  const result=await api('system.pick',{kind});
  if(result?.path) { control.value=result.path;control.dispatchEvent(new Event('input')); }
  else {control.focus();toast(t('可直接输入本机绝对路径。','You can enter a local absolute path.'));}
}
export function pathField(label,control,kinds=['file','folder']) {
  return h('div',{class:'field'},field(label,control),actions(kinds.map(kind=>btn(kind==='file'?t('选文件','Choose file'):t('选目录','Choose folder'),()=>pickPath(control,kind),{icon:kind==='file'?'file':'folder'}))));
}
export async function copyText(text,notify=toast) {
  try { await navigator.clipboard.writeText(text); }
  catch { const a=area(text);const host=document.querySelector('dialog[open]:last-of-type')||document.body;host.append(a);a.select();const ok=document.execCommand('copy');a.remove();if(!ok)throw Error(t('系统剪贴板不可用','Clipboard unavailable')); }
  notify(t('已复制到剪贴板','Copied to clipboard'));
}
export function pageNav(offset,limit,total,move) {
  const start=total?offset+1:0;
  return h('div',{class:'pager'},h('span',{},start+'–'+Math.min(offset+limit,total)+' / '+total),actions(btn(t('上一页','Previous'),()=>move(Math.max(0,offset-limit)),{disabled:offset===0}),btn(t('下一页','Next'),()=>move(offset+limit),{disabled:offset+limit>=total})));
}
export function setAppearance(settings={}) {
  state.settings={...state.settings,...settings};state.lang=state.settings.language||'zh';state.theme=state.settings.theme||'system';
  const dark=state.theme==='dark' || (state.theme==='system' && matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme=dark?'dark':'light';document.documentElement.lang=state.lang.startsWith('en')?'en':'zh-CN';
}
matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>setAppearance());
