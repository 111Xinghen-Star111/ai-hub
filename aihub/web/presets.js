import {state,t,api,h,icon,chip,fmt,date,items,json,facts,disclosure,btn,linkButton,actions,panel,head,empty,loading,failure,sub,localName,field,input,area,select,check,splitTags,need,modal,ask,receipt,pathField,table,toast} from './core.js';
import {changeDiff} from './capabilities.js';
import {openProject,grantProject,revokeProject,editPermissions,restoreRevision} from './project-actions.js';
const group=(...nodes)=>h('div',{class:'spaced'},nodes);
const act=(name,args={})=>api('preset.'+name,args);
const reload=()=>state.refresh();
const builtinNames={fullstack:['全栈开发','Full-stack development'],interface:['UI 与网页设计','Interface & web design'],mechanical:['机械设计','Mechanical design'],documents:['PPT 与文档制作','Presentations & documents'],gamemod:['游戏 MOD','Game modding'],novel:['长篇小说创作','Fiction writing'],research:['学习与科研','Learning & research'],coding:['普通编程','General programming'],lean:['低 Token 精简','Minimal context'],all:['全部能力','All capabilities'],custom:['用户自定义','Custom profile']};
const nameOf=r=>builtinNames[r.id]?.[0]===r.name?t(...builtinNames[r.id]):r.name;
const glyph=r=>({layout:'component',ruler:'edit',game:'terminal',book:'library',science:'health',leaf:'filter',grid:'layer',sliders:'preset'})[r.icon]||r.icon||'preset';
async function planModal(r){
  const envs=await api('adapter.environments');
  const m=modal(t('预览预设切换','Preview preset switch'));
  const env=select(items(envs).map(e=>[e.id,e.label||e.id]),r.environment||envs.selected);
  const project=input(r.project||''),temporary=check(t('临时应用，保留恢复入口','Apply temporarily and retain a restore point'),r.scope==='temporary');
  m.body.append(group(h('h3',{},nameOf(r)),field(t('目标配置环境','Target environment'),env),field(t('项目路径（可选）','Project path (optional)'),project),temporary.el));
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('生成差异','Generate diff'),async()=>{
    const result=await act('plan',{id:r.id,environment:env.value,project:project.value||undefined,temporary:temporary.control.checked});
    m.close();
    if(result.blocked||!result.id){
      const block=modal(t('预设被阻止','Preset switch blocked'),{wide:true});block.body.append(changeDiff(result));block.foot.append(btn(t('关闭','Close'),block.close));return;
    }
    if(!await ask(t('核对预设差异','Review preset diff'),nameOf(r)+' / '+env.value,{data:changeDiff(result),shared:!!result.requires_shared_ack,label:t('应用预设','Apply preset')}))return;
    const out=await act('apply',{plan_id:result.id,authorized:true,ack_shared:!!result.requires_shared_ack});await reload();receipt(t('预设应用结果','Preset application result'),out);
  },{kind:'primary',icon:'list'}));
}
async function restore(env){
  const current=await act('current',{environment:env});
  if(!current.id){toast(t('此环境没有当前预设','No active preset in this environment'));return;}
  if(!await ask(t('恢复切换前的预设','Restore previous preset'),(current.name||current.id)+' / '+env,{data:facts([[t('当前预设','Current'),current.name],[t('上一个预设','Previous'),current.previous?.name||'—'],[t('配置快照','Configuration snapshot'),current.snapshot_id||'—']]),shared:true}))return;
  const out=await act('restore',{environment:env,authorized:true,ack_shared:true});await reload();receipt(t('恢复结果','Restore result'),out);
}
async function history(id){
  const res=await act('history',{id}),m=modal(t('预设历史版本','Preset revision history'),{wide:true});
  const rows=items(res).map(v=>[v.version,date(v.time),v.name,v.mode,disclosure(t('版本内容','Revision contents'),json(v))]);
  m.body.append(rows.length?table([t('版本','Version'),t('保存时间','Saved'),t('名称','Name'),t('模式','Mode'),t('详情','Details')],rows):empty(t('暂无历史版本','No revisions')));
  m.foot.append(btn(t('关闭','Close'),m.close));
}
async function compare(r){
  const all=items(await act('list')).filter(o=>o.id!==r.id),m=modal(t('比较预设','Compare presets'),{wide:true});const other=select(all.map(x=>[x.id,nameOf(x)])),output=group();
  const run=async()=>{const cmp=await act('compare',{id:r.id,other_id:other.value});output.replaceChildren(cmp.changes?.length?table([t('字段','Field'),nameOf(r),other.selectedOptions[0]?.label],cmp.changes.map(c=>[c.field,fmt(c.before),fmt(c.after)])):empty(t('两份预设相同','The presets match')));};
  m.body.append(group(field(t('对比对象','Compare with'),other),actions(btn(t('比较','Compare'),run,{disabled:!all.length})),output));m.foot.append(btn(t('关闭','Close'),m.close));
}
async function presetDetail(r) {
  const m=modal(nameOf(r),{wide:true});
  m.body.append(group(facts([[t('说明','Description'),r.description||'—'],[t('模式','Mode'),localName(r.mode)],[t('配置环境','Environment'),r.environment||t('当前选择','Selected environment')],[t('项目绑定','Project binding'),r.project||'—'],[t('依赖软件','Dependencies'),r.requirements],[t('资源来源','Sources'),r.sources],[t('版本','Version'),r.version],[t('最近应用','Last applied'),date(r.last_used)],[t('上下文预算','Context budget'),r.budget],['Top-K',r.top_k]]),
    disclosure(t('定义及能力清单','Definition and capabilities'),json(r)),actions(btn(t('编辑','Edit'),()=>{m.close();return presetEdit(r);},{icon:'edit'}),btn(t('复制','Duplicate'),async()=>{await act('copy',{id:r.id});m.close();await reload();},{icon:'copy'}),btn(t('比较','Compare'),()=>compare(r)),btn(t('历史版本','History'),()=>history(r.id),{icon:'history'}),btn(t('导出','Export'),async()=>receipt(t('预设导出','Exported preset'),await act('export',{id:r.id})),{icon:'export'}),btn(r.favorite?t('取消收藏','Remove favorite'):t('收藏','Favorite'),async()=>{await act('save',{id:r.id,favorite:!r.favorite});m.close();await reload();},{icon:r.favorite?'starred':'star'}),btn(t('删除','Delete'),async()=>{
      if(!await ask(t('删除此预设','Delete preset'),nameOf(r),{label:t('删除预设','Delete preset')}))return;await act('delete',{id:r.id,authorized:true});m.close();await reload();
    },{kind:'danger-subtle'}))));
  m.body.append(actions(btn(t('工具权限','Tool permissions'),()=>editPermissions(r)),
    btn(t('恢复定义版本','Restore revision'),()=>restoreRevision(r)),r.project?btn(t('授权项目切换','Authorize project switching'),()=>grantProject(r)):null,
    r.auto_switch?btn(t('撤销项目授权','Revoke project grant'),()=>revokeProject(r)):null));
  m.foot.append(btn(t('关闭','Close'),m.close),btn(t('预览切换','Preview switch'),()=>{m.close();return planModal(r);},{kind:'primary'}));
}
export async function presetEdit(r={}) {
  const m=modal(r.id?t('编辑预设','Edit preset'):t('新建预设','New preset'),{wide:true});
  m.body.append(loading());
  try{
    const [envs,all]=await Promise.all([api('adapter.environments'),act('list')]);
    const title=input(r.name||'',{maxlength:100}),description=area(r.description||'',{rows:2}),mode=select([['incremental',t('增量调整','Incremental')],['whitelist',t('白名单（仅限受管范围）','Allowlist (managed scope only)')]],r.mode||'incremental');
    const env=select([['',t('应用时选择','Choose at application')],...items(envs).map(e=>[e.id,e.label||e.id])],r.environment||''),project=input(r.project||''),tags=input((r.tags||[]).join(', '));
    const top=input(r.top_k??6,{type:'number',min:1,max:50}),budget=input(r.budget??4000,{type:'number',min:128,max:32000}),sort=input(r.sort??100,{type:'number',min:0,max:100000});
    const requirements=input((r.requirements||[]).join(', ')),sources=input((r.sources||[]).join(', ')),categories=input((r.categories||[]).join(', '));
    const parent=select([['',t('无继承','None')],...items(all).filter(v=>v.id!==r.id).map(v=>[v.id,nameOf(v)])],r.parent||''),scope=select(['environment','project','client','global','temporary'].map(x=>[x,localName(x)]),r.scope||'environment'),iconName=input(r.icon||'sliders'),favorite=check(t('收藏此预设','Favorite preset'),!!r.favorite);
    const key=(kind,id)=>kind+'\t'+id,changes=new Map((r.changes||[]).map(v=>[key(v.kind,v.id),v])),managed=new Map((r.managed_scope||[]).map(v=>[key(v.kind,v.id),v]));
    let caps=[],request=0;
    const list=group(),q=input('',{type:'search','aria-label':t('筛选能力','Filter capabilities'),placeholder:t('按能力名或 ID 查找','Filter by name or ID')});
    const metrics=h('small',{class:'hint'});
    const refreshMetrics=()=>{metrics.textContent=t('配置指令 ','Rules ')+changes.size+' / '+t('授权管理范围 ','Managed scope ')+managed.size;};
    const renderCaps=()=>{
      const term=q.value.trim().toLowerCase(),filtered=caps.filter(c=>[c.id,c.name].some(v=>String(v||'').toLowerCase().includes(term)));
      const rows=filtered.slice(0,100).map(c=>{
        const k=key(c.kind,c.id),v=changes.get(k),choice=select([['',t('保留现状','Keep current')],['yes',t('启用','Enable')],['no',t('禁用','Disable')]],v?(v.enabled?'yes':'no'):'',fmt(c.name||c.id));choice.disabled=c.mutable===false||c.protected;
        choice.addEventListener('change',()=>{if(choice.value)changes.set(k,{kind:c.kind,id:c.id,enabled:choice.value==='yes'});else changes.delete(k);refreshMetrics();});
        const allow=check(t('受管','Manage'),managed.has(k));allow.control.disabled=choice.disabled;
        allow.control.addEventListener('change',()=>{if(allow.control.checked)managed.set(k,{kind:c.kind,id:c.id});else managed.delete(k);refreshMetrics();});
        return [h('div',{},h('b',{},c.name||c.id),sub(c.kind)),choice,allow.el];
      });
      list.replaceChildren(rows.length?table([t('能力','Capability'),t('指令','Rule'),t('白名单管理范围','Allowlist scope')],rows):empty(t('当前没有匹配能力','No matching capabilities')),sub(Math.min(filtered.length,100)+' / '+filtered.length));refreshMetrics();
    };
    const loadCaps=async()=>{const n=++request;list.replaceChildren(loading());try{const inv=await api('adapter.inventory',{environment:env.value||envs.selected});if(n!==request)return;caps=items(inv);renderCaps();}catch(err){list.replaceChildren(failure(err,loadCaps));}};
    env.addEventListener('change',loadCaps);q.addEventListener('input',renderCaps);
    const advanced=disclosure(t('检索、依赖与排序','Retrieval, dependencies and sorting'),h('div',{class:'form-grid'},
      field('Top-K',top),field(t('上下文预算','Context budget'),budget),field(t('继承自','Inherit from'),parent),field(t('作用范围','Scope'),scope),
      field(t('优先来源 ID','Preferred source IDs'),sources),field(t('优先分类','Preferred categories'),categories),field(t('依赖软件','Required software'),requirements),field(t('图标名','Icon name'),iconName),field(t('排序位置','Sort order'),sort),field(t('标签','Tags'),tags)));
    const capSection=disclosure(t('能力选择与授权范围','Capabilities & authorized scope'),group(q,metrics,list));
    m.body.replaceChildren(group(field(t('预设名称','Preset name'),title),field(t('说明','Description'),description),h('div',{class:'form-grid'},field(t('切换模式','Mode'),mode),field(t('配置环境','Environment'),env)),field(t('项目路径（可选）','Project path (optional)'),project),capSection,advanced,favorite.el));
    m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('保存预设','Save preset'),async()=>{
      const payload={id:r.id,name:need(title.value,t('预设名称','a preset name')),description:description.value,mode:mode.value,environment:env.value,project:project.value,scope:scope.value,parent:parent.value,tags:splitTags(tags.value),sources:splitTags(sources.value),categories:splitTags(categories.value),requirements:splitTags(requirements.value),top_k:Number(top.value),budget:Number(budget.value),sort:Number(sort.value),icon:iconName.value,favorite:favorite.control.checked,changes:[...changes.values()],managed_scope:[...managed.values()]};
      await act('save',payload);m.close();await reload();toast(t('预设已保存','Preset saved'));
    },{kind:'primary',icon:'save'}));
    capSection.addEventListener('toggle',()=>{if(capSection.open&&!caps.length)loadCaps();});
  }catch(err){m.body.replaceChildren(failure(err));}
}
function importing(){
  const m=modal(t('导入预设','Import preset')),p=input('',{placeholder:'D:\\…\\preset.json'});m.body.append(pathField(t('预设 JSON 路径','Preset JSON path'),p,['file']));
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('导入','Import'),async()=>{await act('import',{path:need(p.value,t('路径','a path'))});m.close();await reload();},{kind:'primary'}));
}
function recommend(){
  const m=modal(t('按任务推荐预设','Find a preset for a task'),{wide:true}),q=area('',{rows:3}),project=input('',{placeholder:'D:\\…'}),out=group();
  m.body.append(group(field(t('任务描述','Task description'),q),field(t('项目路径（可选）','Project path (optional)'),project),out));
  m.foot.append(btn(t('关闭','Close'),m.close),btn(t('获取推荐','Find matches'),async()=>{
    const results=items(await act('recommend',{query:q.value,project:project.value}));out.replaceChildren(results.length?table([t('预设','Preset'),t('匹配原因','Reasons'),t('分值','Score')],results.map(r=>[linkButton(nameOf(r),()=>presetDetail(r)),fmt(r.reasons),r.score])):empty(t('没有规则匹配','No matching rules'),t('可输入文件类型、项目路径或任务关键词。','Try a file extension, project path or task keyword.')));
  },{kind:'primary',icon:'search'}));
}
export async function presetPage(args){
  const [list,environment]=await Promise.all([act('list',{query:args.query||''}),api('adapter.environments')]);const env=environment.selected;const current=await act('current',{environment:env});
  const query=input(args.query||'',{type:'search','aria-label':t('搜索预设','Search presets'),placeholder:t('查找预设名称或标签','Find by name or tag')});
  const toolbar=h('form',{class:'toolbar',on:{submit:e=>{e.preventDefault();state.go('presets',{query:query.value.trim()});}}},query,h('button',{class:'button',type:'submit'},icon('search'),t('查找','Search')),btn(t('任务推荐','Recommendations'),recommend,{icon:'preset'}));
  toolbar.append(btn(t('打开绑定项目','Open bound project'),openProject,{icon:'folder'}));
  const grid=h('div',{class:'preset-grid'});
  const rows=items(list), selected=rows.find(r=>r.id===args.profile);
  for(const r of (selected?[selected,...rows.filter(row=>row!==selected)]:rows)){
    const title=linkButton(nameOf(r),()=>presetDetail(r),glyph(r));
    grid.append(h('article',{class:'panel preset-tile','data-highlighted':r===selected?'':null},h('div',{class:'row'},title,current.id===r.id?chip(t('当前','Active'),'good'):r.favorite?icon('starred'):null),
      r.description?h('p',{class:'sub'},r.description):null,h('div',{class:'tag-set'},chip(localName(r.mode)),chip('v'+r.version),r.project?chip(t('已绑定项目','Project bound'),'accent'):null),
      sub(t('显式能力 ','Explicit rules ')+(r.changes?.length||0)+' / Top-K '+r.top_k+' / '+t('预算 ','Budget ')+r.budget),
      actions(btn(t('预览切换','Preview switch'),()=>planModal(r),{icon:'eye'}),btn(t('详情','Details'),()=>presetDetail(r),{kind:'text'}))));
  }
  return [head(t('能力预设','Capability presets'),t('按任务组合知识与能力，先查看差异，再写入配置。','Group resources and capabilities by task and review a diff before writing.'),btn(t('导入预设','Import preset'),importing,{icon:'import'}),btn(t('新建预设','New preset'),()=>presetEdit(),{kind:'primary',icon:'add'})),
    group(panel(null,h('div',{class:'panel-body row wrap'},h('div',{},h('h3',{},t('当前预设','Current preset')),sub((current.name||t('尚未应用','No active preset'))+' / '+env)),btn(t('恢复上一个预设','Restore previous'),()=>restore(env),{icon:'restore',disabled:!current.id}))),toolbar,items(list).length?grid:empty(t('未找到预设','No matching presets')))];
}
