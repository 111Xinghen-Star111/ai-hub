import {state,t,api,h,icon,txt,chip,fmt,date,items,json,facts,disclosure,btn,linkButton,actions,panel,head,empty,loading,failure,sub,status,localName,field,input,area,select,check,need,modal,ask,receipt,pathField,copyText,table,toast,capabilitySource} from './core.js';
import {showSkillReading} from './skill-reading.js';
const group=(...children)=>h('div',{class:'spaced'},children);
const kindLabel=k=>k==='skill'?'Skill':'MCP';
const ns=k=>k==='skill'?'skills':'mcp';
const envLabel=e=>e?.label||e?.id||t('未知环境','Unknown environment');
const envSelect=(data,selected)=>select(items(data).map(e=>[e.id,envLabel(e)]),selected||data.selected,t('配置环境','Configuration environment'));
const changed=()=>state.refresh();
function changeDiff(data) {
  const list=data.changes||[];
  const warnings=[...(data.warnings||[]),...(data.missing||[]),...(Array.isArray(data.blocked)?data.blocked:[])];
  const display=value=>typeof value==='boolean'?status(value?'enabled':'disabled'):fmt(value);
  return group(facts([[t('目标环境','Environment'),localName(data.environment)],[t('配置文件','Configuration file'),data.config_path],
    ...(!data.single?[[t('配置指纹','Baseline hash'),data.base_hash||'—']]:[])]),
    list.length?table([t('对象','Capability'),t('原状态','Before'),t('计划状态','After')],list.map(c=>[
      h('div',{},fmt(c.name||c.id),sub(kindLabel(c.kind))),display(c.before??c.previous??c.old_enabled??c.from??'—'),display(c.after??c.enabled??c.new_enabled??c.to)
    ])):h('p',{class:'hint'},t('没有配置差异。','No configuration changes.')),
    warnings.length?h('div',{class:'notice-box warning'},warnings.map(w=>h('div',{},fmt(w)))):null,
    disclosure(t('查看完整计划','Full plan'),json(data)));
}
export {changeDiff};
export async function applyChanges(env,changes,label,onChange=changed,{mode,showReceipt=true}={}) {
  if(!changes.length) return;
  const plan=await api('adapter.plan',{environment:env,changes,label,...(mode?{mode}:{})});
  if(!plan.id||plan.blocked===true){receipt(t('计划不能执行','Plan cannot be applied'),plan);return;}
  if(!await ask(t('核对配置变更','Review configuration change'),label,{data:changeDiff(plan),shared:!!plan.requires_shared_ack,label:t('确认写入配置','Write configuration')})) return;
  const result=await api('adapter.commit',{plan_id:plan.id,authorized:true,ack_shared:!!plan.requires_shared_ack});
  await onChange(result);if(showReceipt)receipt(t('配置写入结果','Configuration write result'),result);
}
export const toggleLabel=value=>value?t('启用','Enable'):t('禁用','Disable');
export async function applySingleToggle(env,kind,row,enabled,onChange,showReceipt=true) {
  const label=[toggleLabel(enabled),row.name||row.id,row.plugin].filter(Boolean).join(' · ');
  await applyChanges(env,[{kind,id:row.id,enabled}],label,onChange,{mode:'single',showReceipt});
}
function parseObject(text,label) {
  let data;
  try{data=JSON.parse(text);}catch{throw Error(t('请输入有效的 JSON 对象','Enter a valid JSON object')+' · '+label);}
  if(!data||typeof data!=='object'||Array.isArray(data))throw Error(t('需要 JSON 对象','Expected a JSON object')+' · '+label);
  return data;
}
async function authorize(action,payload,title,impact,{data,shared=false,onChange=changed}={}) {
  if(!await ask(title,impact,{data,shared})) return false;
  const result=await api(action,{...payload,authorized:true,ack_shared:shared});
  await onChange();receipt(t('操作结果','Operation result'),result);return true;
}
function skillInstall(env,existing,onChange=changed) {
  const m=modal(existing?t('更新 Skill','Update Skill'):t('导入并安装 Skill','Install Skill'));
  const path=input('',{placeholder:'D:\\…\\SKILL.md'});
  m.body.append(group(pathField(t('本地 SKILL.md 来源','Local SKILL.md source'),path,['file']),h('p',{class:'notice-box'},t('资源文件将部署到选定的受管环境。安装后可在该环境检测识别状态。','The resource will be deployed to the managed environment. You can check client recognition afterward.'))));
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('核对安装','Review installation'),async()=>{
    const source=need(path.value,t('文件路径','a file path'));
    if(await authorize(existing?'skills.update':'skills.install',{environment:env,source,...(existing?{id:existing.id}:{})},existing?t('更新 Skill','Update Skill'):t('安装 Skill','Install Skill'),source+' → '+env,{onChange,shared:env!=='isolated'})) m.close();
  },{kind:'primary'}));
}
function mcpForm(env,existing,onChange=changed,importing=false) {
  const m=modal(importing?t('导入 MCP 配置','Import MCP configuration'):existing?t('编辑 MCP 配置','Edit MCP configuration'):t('添加 MCP 服务','Add MCP server'),{wide:true});
  const id=input(existing?.id||''),sample=existing?.config||{command:'',args:[]};
  const config=area(JSON.stringify(importing?{id:'',config:{command:'',args:[]}}:sample,null,2),{rows:10,spellcheck:'false'});
  m.body.append(group(importing?null:field(t('服务 ID','Server ID'),id),field(t('配置 JSON','Configuration JSON'),config,t('凭据通过受支持的环境变量名称引用。','Refer to credentials through supported environment variable names.'))));
  if(existing) id.readOnly=true;
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('核对配置','Review configuration'),async()=>{
    const data=parseObject(config.value,'MCP');
    const payload=importing?{environment:env,config:data}:{environment:env,id:need(id.value,'ID'),config:data};
    if(await authorize(importing?'mcp.import':'mcp.save',payload,t('写入 MCP 配置','Write MCP configuration'),t('更改会写入所选客户端配置。','This change writes to the selected client configuration.')+' '+env,{shared:true,onChange}))m.close();
  },{kind:'primary'}));
}
function editSkill(env,data,onChange){
  const m=modal(t('编辑 SKILL.md','Edit SKILL.md'),{wide:true}),content=area(data.content||'',{rows:14,spellcheck:'false'});
  m.body.append(field('SKILL.md',content));
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('核对并保存','Review and save'),async()=>{
    if(await authorize('skills.edit',{environment:env,id:data.id,content:need(content.value,'SKILL.md')},t('保存 Skill 修改','Save Skill changes'),data.name||data.id,{onChange,shared:env!=='isolated'}))m.close();
  },{kind:'primary'}));
}
function toolPermissions(env,d,onChange){
  const m=modal(t('工具权限','Tool permissions'));const allow=area((d.config?.enabled_tools||d.enabled_tools||[]).join('\n')) ,deny=area((d.config?.disabled_tools||d.disabled_tools||[]).join('\n'));
  m.body.append(group(field(t('允许的工具','Enabled tools'),allow,t('每行一个工具名。','One tool name per line.')),field(t('禁用的工具','Disabled tools'),deny)));
  const lines=n=>n.value.split('\n').map(v=>v.trim()).filter(Boolean);
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('核对权限','Review permissions'),async()=>{
    const enabled_tools=lines(allow),disabled_tools=lines(deny);
    if(await authorize('mcp.permissions',{environment:env,id:d.id,enabled_tools,disabled_tools},t('修改工具权限','Change tool permissions'),d.name||d.id,{data:{enabled_tools,disabled_tools},shared:true,onChange}))m.close();
  },{kind:'primary'}));
}
async function probe(env,d,level) {
  if(level!=='config' && !await ask(t('授权协议探测','Authorize protocol probe'),t('这次检测可能启动配置中的命令或连接其端点，并执行 initialize 与 tools/list。','This probe may start the configured command or contact its endpoint, then run initialize and tools/list.')+' '+(d.name||d.id),{data:facts([[t('环境','Environment'),env],[t('服务','Server'),d.id],[t('来源','Source'),d.source],[t('命令或地址','Command or endpoint'),d.command||d.config?.command||d.url||d.config?.url]])}))return;
  const m=modal(t('MCP 分层诊断','MCP diagnostics'),{wide:true});m.body.append(loading());
  try{
    const result=await api('mcp.diagnose',{id:d.id,environment:env,level,authorized:level!=='config'});
    const stages=result.stages||[],tools=result.tools||[];
    const toolRows=tools.map(tool=>[tool.name,tool.description||'—',disclosure(t('参数结构','Input schema'),json(tool.inputSchema||{}))]);
    m.body.replaceChildren(group(h('div',{class:'row wrap'},status(result.status),sub(date(result.observed_at)+' / '+fmt(result.duration_ms)+' ms')),h('p',{class:'notice-box'},t('此处记录 AI Hub 的独立探测。当前客户端会话的识别证据在客户端管理中单列。','These observations belong to the AI Hub probe. Client session evidence is shown separately in Clients.')),
      stages.length?table([t('层级','Stage'),t('状态','Status'),t('证据','Evidence')],stages.map(s=>[fmt(s.stage),status(s.status),fmt(s.detail||'—')])):null,tools.length?table([t('工具','Tool'),t('说明','Description'),t('参数','Parameters')],toolRows):null,
      disclosure(t('原始证据','Raw evidence'),json(result))));
    const safe=tools.filter(tool=>['check_health','health','ping','get_version'].includes(tool.name)&&!(tool.inputSchema?.required?.length));
    if(safe.length){
      const name=select(safe.map(x=>[x.name,x.name]),undefined,t('测试工具','Test tool'));
      m.body.append(disclosure(t('受控测试调用','Controlled test call'),group(field(t('无参数健康工具','No-argument health tool'),name),btn(t('核对测试调用','Review test call'),async()=>{
        const selected=safe.find(tool=>tool.name===name.value);
        const own=d.id==='aihub'&&selected.name==='check_health';
        if(!await ask(t('授权测试调用','Authorize test call'),own?t('将调用 AI Hub 的只读健康检查。','Run the AI Hub read-only health check.'):t('请审阅此服务和工具说明，确认该工具为无副作用的健康查询。授权与当前配置指纹绑定。','Review the server and tool description and confirm this health check is side-effect free. Approval is tied to this configuration fingerprint.'),{data:facts([[t('服务','Server'),d.id],[t('工具','Tool'),selected.name],[t('说明','Description'),selected.description],[t('配置','Configuration'),d.config]]),shared:!own}))return;
        if(!own)await api('mcp.approve_test',{environment:env,id:d.id,tool:selected.name,reviewed_read_only:true,authorized:true});
        receipt(t('测试调用结果','Test call result'),await api('mcp.diagnose',{environment:env,id:d.id,level:'call',tool:selected.name,arguments:{},authorized:true}));
      }))));
    }
  }catch(err){m.body.replaceChildren(failure(err));}
  m.foot.append(btn(t('关闭','Close'),m.close));
}
async function capabilityDetail(kind,env,id) {
  const m=modal(kindLabel(kind)+' '+t('详情','details'),{wide:true});m.body.append(loading());
  const load=async()=>{
    const info=await api(ns(kind)+'.get',{environment:env,id});const d=info.item||info;
    m.el.querySelector('h2').textContent=d.name||d.id;
    const writable=d.mutable!==false&&!d.protected;
    const act=async()=>{await load();changed();};
    const fields=[[t('标识符','Identifier'),d.id],[t('配置环境','Environment'),env],[t('来源','Source'),d.source],[t('作用域','Scope'),localName(d.scope)],[t('配置状态','Configuration'),status(d.state)],[t('客户端识别','Client recognition'),status(d.client_state)],
      [t('受管 / 可变更','Managed / mutable'),fmt(d.managed)+' / '+fmt(d.mutable)],[t('资源路径','Resource path'),d.path||d.local_path||d.location],[t('版本','Version'),d.version],[t('依赖','Dependencies'),d.dependencies],[t('冲突','Conflicts'),d.conflicts]];
    const controls=actions(...(d.enabled==null?[true,false]:[!d.enabled]).map(enabled=>btn(toggleLabel(enabled),
      ()=>applySingleToggle(env,kind,d,enabled,act),{disabled:!(d.toggle_writable??writable),icon:enabled?'play':'stop'})));
    if(kind==='skill'){
      controls.append(btn(d.favorite?t('取消收藏','Remove favorite'):t('收藏','Favorite'),async()=>{await api('skills.favorite',{id,environment:env,favorite:!d.favorite});await act();},{icon:d.favorite?'starred':'star'}));
      if(writable&&d.managed) controls.append(btn(t('编辑','Edit'),()=>editSkill(env,d,act),{icon:'edit'}),btn(t('更新来源','Update from file'),()=>skillInstall(env,d,act)),btn(t('回退版本','Roll back'),()=>authorize('skills.rollback',{id,environment:env},t('回退 Skill','Roll back Skill'),d.name||id,{onChange:act,shared:env!=='isolated'})),btn(t('卸载','Uninstall'),()=>authorize('skills.uninstall',{id,environment:env},t('卸载受管 Skill','Uninstall managed Skill'),t('将移除所选环境中的受管安装。','The managed installation will be removed from the selected environment.')+' '+id,{shared:env!=='isolated',onChange:async()=>{m.close();changed();}}),{kind:'danger-subtle'}));
    }else{
      controls.append(btn(t('配置检查','Check config'),()=>probe(env,d,'config'),{icon:'check'}),btn(t('握手与工具列表','Handshake & list tools'),()=>probe(env,d,'tools'),{icon:'mcp'}),btn(t('导出配置','Export config'),async()=>receipt(t('脱敏配置','Redacted configuration'),await api('mcp.export',{environment:env,id})),{icon:'export'}));
      if(writable) controls.append(btn(t('编辑配置','Edit config'),()=>mcpForm(env,d,act),{icon:'edit'}),btn(t('工具权限','Tool permissions'),()=>toolPermissions(env,d,act)),btn(t('移除配置','Remove config'),()=>authorize('mcp.remove',{id,environment:env},t('移除服务配置','Remove server configuration'),id,{shared:true,onChange:async()=>{m.close();changed();}}),{kind:'danger-subtle'}));
    }
    const reader=h('section',{class:'spaced'},h('h3',{},kind==='skill'?'SKILL.md':t('来源正文','Source document')));
    const body=d.content||'';
    const show=content=>group(actions(btn(t('复制全文','Copy full text'),()=>copyText(content),{icon:'copy'})),h('pre',{class:'plain',tabindex:'0'},content));
    reader.append(body?show(body):loading());
    m.body.replaceChildren(group(d.description?h('p',{},d.description):null,reader,facts(fields),controls,
      d.config?disclosure(t('配置详情','Configuration details'),json(d.config)):null,disclosure(t('发现与检测证据','Discovery evidence'),json(Object.fromEntries(Object.entries(d).filter(([k])=>k!=='content'))))));
    try{
      const archive=await capabilitySource(kind,id,()=>reader.isConnected);
      if(kind==='skill'&&reader.isConnected&&archive?.content){
        const surface=h('div');
        reader.lastElementChild.replaceWith(surface);
        await showSkillReading(surface,archive,()=>surface.isConnected,{textClass:'plain',copy:true});
      }else if(reader.isConnected&&archive?.content)reader.lastElementChild.replaceWith(show(archive.content));
      else if(reader.isConnected&&!body)reader.lastElementChild.replaceWith(sub(t('当前无可离线阅读的来源正文。','An offline source document is not available.')));
    }catch(err){if(reader.isConnected&&!body)reader.lastElementChild.replaceWith(sub(err.message));}
  };
  try{await load();}catch(err){m.body.replaceChildren(failure(err,load));}
  m.foot.append(btn(t('关闭','Close'),m.close));
}
export async function capabilityPage(route,args) {
  const kind=route==='skills'?'skill':'mcp';
  const envs=await api('adapter.environments'),env=args.environment||envs.selected||items(envs)[0]?.id;
  const raw=await api(ns(kind)+'.list',{environment:env});const list=items(raw);
  const envInput=envSelect(envs,env),query=input(args.query||'',{type:'search','aria-label':t('查找能力','Find capabilities'),placeholder:t('搜索名称、路径或来源','Search name, path or source')});
  const scope=select([['',t('全部作用域','All scopes')],...new Set(list.map(x=>x.scope).filter(Boolean))].map(x=>Array.isArray(x)?x:[x,localName(x)]),args.scope||'',t('作用域','Scope'));
  const filter=select([['',t('全部状态','All states')],['on',t('已启用','Enabled')],['off',t('已禁用','Disabled')],['managed',t('仅受管','Managed')],...(kind==='skill'?[['favorite',t('收藏','Favorites')]]:[])],args.status||'',t('状态','State'));
  const go=()=>state.go(route,{environment:envInput.value,query:query.value.trim(),scope:scope.value,status:filter.value});
  for(const c of [envInput,scope,filter])c.addEventListener('change',go);
  const visible=list.filter(x=>(!args.scope||x.scope===args.scope)&&(!args.query||[x.name,x.id,x.path,x.source].some(v=>String(v||'').toLowerCase().includes(args.query.toLowerCase())))&&(!args.status||(args.status==='on'&&x.enabled===true)||(args.status==='off'&&x.enabled===false)||(args.status==='managed'&&x.managed)||(args.status==='favorite'&&x.favorite)));
  const selected=new Set(),checks=[];
  const run=enable=>applyChanges(env,[...selected].map(id=>({kind,id,enabled:enable})),t('批量修改 ','Batch change ')+selected.size+' '+kindLabel(kind));
  const enable=btn(t('启用所选','Enable selected'),()=>run(true),{disabled:true}),disable=btn(t('禁用所选','Disable selected'),()=>run(false),{disabled:true});
  const selectAll=h('input',{type:'checkbox','aria-label':t('选择本页可变更项','Select mutable items')});
  const sync=()=>{enable.disabled=disable.disabled=!selected.size;selectAll.checked=!!checks.length&&selected.size===checks.length;selectAll.indeterminate=!!selected.size&&selected.size<checks.length;};
  selectAll.addEventListener('change',()=>{for(const [id,c] of checks){c.checked=selectAll.checked;if(c.checked)selected.add(id);else selected.delete(id);}sync();});
  const rows=visible.map(x=>{
    const cb=h('input',{type:'checkbox',disabled:x.mutable===false||x.protected,'aria-label':t('选择 ','Select ')+(x.name||x.id),on:{change:()=>{if(cb.checked)selected.add(x.id);else selected.delete(x.id);sync();}}});
    if(!cb.disabled)checks.push([x.id,cb]);
    return [cb,h('div',{},linkButton(x.name||x.id,()=>capabilityDetail(kind,env,x.id),kind),sub(x.source||'')),fmt(localName(x.scope)),x.enabled===true?status('enabled'):x.enabled===false?status('disabled'):status(x.state),status(x.client_state),x.managed?chip(t('受管','Managed'),'accent'):chip(t('发现','Discovered'))];
  });
  const toolbar=h('form',{class:'toolbar',on:{submit:e=>{e.preventDefault();go();}}},envInput,query,h('button',{type:'submit',class:'button'},icon('search'),t('查找','Search')),scope,filter,enable,disable);
  const headActions=kind==='skill'?[btn(t('安装 Skill','Install Skill'),()=>skillInstall(env),{icon:'import',kind:'primary'})]:[btn(t('导入配置','Import config'),()=>mcpForm(env,null,changed,true),{icon:'import'}),btn(t('添加服务','Add server'),()=>mcpForm(env),{icon:'add',kind:'primary'})];
  return [head(kind==='skill'?t('Skill 管理','Skill manager'):t('MCP 管理','MCP servers'),kind==='skill'?t('按环境查看指令集、安装位置与识别证据。','Inspect instructions, install locations and client recognition by environment.'):t('检查服务配置、协议握手与可用工具。','Inspect server configurations, protocol handshakes and tools.'),...headActions),panel(null,h('div',{},toolbar,rows.length?table([selectAll,t('名称','Name'),t('作用域','Scope'),t('配置','Config'),t('客户端','Client'),t('管理','Ownership')],rows):empty(t('没有匹配的能力','No matching capabilities'),t('可更换环境、调整筛选或添加受管资源。','Change the environment or filters, or add a managed resource.')),h('div',{class:'pager'},fmt(visible.length)+' / '+fmt(list.length))))];
}
function addEnvironment(){
  const m=modal(t('添加配置环境','Add environment')),home=input('',{placeholder:'D:\\…'}),label=input(),project=input('',{placeholder:'D:\\…'});
  m.body.append(group(field(t('名称','Name'),label),pathField(t('Codex 配置目录','Codex configuration home'),home,['folder']),field(t('绑定项目（可选）','Project binding (optional)'),project)));
  m.foot.append(btn(t('取消','Cancel'),m.close),btn(t('添加环境','Add environment'),async()=>{
    await api('adapter.environment.add',{home:need(home.value,t('配置目录','a directory')),label:label.value||undefined,project:project.value||undefined});m.close();changed();
  },{kind:'primary'}));
}
export async function clientPage(){
  const envs=await api('adapter.environments');const env=envs.selected||items(envs)[0]?.id;
  const [cap,sync]=await Promise.all([api('adapter.capabilities',{environment:env}),api('adapter.sync',{environment:env})]);
  const selectEnv=id=>async()=>{await api('adapter.environment.select',{environment:id});changed();};
  const rows=items(envs).map(e=>[h('div',{},h('b',{},envLabel(e)),sub(e.home)),localName(e.scope),actions(e.writable?chip(t('可写','Writable'),'accent'):chip(t('只读','Read only')),e.id==='user'?btn(e.writable?t('撤销授权','Revoke access'):t('授权写入','Allow changes'),()=>authorize('adapter.environment.authorize',{environment:e.id,writable:!e.writable},e.writable?t('撤销配置写入授权','Revoke configuration access'):t('授权用户配置写入','Authorize user configuration changes'),t('授权范围为该用户环境的受管配置。其他使用相同配置的会话可能在重载后读取变更。','The grant covers managed settings in this user environment. Other sessions sharing it may read changes on reload.')+' '+e.config_path,{shared:true}),{kind:'text'}):null),e.id===env?chip(t('当前环境','Current'),'good'):btn(t('切换','Select'),selectEnv(e.id))]);
  const candidates=[['gemini','Gemini CLI'],['antigravity','Antigravity'],['claude','Claude Code'],['deepseek','DeepSeek Harness']];
  const other=await Promise.all(candidates.map(([client])=>api('adapter.capabilities',{client})));
  const clientRows=[['Codex',fmt(cap.version),status(cap.state),fmt(cap.observability)],...other.map((c,i)=>[candidates[i][1],fmt(c.version),status(c.state),t('尚未提供适配器','Adapter unavailable')])];
  const restoreSnaps=async()=>{
    const snaps=await api('adapter.snapshots',{environment:env});const m=modal(t('配置快照','Configuration snapshots'),{wide:true});const entries=items(snaps);
    m.body.append(entries.length?table([t('标识','Identifier'),t('时间','Time'),t('操作','Action')],entries.map(s=>[s.id||s.snapshot_id,date(s.time||s.created||s.created_at),btn(t('恢复','Restore'),()=>authorize('adapter.restore',{snapshot_id:s.id||s.snapshot_id,environment:env},t('恢复客户端配置','Restore client configuration'),env,{data:s,shared:true,onChange:async()=>{m.close();changed();}}))])):empty(t('没有配置快照','No configuration snapshots')));
    m.foot.append(btn(t('创建快照','Create snapshot'),async()=>{const r=await api('adapter.snapshot',{environment:env,authorized:true});m.close();receipt(t('快照结果','Snapshot result'),r);}),btn(t('关闭','Close'),m.close));
  };
  return [head(t('客户端管理','Clients'),t('选择配置环境，核对适配器支持范围与同步证据。','Choose a configuration environment and review adapter capabilities and evidence.'),btn(t('添加环境','Add environment'),addEnvironment,{icon:'add',kind:'primary'})),group(
    panel(t('配置环境','Configuration environments'),table([t('名称与路径','Name and path'),t('作用域','Scope'),t('访问','Access'),t('选择','Selection')],rows)),
    panel(t('适配器与同步','Adapter & sync'),h('div',{class:'panel-body spaced'},facts([[t('客户端版本','Client version'),cap.version],[t('当前环境','Current environment'),env],[t('同步时间','Last checked'),date(sync.observed_at)],[t('配置指纹','Config hash'),sync.hash],[t('观测范围','Observability'),cap.observability]]),
      actions(btn(t('检测配置','Validate config'),async()=>receipt(t('配置检测','Configuration check'),await api('adapter.validate',{environment:env})),{icon:'check'}),btn(t('重新读取','Rescan'),async()=>receipt(t('同步结果','Sync result'),await api('adapter.sync',{environment:env})),{icon:'refresh'}),btn(t('配置快照','Config snapshots'),restoreSnaps,{icon:'backup'}),btn(t('注册 AI Hub 入口','Register AI Hub'),()=>authorize('integration.register',{environment:env},t('注册 AI Hub 入口','Register AI Hub integration'),t('将向目标环境注册 AI Hub MCP 与引导 Skill。','AI Hub MCP and its guide Skill will be registered in the target environment.')+' '+env,{shared:true}),{icon:'mcp'})),disclosure(t('完整支持矩阵','Full capability matrix'),json(cap)))),
    panel(t('客户端支持矩阵','Client support matrix'),h('div',{},table([t('客户端','Client'),t('版本','Version'),t('状态','State'),t('观测范围','Observability')],clientRows),h('div',{class:'panel-body'},btn(t('验证独立 Codex 识别','Verify isolated Codex recognition'),()=>authorize('adapter.client_check',{environment:env},t('启动独立 Codex 检测','Start isolated Codex check'),t('将短暂启动受控 App Server，读取此隔离配置的 Skill 和 MCP 识别证据。','Run a short-lived App Server to inspect Skill and MCP recognition in this isolated configuration.'),{shared:false}),{icon:'check',disabled:env!=='isolated'||!cap.installed})))) )];
}
