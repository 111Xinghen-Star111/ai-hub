import {state,t,h,icon,api,btn,actions,head,panel,facts,txt,sub,table,empty,status,date,bytes,field,check,
  select,input,area,pathField,modal,ask,receipt,setAppearance,toast,json,disclosure,pageNav} from './core.js';
import {openImport,sourceManager} from './knowledge.js';

const body=(...nodes)=>h('div',{class:'panel-body spaced'},nodes);
const refresh=()=>state.refresh();
const quick=(name,desc,ic,fn)=>h('button',{class:'quick-row',on:{click:()=>Promise.resolve(fn()).catch(e=>toast(e.message))}},
  icon(ic),txt(name,desc),icon('chevron'));
function activity(rows){
  if(!rows.length)return empty(t('暂无活动','No activity yet'),t('首次导入、检索或配置变更后可在此查看记录。','Imports, searches and changes appear here.'));
  return table([t('时间','Time'),t('操作','Operation'),t('状态','Status'),t('耗时','Duration')],
    rows.map(row=>[date(row.time),h('span',{title:row.detail||''},row.action),status(row.status),row.duration_ms+' ms']));
}
export async function overviewPage(){
  const [s,environments]=await Promise.all([api('overview'),api('adapter.environments')]);
  const env=environments.items.find(i=>i.id===s.environment);
  const stat=(label,value,note,ic,route)=>h('button',{class:'stat',on:{click:()=>state.go(route)}},
    h('span',{class:'stat-name'},icon(ic),label),h('strong',{},value??'—'),h('small',{},note));
  return [head(t('工作台总览','Workspace overview'),t('此数据目录中的知识、能力和最近活动。','Knowledge, capabilities and recent activity for this data directory.'),
    btn(t('导入资源','Import resources'),()=>openImport('path',refresh),{kind:'primary',icon:'import'})),
    h('section',{class:'panel stats'},stat(t('知识资源','Resources'),s.resources,t('本地仓库条目','Local repository entries'),'library','library'),
      stat(t('已发现 Skill','Discovered skills'),s.skills,(s.enabled_skills??0)+t(' 已启用',' enabled'),'skill','skills'),
      stat(t('MCP 配置','MCP servers'),s.mcp_servers,t('当前环境','Selected environment'),'mcp','mcp'),
      stat(t('待检查','Issues'),s.issues,t('配置、依赖或冲突','Configuration or dependencies'),'health','logs')),
    h('div',{class:'overview-grid'},h('div',{class:'spaced'},
      panel(t('最近活动','Recent activity'),activity(s.activities),btn(t('查看日志','View logs'),()=>state.go('logs'),{kind:'text'})),
      panel(t('快捷操作','Quick actions'),h('div',{},quick(t('同步知识源','Sync sources'),t('查看来源、许可与最近同步记录','Review sources, licenses and sync jobs'),'globe',sourceManager),
        quick(t('选择能力预设','Choose a preset'),t('比较当前环境中的配置差异','Preview changes in the current environment'),'preset',()=>state.go('presets'))))),
      panel(t('当前工作区','Current workspace'),body(h('div',{class:'workspace-label'},icon('client'),txt(env?.label||s.environment,'Codex')),
        facts([[t('当前预设','Preset'),s.current_preset||t('尚未应用','No active preset')],[t('最近同步','Last sync'),date(s.last_sync)],
          [t('受管文件占用','Managed files'),bytes(s.storage_bytes)],[t('数据目录','Data directory'),s.data_dir],[t('版本','Version'),s.version]]),
        btn(t('管理客户端','Manage clients'),()=>state.go('clients'),{icon:'client'}))))];
}
export async function logsPage(args={}){
  const [logs,requests]=await Promise.all([api('logs',{...args,limit:30}),api('approval.list')]);
  const q=input(args.query||'',{type:'search','aria-label':t('筛选日志','Filter logs')});
  const mode=select([['',t('所有状态','All statuses')],['ok',t('成功','Success')],['error',t('失败','Error')],['pending',t('待处理','Pending')]],args.status||'');
  const search=()=>state.go('logs',{query:q.value,status:mode.value});
  const approvals=requests.items.filter(r=>r.state==='pending');
  async function decide(r,allow){
    if(!await ask(allow?t('审核管理请求','Review request'):t('拒绝请求','Deny request'),r.tool,{data:r.arguments,shared:allow}))return;
    const result=await api('approval.decide',{id:r.id,allow,authorized:true,ack_shared:allow});
    if(result.result?.requires_review && await ask(t('写入能力配置','Commit capability changes'),t('核对实际差异后应用。','Review the diff before applying.'),{data:result.result,shared:true})){
      receipt(t('应用结果','Applied'),await api('adapter.commit',{plan_id:result.result.id,authorized:true,ack_shared:true}));
    }else receipt(t('请求记录','Request receipt'),result);
    await refresh();
  }
  return [head(t('运行监控与日志','Monitoring and logs'),'',btn(t('全面检测','Check health'),async()=>receipt(t('检测结果','Health results'),await api('health.check')),{icon:'health'}),
    btn(t('导出日志','Export logs'),async()=>receipt(t('日志导出','Log export'),await api('logs.export',args)),{icon:'export'}),
    btn(t('清理日志','Clear logs'),async()=>{if(await ask(t('清理操作日志','Clear activity history'),t('清除当前数据目录的审计记录。','Clear audit entries in this data directory.'))){await api('logs.clear',{authorized:true});await refresh();}},{icon:'remove'})),
    h('div',{class:'spaced'},panel(t('管理授权','Management requests'),approvals.length?table([t('工具','Tool'),t('提交时间','Submitted'),t('操作','Action')],
      approvals.map(r=>[r.tool,date(r.created),actions(btn(t('审核','Review'),()=>decide(r,true)),btn(t('拒绝','Deny'),()=>decide(r,false)))])):body(sub(t('没有待确认的管理请求。','No pending requests.')))),
      panel(t('操作记录','Activity'),h('div',{},h('form',{class:'toolbar',on:{submit:e=>{e.preventDefault();search();}}},q,mode,h('button',{class:'button',type:'submit'},t('筛选','Filter'))),activity(logs.items),
        pageNav(Number(args.offset)||0,30,logs.total,offset=>state.go('logs',{...args,offset})))) )];
}
export async function backupPage(){
  const [list,cfg]=await Promise.all([api('backup.list'),api('settings.get')]);
  async function create(mode){const res=await api('backup.create',{mode});await refresh();receipt(t('备份完成','Backup created'),res);}
  async function restore(r){
    const verified=await api('backup.inspect',{id:r.id});
    if(await ask(t('恢复到当前数据目录','Restore current data'),cfg.data_dir,{data:verified})){
      const res=await api('backup.restore',{id:r.id,authorized:true});await refresh();receipt(t('恢复记录','Restore receipt'),res);
    }
  }
  async function migrate(){
    const m=modal(t('迁移数据目录','Migrate data directory'));
    const path=input('');m.body.append(pathField(t('空的目标目录','Empty destination directory'),path,['folder']));
    m.foot.append(btn(t('迁移','Migrate'),async()=>{
      if(!await ask(t('确认迁移','Confirm migration'),cfg.data_dir+' → '+path.value))return;
      const res=await api('backup.migrate',{destination:path.value,authorized:true});m.close();receipt(t('迁移记录','Migration receipt'),res);
    },{kind:'primary'}));
  }
  return [head(t('备份与恢复','Backup and restore'),cfg.data_dir,btn(t('重新接入客户端','Reconnect client'),reconnect,{icon:'client'}),btn(t('迁移目录','Migrate data'),migrate,{icon:'folder'}),
    btn(t('增量备份','Incremental backup'),()=>create('incremental'),{icon:'backup'}),btn(t('完整备份','Full backup'),()=>create('full'),{kind:'primary',icon:'backup'})),
    panel(t('备份历史','Backup history'),list.items.length?table([t('创建时间','Created'),t('类型','Mode'),t('文件','Files'),t('大小','Size'),t('操作','Actions')],
      list.items.map(r=>[date(r.created),r.mode==='full'?t('完整','Full'):t('增量','Delta'),r.count,bytes(r.size),actions(
        btn(t('校验','Verify'),async()=>receipt(t('校验结果','Integrity'),await api('backup.inspect',{id:r.id}))),btn(t('恢复','Restore'),()=>restore(r)))])):
      empty(t('还没有备份','No backups yet'),t('完整备份保存受管数据库、资源和可移植配置。','A full backup stores managed databases, resources and portable configuration.')))];
}
async function reconnect(){
  const [catalog,envs]=await Promise.all([api('adapter.recovery_catalog'),api('adapter.environments')]);
  const m=modal(t('重新接入受管能力','Reconnect managed capabilities'),{wide:true});
  const env=select(envs.items.map(e=>[e.id,e.label]),envs.selected);
  m.body.append(field(t('目标环境','Target environment'),env));
  for(const item of catalog.skills||[]){
    m.body.append(quick(item.name,item.version,'skill',async()=>{
      if(!item.available)throw Error(t('未找到完整的归档文件','The skill archive is unavailable'));
      if(await ask(t('安装已恢复的 Skill','Install restored skill'),env.value,{data:item,shared:true}))
        receipt(t('安装结果','Installation result'),await api('skills.install',{source:item.source,environment:env.value,authorized:true,ack_shared:true}));
    }));
  }
  for(const item of catalog.mcp_templates||[]){
    m.body.append(quick(item.id,t('补齐本机路径和配置','Review local paths and configuration'),'mcp',()=>{
      const editor=modal(item.id),config=area(JSON.stringify(item.config,null,2),{rows:12});
      editor.body.append(field(t('本机 MCP 配置','Local MCP configuration'),config));
      editor.foot.append(btn(t('注册模板','Register template'),async()=>{
        const proposal=JSON.parse(config.value);
        if(JSON.stringify(proposal).includes('[已隐藏]'))throw Error(t('请替换已隐藏的配置值','Replace redacted configuration values'));
        if(await ask(t('写入目标环境','Write to target environment'),item.id+' / '+env.value,{shared:true})){
          const result=await api('mcp.save',{id:item.id,environment:env.value,config:proposal,authorized:true,ack_shared:true});
          editor.close();receipt(t('注册结果','Registration result'),result);
        }
      }));
    }));
  }
  if(!catalog.skills?.length&&!catalog.mcp_templates?.length&&!catalog.switches?.length)
    m.body.append(empty(t('当前没有待接入的备份能力','No restored capabilities to reconnect')));
  m.foot.append(btn(t('核对受管开关','Review managed switches'),async()=>{
    const plan=await api('adapter.recovery_plan',{environment:env.value});
    if(await ask(t('受管开关差异','Managed switch diff'),env.value,{data:plan,shared:plan.requires_shared_ack}))
      receipt(t('恢复结果','Restore result'),await api('adapter.commit',{plan_id:plan.id,authorized:true,ack_shared:!!plan.requires_shared_ack}));
  }),btn(t('关闭','Close'),m.close));
}
export async function settingsPage(){
  const [s,service]=await Promise.all([api('settings.get'),api('service.status')]);
  const theme=select([['system',t('跟随系统','System')],['light',t('浅色','Light')],['dark',t('深色','Dark')]],s.theme);
  const language=select([['zh','中文'],['en','English']],s.language);
  const controls={};
  const name={sync_hours:t('定时同步间隔（小时）','Sync interval (hours)'),backup_hours:t('定时备份间隔（小时）','Backup interval (hours)'),
    monitor_minutes:t('定时检测间隔（分钟）','Health interval (minutes)'),log_days:t('日志保留天数','Log retention (days)'),recovery_limit:t('崩溃恢复次数','Crash retry limit')};
  const boxes={keep_background:check(t('关闭窗口后保留后台服务','Keep the service available after closing the window'),s.keep_background),
    autostart:check(t('登录 Windows 时启动','Start at Windows sign-in'),s.autostart),
    mcp_requests:check(t('允许 MCP 提交待审核管理申请','Allow MCP to submit requests for review'),s.mcp_requests)};
  for(const key in name)controls[key]=input(s[key],{type:'number',min:key==='log_days'?1:0});
  async function save(){
    const patch={theme:theme.value,language:language.value};
    for(const k in boxes)patch[k]=boxes[k].control.checked;
    for(const k in controls)patch[k]=Number(controls[k].value);
    if((patch.autostart!==s.autostart||patch.mcp_requests!==s.mcp_requests)&&
       !await ask(t('确认服务设置','Confirm service settings'),t('核对登录启动和管理申请的访问范围。','Review startup and management request access.'),{data:patch}))return;
    const actual=await api('settings.save',{...patch,authorized:true});
    setAppearance(actual);await refresh();toast(t('已保存设置','Settings saved'));
  }
  async function toggle(){
    if(!await ask(t('更改 MCP 服务状态','Change MCP availability'),service.enabled?t('暂停本地知识查询服务。','Stop local knowledge tool calls.'):t('恢复本地知识查询服务。','Resume local knowledge tool calls.')))return;
    await api(service.enabled?'service.stop':'service.start',{authorized:true});await refresh();
  }
  return [head(t('设置','Settings'),s.data_dir,btn(t('保存设置','Save settings'),save,{kind:'primary',icon:'save'})),h('div',{class:'overview-grid'},
    h('div',{class:'spaced'},panel(t('外观与语言','Appearance and language'),body(field(t('主题','Theme'),theme),field(t('语言','Language'),language))),
      panel(t('服务与隐私','Service and privacy'),body(...Object.values(boxes).map(v=>v.el))),
      panel(t('定时任务与保留期','Schedules and retention'),body(sub(t('定时间隔为 0 时关闭对应任务。','An interval of 0 disables that task.')),...Object.entries(name).map(([k,v])=>field(v,controls[k]))))),
    panel(t('本地服务','Local service'),body(facts([['MCP',status(service.enabled?'enabled':'disabled')],['PID',service.pid],[t('进程内存','Process memory'),bytes(service.rss_bytes)],[t('数据目录','Data directory'),s.data_dir]]),
      btn(service.enabled?t('停止 MCP','Stop MCP'):t('启动 MCP','Start MCP'),toggle,{icon:service.enabled?'stop':'play'}),btn(t('维护数据库','Maintain database'),async()=>{
        if(await ask(t('维护数据库','Maintain database'),s.data_dir))receipt(t('维护结果','Maintenance results'),await api('service.maintain',{authorized:true}));
      },{icon:'disk'}),btn(t('清除向量缓存','Clear vector cache'),async()=>{
        if(await ask(t('清除向量缓存','Clear vector cache'),t('后续语义查询会按需重建向量。','Semantic searches will rebuild vectors on demand.')))
          receipt(t('缓存清理','Cache cleanup'),await api('service.clean_cache',{authorized:true}));
      },{icon:'remove'}))))];
}
