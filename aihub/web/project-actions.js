import {t,api,btn,modal,ask,receipt,input,pathField,area,field,select,state} from './core.js';

export function openProject(){
  const m=modal(t('打开绑定项目','Open bound project'));
  const project=input('');
  m.body.append(pathField(t('项目目录','Project directory'),project,['folder']));
  m.foot.append(btn(t('打开','Open'),async()=>{
    const result=await api('preset.project_open',{project:project.value});
    m.close();await state.refresh();receipt(t('项目切换结果','Project switch result'),result);
  },{kind:'primary'}));
}
export async function grantProject(row){
  if(!row.project)throw Error(t('请先编辑预设并绑定项目目录与目标配置环境。','Bind a project directory and configuration environment first.'));
  const plan=await api('preset.plan',{id:row.id,project:row.project,environment:row.environment||undefined});
  if(plan.blocked){receipt(t('项目绑定检查','Project binding check'),plan);return;}
  if(!await ask(t('授权项目自动切换','Authorize automatic project switch'),t('工作台打开此项目时，可重复应用以下差异。配置变化后需要重新授权。','Opening this project may reuse this exact diff. Configuration changes require fresh approval.'),{data:plan,shared:plan.requires_shared_ack}))return;
  receipt(t('项目授权','Project authorization'),await api('preset.authorize_project',{plan_id:plan.id,authorized:true,ack_shared:plan.requires_shared_ack}));
}
export async function revokeProject(row){
  if(await ask(t('撤销项目授权','Revoke project authorization'),row.project)){
    await api('preset.revoke_project',{project:row.project,authorized:true});
    await state.refresh();
  }
}
export function editPermissions(row){
  const m=modal(t('预设工具权限','Preset tool permissions'));
  const text=area(JSON.stringify(row.permissions||{},null,2),{rows:9});
  m.body.append(field(t('按 MCP 名称设置工具名单','Tool lists by MCP name'),text,
    '{"server": {"enabled_tools": ["tool_name"], "disabled_tools": []}}'));
  m.foot.append(btn(t('保存预设定义','Save preset definition'),async()=>{
    await api('preset.save',{id:row.id,permissions:JSON.parse(text.value)});
    m.close();await state.refresh();
  },{kind:'primary'}));
}
export async function restoreRevision(row){
  const history=await api('preset.history',{id:row.id});
  const m=modal(t('恢复预设版本','Restore preset version'));
  const version=select(history.items.map(v=>[String(v.version),'v'+v.version+' · '+v.name]),String(row.version));
  m.body.append(field(t('历史版本','Revision'),version));
  m.foot.append(btn(t('恢复为新版本','Restore as a new version'),async()=>{
    if(!await ask(t('恢复预设定义','Restore preset definition'),row.name+' · v'+version.value))return;
    const restored=await api('preset.restore_revision',{id:row.id,version:Number(version.value),authorized:true});
    m.close();await state.refresh();receipt(t('恢复结果','Restored'),restored);
  }));
}
