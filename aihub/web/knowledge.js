import {state,t,api,h,icon,txt,chip,fmt,date,items,json,facts,disclosure,btn,iconBtn,linkButton,actions,panel,head,empty,loading,failure,sub,status,field,input,area,select,check,splitTags,need,modal,ask,receipt,pathField,copyText,table,pageNav,toast,readFullText} from './core.js';
import {imageData,isolateHtml} from './preview.js';

const types={document:['文档','Documents','file'],component:['网页组件','Components','component'],template:['模板','Templates','layer'],skill:['Skill 资源','Skill files','skill'],mcp:['MCP 配置','MCP configs','mcp'],code:['代码','Code','code'],image:['图像','Images','image'],pdf:['PDF','PDF','file']};
export const typeName=key=>types[key]?t(...types[key]):fmt(key);
const typeIcon=key=>types[key]?.[2]||'file';
const options=()=>Object.keys(types).map(k=>[k,typeName(k)]);
const act=(name,args={})=>api('knowledge.'+name,args);
const localeList=v=>Array.isArray(v)?v.join(', '):fmt(v);
const group=(...nodes)=>h('div',{class:'spaced'},nodes);
const done=()=>state.refresh();
const clean=o=>Object.fromEntries(Object.entries(o).filter(([,v])=>v!=='' && v!==undefined && v!==false));

function codeBlock(source) {
  const p=h('pre',{class:'code'}), c=h('code');
  const rx=/(\/\*[\s\S]*?\*\/|<!--[\s\S]*?-->|\/\/[^\n]*|^[ \t]*#[^\n]*)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(\d+(?:\.\d+)?)\b|\b(class|const|def|else|export|false|for|from|function|if|import|interface|let|new|null|return|true|try|var|while|yield)\b/gm;
  let last=0;
  for(const match of source.matchAll(rx)){
    c.append(source.slice(last,match.index),h('span',{class:match[1]?'comment':match[2]?'str':match[3]?'num':'kw'},match[0]));last=match.index+match[0].length;
  }
  c.append(source.slice(last));p.append(c);return p;
}
async function readPanel(resource,current) {
  const source=await readFullText(resource,current);
  const code=resource.type==='code'||resource.type==='component'||/^\.html?$/i.test(resource.ext||'');
  const body=source||t('没有可提取的文本。','There is no extractable text.');
  const full=code&&body.length<=64000?codeBlock(body):h('pre',{class:code?'code':'plain'},body);
  full.tabIndex=0;
  return group(source?actions(btn(t('复制全文','Copy full text'),()=>copyText(source),{icon:'copy'})):null,full);
}
async function previewPanel(id,pageNumber=1) {
  const data=await act('preview',{id,page:pageNumber});
  const r=data.resource||{},target=group();
  if(data.external_dependencies?.length) target.append(h('p',{class:'notice-box warning'},t('外部依赖已隔离','External dependencies are blocked')+' · '+localeList(data.external_dependencies)));
  const kind=String(data.kind||'');
  if(kind==='html'){
    target.append(isolateHtml(data.html??data.content,r.title||t('离线预览','Offline preview')));
  } else if(kind==='image' && imageData(data.data_url)) {
    target.append(h('img',{class:'preview-image',src:data.data_url,alt:r.title||t('资源图像','Resource image')}));
  } else if(kind==='pdf') {
    if(imageData(data.data_url)) target.append(h('img',{class:'preview-image',src:data.data_url,alt:t('PDF 页面','PDF page')+' '+pageNumber}));
    else if(data.content) target.append(h('pre',{class:'plain'},data.content));
    else target.append(empty(t('当前页无可读取文本','No readable text on this page'),t('扫描件可在安装本地页面渲染器后查看。','Install the local page renderer to view scanned pages.')));
    const pages=Number(data.pages)||1;
    const move=async number=>target.replaceWith(await previewPanel(id,number));
    target.append(h('div',{class:'pager'},h('span',{},pageNumber+' / '+pages),actions(btn(t('上一页','Previous'),()=>move(pageNumber-1),{disabled:pageNumber<2}),btn(t('下一页','Next'),()=>move(pageNumber+1),{disabled:pageNumber>=pages}))));
  } else if(kind==='link' || r.downloaded===false) {
    target.append(empty(t('此资源只保存了来源信息','Source metadata only'),r.source_url||r.description||t('当前没有可离线读取的副本。','An offline copy is not available.'),r.source_url?btn(t('复制来源链接','Copy source URL'),()=>copyText(r.source_url),{icon:'copy'}):null,'link'));
  } else {
    const source=String(data.content??'');
    if(source) target.append(kind==='code'?codeBlock(source):h('pre',{class:'plain'},source));
    else target.append(await readPanel(r.id?r:{id}));
  }
  return target;
}
function metaRows(r){
  const known=[
    [t('资源 ID','Resource ID'),r.id],[t('资源类型','Type'),typeName(r.type)],[t('分类','Category'),r.category],[t('标签','Tags'),r.tags],
    [t('作者','Author'),r.author],[t('来源','Source'),r.source],[t('来源地址','Source URL'),r.source_url],
    [t('许可证','License'),r.license],[t('版本','Version'),r.version],['SHA-256',r.sha256],
    [t('本地路径','Local path'),r.local_path],[t('保存状态','Local copy'),r.downloaded],[t('资源状态','Resource status'),localStatus(r)],
    [t('更新于','Updated'),date(r.updated_at)],[t('客户端引用','Client references'),r.references||r.client_references], [t('项目','Project'),r.project]
  ];
  return facts(known);
}
const localStatus=r=>r.state?status(r.state):(r.downloaded===true?status('downloaded'):r.downloaded===false?status('metadata_only'):status('unknown'));
export async function openResource(id,onChange=done) {
  const m=modal(t('资源详情','Resource details'),{wide:true});
  m.body.append(loading());
  try{
    const info=await act('metadata',{id});
    let r=info.resource||info;
    if(!m.el.isConnected) return;
    m.el.querySelector('h2').textContent=r.title||r.id;
    const tabs=h('div',{class:'tabs',role:'group','aria-label':t('详情视图','Resource views')}),pane=group();
    const available=[['preview',t('预览','Preview')],['source',t('原文 / 代码','Source / code')],['metadata',t('元数据','Metadata')],['notes',t('笔记与标签','Notes & tags')],['versions',t('历史版本','Versions')]];
    let active='',loadN=0;
    const render=async tab=>{
      active=tab;const n=++loadN;
      for(const sel of tabs.children) sel.setAttribute('aria-pressed',String(sel.dataset.tab===tab));
      pane.replaceChildren(loading());
      try{
        let content;
        if(tab==='preview') content=await previewPanel(id);
        if(tab==='source') content=await readPanel(r,()=>n===loadN&&m.el.isConnected);
        if(tab==='metadata'){
          const deps=await act('dependencies',{id});content=group(metaRows(r),disclosure(t('依赖与引用','Dependencies & references'),json(deps)),btn(t('校验完整性','Verify integrity'),async()=>receipt(t('完整性校验','Integrity check'),await act('verify',{id})),{icon:'check'}));
        }
        if(tab==='notes'){
          const note=area(r.note),tags=input((r.tags||[]).join(', ')),category=input(r.category||'');
          content=group(field(t('私人笔记','Private note'),note),field(t('标签','Tags'),tags,t('多个标签用逗号分开。','Separate tags with commas.')),field(t('分类','Category'),category),actions(btn(t('保存笔记与标签','Save notes and tags'),async()=>{await act('annotate',{id,note:note.value,tags:splitTags(tags.value),category:category.value});const next=await act('metadata',{id});r=next.resource||next;onChange();toast(t('笔记与标签已保存','Notes and tags saved'));},{kind:'primary',icon:'save'})));
        }
        if(tab==='versions'){
          const history=await act('versions',{id});const rows=items(history).length?items(history):(history.versions||[]);
          content=rows.length?table([t('版本','Version'),'SHA-256',t('操作','Action')],rows.map(v=>[fmt(v.version??v),h('span',{class:'path'},(v.sha256||'—').slice(0,20)),btn(t('恢复此版本','Restore version'),async()=>{
            const ver=v.version??v;if(!await ask(t('恢复资源版本','Restore resource version'),r.title+' / '+ver)) return;
            await act('restore_version',{id,version:ver});onChange();m.close();await openResource(id,onChange);
          },{disabled:String(v.version??v)===String(r.version)})])):empty(t('暂无版本记录','No version history'));
        }
        if(n===loadN && m.el.isConnected) pane.replaceChildren(content);
      }catch(err){if(n===loadN) pane.replaceChildren(failure(err,()=>render(active)));}
    };
    for(const [key,label] of available) tabs.append(h('button',{type:'button',class:'segment','data-tab':key,on:{click:()=>render(key)}},label));
    const favText=()=>r.favorite?t('取消收藏','Remove favorite'):t('收藏','Favorite');
    const fav=btn(favText(),async b=>{await act('annotate',{id,favorite:!r.favorite});const n=await act('metadata',{id});r=n.resource||n;b.replaceChildren(icon(r.favorite?'starred':'star'),favText());onChange();},{icon:r.favorite?'starred':'star'});
    m.body.replaceChildren(group(h('div',{class:'row wrap'},h('div',{class:'tag-set'},chip(typeName(r.type),'accent'),localStatus(r),r.license?chip(r.license):null),sub(fmt(r.source||''))),tabs,pane));
    m.foot.append(fav,btn(t('导出资源','Export resource'),async()=>receipt(t('导出结果','Export result'),await act('export_resources',{ids:[id]})),{icon:'export'}),btn(t('关闭','Close'),m.close));
    const visual=/^\.(?:html?|png|jpe?g|webp|gif|pdf)$/i.test(r.ext);
    await render(visual||!r.downloaded?'preview':'source');
  }catch(err){m.body.replaceChildren(failure(err,()=>{m.close();return openResource(id,onChange);}));}
}
export function openImport(initial='path',onChange=done) {
  const m=modal(t('导入知识','Import knowledge'));
  const tabs=h('div',{class:'tabs'}),form=group();m.body.append(group(tabs,form));
  const switchTo=mode=>{
    tabs.replaceChildren(...[['path',t('文件或目录','File or folder')],['text',t('新建文档','Write a document')],['url',t('网络来源','Web source')]].map(([id,label])=>h('button',{class:'segment',type:'button','aria-pressed':String(id===mode),on:{click:()=>switchTo(id)}},label)));
    m.errors.replaceChildren();form.replaceChildren();m.foot.replaceChildren(btn(t('取消','Cancel'),m.close));
    const path=input('',{placeholder:'D:\\…'}),title=input(),content=area('',{rows:8}),category=input(),tags=input(),type=select([['',t('自动识别','Detect automatically')],...options()],'');
    const url=input('',{type:'url',placeholder:'https://…'}),sourceKind=select([['url','URL'],['llms','llms.txt'],['skill','SKILL.md'],['github','GitHub'],['rss','RSS'],['index',t('自定义索引','Custom index')]],'url');
    if(mode==='path') form.append(pathField(t('本地绝对路径','Local absolute path'),path),field(t('资源类型','Type'),type),field(t('分类','Category'),category),field(t('标签','Tags'),tags));
    if(mode==='text') form.append(field(t('标题','Title'),title),field(t('资源类型','Type'),type),field(t('内容','Content'),content),field(t('标签','Tags'),tags),field(t('分类','Category'),category));
    if(mode==='url') form.append(field(t('来源名称','Source name'),title),field(t('索引或仓库地址','Index or repository URL'),url),field(t('来源类型','Source type'),sourceKind),h('p',{class:'hint'},t('保存来源后，可在来源管理查看许可策略并发起同步。','After adding a source, review its policy and start a sync in Sources.')));
    m.foot.append(btn(mode==='url'?t('添加来源','Add source'):t('保存到知识库','Save to library'),async()=>{
      let result;
      if(mode==='path') result=await act('import_local',clean({path:need(path.value,t('路径','a path')),category:category.value,tags:splitTags(tags.value),type:type.value}));
      if(mode==='text') result=await act('add_text',clean({title:need(title.value,t('标题','a title')),content:need(content.value,t('内容','content')),type:type.value||'document',extension:['component','template'].includes(type.value)?'.html':'.md',category:category.value,tags:splitTags(tags.value)}));
      if(mode==='url') result=await act('add_source',{url:need(url.value,'URL'),title:need(title.value,t('来源名称','a name')),kind:sourceKind.value});
      m.close();onChange();receipt(t('导入结果','Import result'),result);
    },{icon:'import',kind:'primary'}));
  };
  switchTo(initial);
}
async function syncJob(source) {
  if(!await ask(t('同步知识来源','Sync source'),t('将按来源的许可策略连接此地址并下载可保存的内容。','The hub will contact this source and save permitted items.')+' '+(source.url||source.id),{warning:false,label:t('开始同步','Start sync')}))return;
  const job=await act('sync_source',{source:source.id});
  const m=modal(t('同步进度','Sync progress'));m.body.append(loading());
  let timer;
  m.el.addEventListener('close',()=>{clearTimeout(timer);done();},{once:true});
  const update=async data=>{
    if(!m.el.isConnected) return;
    const working=['pending','running','queued','starting','cancelling','cancel_requested'].includes(data.status);
    m.body.replaceChildren(group(h('div',{class:'row'},h('h3',{},source.title||source.id),status(data.status)),facts([[t('处理进度','Progress'),String(data.processed??0)+' / '+(data.total??'—')],[t('新增 / 更新','Added / updated'),String(data.added??0)+' / '+(data.updated??0)],[t('无变化 / 失败','Unchanged / failed'),String(data.unchanged??0)+' / '+(data.failed??0)]]),data.errors?.length?json(data.errors):null));
    m.foot.replaceChildren(working?btn(t('取消同步','Cancel sync'),async()=>{await act('cancel_sync',{id:job.id});await poll();},{kind:'danger-subtle'}):btn(t('关闭','Close'),m.close));
    if(working) {clearTimeout(timer);timer=setTimeout(poll,1300);}
  };
  const poll=async()=>{try{await update(await act('sync_status',{id:job.id}));}catch(err){if(m.el.isConnected)m.body.replaceChildren(failure(err,poll));}};
  await update(job);
}
export async function sourceManager() {
  const m=modal(t('知识来源','Knowledge sources'),{wide:true});m.body.append(loading());
  const load=async()=>{
    try{
      const data=items(await act('sources'));
      const schedule=s=>{
        const edit=modal(t('来源同步周期','Source sync schedule')),minutes=input(s.interval_minutes||0,{type:'number',min:0,max:43200});
        edit.body.append(group(h('h3',{},s.title||s.id),field(t('间隔（分钟）','Interval in minutes'),minutes,t('0 关闭定时同步，启用时为 15 至 43200 分钟。','Use 0 to turn off scheduled sync, or 15–43200 minutes to enable it.'))));
        edit.foot.append(btn(t('取消','Cancel'),edit.close),btn(t('保存周期','Save schedule'),async()=>{await act('set_schedule',{source:s.id,interval_minutes:Number(minutes.value)});edit.close();await load();},{kind:'primary'}));
      };
      const rows=data.map(s=>[h('div',{},h('b',{},s.title||s.id),sub(s.url||s.id)),fmt(s.kind),fmt(s.license||s.policy),date(s.last_sync_at),/^https?:\/\//i.test(s.url||'')?actions(
        btn(t('同步','Sync'),()=>syncJob(s),{icon:'refresh'}),btn(t('定时','Schedule'),()=>schedule(s)),btn(t('检查链接','Check links'),async()=>{if(await ask(t('检查来源链接','Check source links'),s.url,{warning:false}))receipt(t('链接检查','Link check'),await act('check_links',{source:s.id,limit:10}));})):chip(t('本地来源','Local source'))]);
      m.body.replaceChildren(rows.length?table([t('来源','Source'),t('类型','Type'),t('许可 / 策略','License / policy'),t('上次同步','Last sync'),t('操作','Action')],rows):empty(t('暂无知识来源','No sources')));
    }catch(err){m.body.replaceChildren(failure(err,load));}
  };
  m.foot.append(btn(t('添加网络来源','Add web source'),()=>openImport('url',load),{icon:'add'}),btn(t('关闭','Close'),m.close));await load();
}
export async function library(route,args) {
  const comp=route==='components',repo=route==='repository';
  const type=comp?args.type||'component':args.type||'';
  const offset=Math.max(0,Number(args.offset)||0),limit=25;
  const filter={...args,type};delete filter.offset;
  const go=(changes={})=>state.go(route,clean({...filter,offset:0,...changes}));
  const query=input(args.query||'',{type:'search',placeholder:t('搜索标题、正文或代码','Search titles, text or code'),'aria-label':t('搜索资源','Search resources')});
  const sources=await act('sources');
  const result=await act(args.query?'search':'resources',clean({...filter,favorite:args.favorite==='1'||args.favorite===true,recent:args.recent==='1'||args.recent===true,offset,limit}));
  const rows=items(result),sel=new Set();
  const toolbar=h('form',{class:'toolbar',on:{submit:e=>{e.preventDefault();go({query:query.value.trim()});}}},query,h('button',{type:'submit',class:'button'},icon('search'),t('查找','Search')));
  const adv=btn(t('筛选','Filters'),()=>{
    const m=modal(t('筛选资源','Filter resources'));
    const source=select([['',t('所有来源','All sources')],...items(sources).map(s=>[s.id,s.title||s.id])],args.source||'');
    const tag=input(args.tag||''),category=input(args.category||''),project=input(args.project||'');
    const fav=check(t('仅收藏','Favorites only'),args.favorite==='1');
    m.body.append(group(field(t('知识来源','Source'),source),field(t('分类','Category'),category),field(t('标签','Tag'),tag),field(t('项目','Project'),project),fav.el));
    m.foot.append(btn(t('清除筛选','Reset'),()=>{m.close();state.go(route,comp?{type}:{});}),btn(t('应用筛选','Apply filters'),()=>{m.close();go({source:source.value,category:category.value,tag:tag.value,project:project.value,favorite:fav.control.checked?'1':''});},{kind:'primary'}));
  },{icon:'filter'});toolbar.append(adv);
  const selectedLabel=h('span',{class:'sub'}),bulk=btn(t('导出所选','Export selected'),async()=>receipt(t('批量导出结果','Batch export'),await act('export_resources',{ids:[...sel]})),{disabled:true,icon:'export'});
  const update=()=>{selectedLabel.textContent=sel.size?t('已选 ','Selected ')+sel.size:'';bulk.disabled=!sel.size;};
  const picks=[];
  const all=h('input',{type:'checkbox','aria-label':t('选择当前页','Select page')});
  const syncAll=()=>{all.checked=rows.length>0&&sel.size===rows.length;all.indeterminate=sel.size>0&&sel.size<rows.length;update();};
  all.addEventListener('change',()=>{for(const [id,control] of picks){control.checked=all.checked;if(all.checked)sel.add(id);else sel.delete(id);}syncAll();});
  toolbar.append(bulk,selectedLabel);
  const headings=[all,t('资源名称','Resource'),t('类型','Type'),repo?t('版本','Version'):t('来源','Source'),repo?t('完整性','Integrity'):t('保存状态','Local copy')];
  const cells=rows.map(r=>{
    const cb=h('input',{type:'checkbox','aria-label':t('选择 ','Select ')+r.title,on:{change:()=>{if(cb.checked)sel.add(r.id);else sel.delete(r.id);syncAll();}}});picks.push([r.id,cb]);
    const detail=r.snippet||r.description||r.category||'';
    return [cb,h('div',{},linkButton(r.title||r.id,()=>openResource(r.id),typeIcon(r.type)),detail?sub(String(detail).slice(0,150)):null,r.favorite?chip(t('已收藏','Favorite')):null),typeName(r.type),fmt(repo?r.version:r.source),repo?(r.sha256?chip('SHA-256'):localStatus(r)):localStatus(r)];
  });
  const listing=table(headings,cells);listing.classList.add('resource-table');
  const list=panel(null,h('div',{},toolbar,rows.length?listing:empty(t('没有匹配的资源','No matching resources'),args.query?t('试试其他关键词或清除筛选。','Try another term or clear the filters.'):t('导入文件、目录或手动创建第一份资料。','Import a file or folder, or write a document.'),btn(t('导入知识','Import knowledge'),()=>openImport(),{icon:'import'})),pageNav(offset,limit,result.total??rows.length,n=>go({offset:n}))));
  const cats=h('div',{class:'categories'});
  const cat=(name,ic,active,fn)=>h('button',{class:'category',type:'button','aria-pressed':String(active),on:{click:fn}},icon(ic),name);
  if(!comp) cats.append(cat(t('全部资源','All resources'),'library',!type&&!args.favorite&&!args.recent,()=>go({type:'',favorite:'',recent:''})),cat(t('我的收藏','Favorites'),'star',args.favorite==='1',()=>go({favorite:'1',recent:'',type:''})),cat(t('最近访问','Recently opened'),'clock',args.recent==='1',()=>go({recent:'1',favorite:'',type:''})));
  for(const k of Object.keys(types).filter(k=>!comp||['component','template'].includes(k))) cats.append(cat(typeName(k),typeIcon(k),type===k,()=>go({type:k,favorite:'',recent:''})));
  const narrowCat=select([...(comp?[]:[['',t('全部资源','All resources')],['$favorite',t('我的收藏','Favorites')],['$recent',t('最近访问','Recently opened')]]),...options().filter(([k])=>!comp||['component','template'].includes(k))],args.favorite==='1'?'$favorite':args.recent==='1'?'$recent':type,t('浏览分类','Browse by type'));
  narrowCat.classList.add('mobile-category');
  narrowCat.addEventListener('change',()=>go({type:narrowCat.value.startsWith('$')?'':narrowCat.value,favorite:narrowCat.value==='$favorite'?'1':'',recent:narrowCat.value==='$recent'?'1':''}));cats.append(narrowCat);
  const active=[args.source,args.category,args.tag,args.project].filter(Boolean);
  if(active.length) toolbar.append(...active.map(x=>chip(x,'accent')));
  return [head(comp?t('网页组件与模板','Components & templates'):repo?t('资源仓库','Resource repository'):t('知识库','Knowledge library'),comp?t('浏览可复用的界面、实现代码与依赖。','Browse reusable interfaces, source code and dependencies.'):repo?t('查看本地副本、版本、来源与完整性。','Inspect local copies, versions, sources and integrity.'):t('检索、阅读与整理本地资料。','Search, read and organize local resources.'),btn(t('知识来源','Sources'),sourceManager,{icon:'globe'}),btn(t('导入知识','Import knowledge'),()=>openImport(),{icon:'import',kind:'primary'})),h('div',{class:'split'},panel(t('浏览分类','Browse by type'),cats),list)];
}
