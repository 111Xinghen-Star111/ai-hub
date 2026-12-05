import {showSkillReading} from './skill-reading.js';
import {api,copyText,h,t,readFullText} from './core.js';
import {imageData,isolateHtml} from './preview.js';
import {cardHeading,heading,icon} from './workspace-visuals.js';

const types={
  component:['网页组件','Web components','blocks'],template:['设计模板','Design templates','template'],
  skill:['Skill 资源','Skill resources','puzzle'],document:['文档','Documents','book'],
  code:['代码','Code','code'],pdf:['PDF','PDF','file'],image:['图像','Images','palette'],mcp:['MCP 资源','MCP resources','plug'],
};
const views={
  search:['Local knowledge / Retrieval','知识库','Knowledge',''],
  components:['Library / Components','组件','Components','component'],
  templates:['Library / Templates','模板','Templates','template'],
  library:['Resources / Skills','Skill 资源库','Skill resources','skill'],
  'mcp-library':['Integrations / Resources','MCP 资源库','MCP resources','mcp'],
  docs:['Docs / Developer guide','开发指南','Developer guide','document'],
};
const name=type=>types[type]?t(...types[type]):type;
const act=(action,args)=>api('knowledge.'+action,args);
const button=(label,fn,other={})=>h('button',{type:'button',class:'btn',on:{click:fn},...other},label);
const pill=label=>h('span',{class:'tag'},label);

// Purpose summaries for the services and repositories documented in the local library.
const mcpDescriptions=new Map([
  ['agent-desktop',['读取 Windows 窗口和控件，并执行点击、输入等操作。','Inspect Windows windows and controls, click, and type.']],
  ['aihub',['搜索本机知识库，读取资源原文，查看 AI Hub 状态。','Search the local library, read source material, and inspect AI Hub status.']],
  ['autocad-mcp',['生成、批量编辑和检查 CAD 图纸，可选用 AutoCAD 引擎处理 DWG。','Generate, batch-edit, and audit CAD drawings, with optional DWG support through AutoCAD.']],
  ['codex-auto-resume-startup',['查看和管理 Windows 登录时启动 Codex 自动恢复的设置。','Manage Codex Auto Resume startup at Windows sign-in.']],
  ['context7',['查询指定软件库的文档和代码示例。','Find documentation and code examples for a specific library.']],
  ['memorysea',['搜索本机记忆和项目资料，保存需要长期保留的信息。','Search local memory and project material, and save information for later use.']],
  ['motion',['查阅 Motion 动画文档、用法示例和现成的界面组件。','Browse Motion animation documentation, examples, and UI components.']],
  ['node_repl',['在同一会话中执行 JavaScript，保留变量供后续操作使用。','Run JavaScript in a persistent session and reuse variables across calls.']],
  ['playwright',['操作浏览器，打开网页、填写表单并检查界面。','Operate a browser, open pages, fill in forms, and inspect interfaces.']],
  ['plugin:codex-app-tools@openai-bundled:codex_app',['管理 Codex 聊天、项目、工作树和定时任务。','Manage Codex chats, projects, worktrees, and scheduled tasks.']],
  ['plugin:codex-auto-resume@codex-auto-resume-windows:codex-auto-resume',['查看因用量限制或临时故障中断的 Codex 任务恢复状态。','Inspect recovery for Codex tasks interrupted by usage limits or temporary failures.']],
  ['plugin:unified-computer-use@openai-bundled:cua_repl',['读取本机应用和浏览器页面，并执行界面操作。','Read local app and browser surfaces and interact with their interfaces.']],
  ['windows-mcp',['读取 Windows 桌面和窗口状态，并操作鼠标、键盘和控件。','Inspect the Windows desktop and operate the mouse, keyboard, and controls.']],
]);
const mcpRepositories=new Map([
  ['https://github.com/cursortouch/windows-mcp','windows-mcp'],
  ['https://github.com/id0o0bi/autocad-mcp','autocad-mcp'],
  ['https://github.com/microsoft/playwright-mcp','playwright'],
  ['https://github.com/motiondivision/ai-kit','motion'],
  ['https://github.com/upstash/context7','context7'],
]);

export function mcpPurpose(row) {
  const original=row.description||'';
  let key;
  if(row.kind==='mcp')key=row.id;
  else if(row.source==='mcp-source')key=row.tags?.find(tag=>tag.startsWith('mcp:'))?.slice(4);
  else if(row.source==='github-repository')key=mcpRepositories.get(row.source_url?.toLowerCase());
  const localized=mcpDescriptions.get(key);
  return localized?t(localized[0],row.source==='github-repository'&&original?original:localized[1]):original;
}

function sourceLink(url,label) {
  try {
    const target=new URL(url);
    if(['https:','http:'].includes(target.protocol)&&!target.username&&!target.password)
      return h('a',{class:'link',href:target.href,target:'_blank',rel:'noopener noreferrer'},label,icon('arrow'));
  } catch { /* Some local sources have no web address. */ }
  return null;
}
const galleryType=type=>type==='component'||type==='template';
const artworkTag=id=>'visual-for:'+id;
const artworkLabel=art=>art.tags?.includes('capture')?t('实机截图','Rendered screenshot'):t('来源预览','Source preview');
async function artworkIndex(){
  const index=new Map();
  let offset=0;
  for(;;){
    const data=await act('resources',{source:'catalog-visual',type:'image',limit:200,offset});
    for(const art of data.items.filter(item=>item.downloaded)){
      for(const tag of art.tags||[])if(tag.startsWith('visual-for:')&&!index.has(tag.slice(11)))index.set(tag.slice(11),art);
    }
    offset+=data.items.length;
    if(!data.items.length||offset>=data.total)return index;
  }
}
async function artworkImage(art,title){
  const data=await act('preview',{id:art.id,version:art.version});
  if(data.kind!=='image'||!imageData(data.data_url))throw Error(t('预览图不可读','Could not read preview image'));
  return h('img',{src:data.data_url,alt:title,decoding:'async'});
}
function officialComponent(row) {
  if(row.source!=='dachuiai')return null;
  try{
    const source=new URL(row.source_url);
    if(source.origin!=='https://www.dachuiai.com'||source.username||source.password)return null;
    const match=/^\/(?:c\/([a-z0-9-]+)\.md|code\/([a-z0-9-]+)\.tsx|components\/([a-z0-9-]+)\/?)$/.exec(source.pathname);
    return match?'https://www.dachuiai.com/components/'+(match[1]||match[2]||match[3])+'/':null;
  }catch{return null;}
}

const hasDetail=row=>galleryType(row.type)&&row.source!=='github-repository';

export async function renderLibraryDetail(kind,id,showCode,ui) {
  const [row,demo]=await Promise.all([act('metadata',{id}),act(kind+'_demo',{id}).catch(()=>({}))]);
  if(!ui.isCurrent())return;
  if(row.type!==kind)throw Error(t('找不到该资源','Resource not found'));
  const template=kind==='template';
  const official=template?null:officialComponent(row);
  const previewPattern=/^\/(component|template)-preview\/[a-f0-9]{64}$/;
  const demoPath=previewPattern.exec(demo.url||'')?.[1]===kind?demo.url:null;
  const prompt=demo.prompt||[
    template?t('以「','Use “')+row.title+t('」为起点，替换示例内容。','” as a starting point and replace the sample content.'):
      t('请在当前项目中加入「','Add “')+row.title+t('」组件。','” to the current project.'),
    row.description,
    t('沿用现有的版式和配色，并处理好窄屏与减少动态效果设置。','Keep the current layout and palette, with responsive and reduced-motion behavior.'),
  ].filter(Boolean).join(' ');
  const content=h('div',{class:'componentContent',id:kind+'Content'});
  const options=new Map();
  const actions=h('div',{class:'componentDetailTabs',role:'group','aria-label':t('详情视图','Detail views')});
  let revision=0,code,frame;
  const getCode=()=>code??=(async()=>{
    if(template&&demo.filename){
      const source=await act('template_code',{id});
      return {resource:{filename:source.filename},body:source.body,abbreviated:source.abbreviated};
    }
    const visual=row.ext==='.md'&&official?await act('resources',{source:'catalog-visual',tag:artworkTag(id),limit:1}).catch(()=>null):null;
    const cover=visual?.items.find(item=>item.downloaded);
    for(const tag of cover?.tags||[]){
      if(!tag.startsWith('visual-for:')||tag===artworkTag(id))continue;
      const sibling=await act('metadata',{id:tag.slice(11)}).catch(()=>null);
      if(sibling?.type==='component'&&sibling.downloaded&&sibling.ext==='.tsx'&&officialComponent(sibling)===official)
        return {resource:sibling,body:await readFullText(sibling,ui.isCurrent)};
    }
    return {resource:row,body:row.downloaded?await readFullText(row,ui.isCurrent):''};
  })().catch(err=>{code=null;throw err;});
  const report=error=>{if(ui.isCurrent())ui.toast(error.message);};
  const copyCode=async data=>{
    const source=data.abbreviated?await act('template_code',{id,full:true}):data;
    if(ui.isCurrent())await copyText(source.body,ui.toast);
  };

  async function display(mode) {
    const step=++revision,current=()=>ui.isCurrent()&&step===revision;
    for(const [key,tab] of options){
      tab.setAttribute('aria-pressed',String(key===mode));
      tab.classList.toggle('active',key===mode);
    }
    frame=null;
    if(mode==='live'&&demoPath){
      frame=h('iframe',{id:kind+'DemoFrame',class:'componentEmbed',title:row.title,
        src:demoPath,referrerpolicy:'no-referrer',sandbox:'allow-scripts'});
      content.replaceChildren(frame);
      return;
    }
    content.replaceChildren(h('p',{class:'componentStatus',role:'status'},t('正在读取本地资源…','Reading local resource…')));
    try{
      if(mode==='code'){
        const data=await getCode();
        if(!current())return;
        content.replaceChildren(h('section',{class:'componentLocal'},
          h('div',{class:'componentLocalHeader'},h('strong',{},data.resource.filename||row.title),
            data.body?button(data.abbreviated?t('复制完整代码','Copy full code'):t('复制代码','Copy code'),
              ()=>copyCode(data).catch(report)):null),
          data.abbreviated?h('p',{class:'muted'},t('此处折叠了较长内容或内嵌资源，复制可获得完整代码。','Long content or embedded assets are folded here. Copy to get the full code.')):null,
          data.body?h('pre',{class:'code',tabindex:'0'},data.body):
            h('p',{class:'muted'},t('代码尚未收录。','Code has not been archived.'))));
        return;
      }
      if(mode==='live'&&row.downloaded&&/\.html?$/i.test(row.ext)){
        const result=await act('preview',{id,version:row.version});
        if(!current())return;
        if(result.kind==='html'){
          content.replaceChildren(isolateHtml(result.html,row.title,{keyboardReading:true}));
          return;
        }
      }
      content.replaceChildren(h('p',{class:'componentStatus'},t('这个资源暂无可运行的演示。','A live demo is unavailable for this resource.')));
    }catch(err){
      if(current())content.replaceChildren(h('p',{class:'componentStatus',role:'status'},err.message));
    }
  }
  function handlePreviewError(event){
    if(frame?.contentWindow&&event.source===frame.contentWindow&&event.data==='aihub-component-error'){
      frame=null;
      content.replaceChildren(h('p',{class:'componentStatus',role:'status'},t('此设备暂时无法运行该演示。','The demo could not run on this device.')));
    }
  }
  window.addEventListener('message',handlePreviewError);
  ui.onDispose(()=>window.removeEventListener('message',handlePreviewError));
  const tabs=[
    ['live',kind+'Live',t('预览','Preview')],
    ['code',kind+'Code',t('代码','Code')],
  ];
  for(const [mode,key,label] of tabs){
    const tab=button(label,()=>void display(mode),{id:key,'aria-controls':kind+'Content'});
    options.set(mode,tab);actions.append(tab);
  }
  ui.main.replaceChildren(h('header',{class:'componentDetailHeader'},
    h('div',{class:'componentDetailIdentity'},
      h('button',{class:'btn',type:'button',id:kind+'Back',on:{click:ui.backDetail}},h('span',{'aria-hidden':'true'},'←'),t('返回','Back')),
      h('div',{},h('h1',{},row.title),row.category?h('span',{class:'muted'},row.category):null)),
    h('div',{class:'componentDetailActions'},actions)),
    h('section',{class:'componentPrompt',id:kind+'Prompt','aria-label':t('提示词','Prompt')},
      h('div',{},h('h2',{},t('你可以说','Example prompt')),h('p',{},prompt)),
      button(t('复制提示词','Copy prompt'),()=>copyText(prompt,ui.toast).catch(report),{id:template?'copyTemplatePrompt':'copyComponentPrompt',class:'btn btn-primary'})),
    content);
  void display(showCode?'code':'live');
}

let lastDetail=0;
export async function openResource(id,ui) {
  const request=++lastDetail;
  const r=await act('metadata',{id,skill_purpose:t(true,false)});
  if(!ui.isCurrent()||request!==lastDetail) return;
  if(hasDetail(r)&&ui.openDetail){ui.openDetail(r.type,id);return;}
  const content=h('section',{class:'docbody live-reader'}),actions=h('div',{class:'actions readerActions'});
  const reader=h('div',{class:'readerSurface','aria-live':'polite'});
  const downloaded=r.downloaded===true;
  const cover=h('div',{hidden:true});
  content.append(h('span',{class:'tileicon'},icon(types[r.type]?.[2]||'file')),h('h2',{},r.title),
    h('p',{},(r.type==='mcp'?mcpPurpose(r):t(r.description_zh||r.description,r.description))||r.filename||''),h('div',{class:'tags'},
      [name(r.type),r.category,r.license,...(r.tags||[])].filter(Boolean).map(pill)),
    h('p',{class:'small muted'},[t('来源','Source')+' · '+r.source,r.author||'',r.filename||''].filter(Boolean).join('  /  ')),
    h('div',{class:'actions'},sourceLink(r.source_url,t('打开来源','Open source')),sourceLink(r.license_url,t('查看许可','License'))),
    cover,actions,reader);
  let readSeq=0;
  const valid=seq=>request===lastDetail&&seq===readSeq&&ui.isCurrent()&&content.isConnected;
  const report=err=>{if(content.isConnected)reader.replaceChildren(h('p',{class:'notice',role:'alert'},err.message));};
  async function read() {
    const seq=++readSeq;
    reader.replaceChildren(h('p',{class:'muted',role:'status'},t('正在读取全文…','Reading full text…')));
    const data=await readFullText(r,()=>valid(seq));
    if(!valid(seq))return;
    if(r.type==='skill'&&data){
      await showSkillReading(reader,{resource:r,content:data},()=>valid(seq));
    }else reader.replaceChildren(h('pre',{class:'code',tabindex:'0'},data||t('资源没有可提取的文本。','No text could be extracted.')));
  }
  async function preview(page=1) {
    const seq=++readSeq;
    const data=await act('preview',{id,page});
    if(!valid(seq))return;
    if(data.kind==='html'){
      reader.replaceChildren(isolateHtml(data.html||data.content,r.title,{keyboardReading:true}));
    } else if(imageData(data.data_url)) reader.replaceChildren(h('img',{src:data.data_url,alt:r.title,style:'max-width:100%'}));
    else if(data.content)reader.replaceChildren(h('pre',{class:'code'},data.content));
    else return read();
    if(data.pages>1)reader.append(h('div',{class:'actions'},button(t('上一页','Previous'),()=>preview(page-1).catch(report),{disabled:page===1}),
      h('span',{},page+' / '+data.pages),button(t('下一页','Next'),()=>preview(page+1).catch(report),{disabled:page>=data.pages})));
  }
  const favorite=button(r.favorite?t('取消收藏','Remove favorite'):t('收藏','Favorite'),async()=>{
    favorite.disabled=true;
    try{
      const saved=await act('annotate',{id,favorite:!r.favorite});
      r.favorite=saved.favorite;favorite.textContent=r.favorite?t('取消收藏','Remove favorite'):t('收藏','Favorite');
      ui.main.dispatchEvent(new Event('knowledge-change'));
    }catch(err){ui.toast(err.message);}finally{favorite.disabled=false;}
  });
  actions.append(favorite);
  ui.openDrawer(name(r.type)||t('资源','Resource'),content);
  if(hasDetail(r)){
    void (async()=>{
      const data=await act('resources',{source:'catalog-visual',type:'image',tag:artworkTag(id),limit:1});
      const art=data.items.find(item=>item.downloaded);
      if(!art||!ui.isCurrent()||!content.isConnected)return;
      const image=await artworkImage(art,r.title);
      if(!ui.isCurrent()||!content.isConnected)return;
      cover.replaceChildren(h('figure',{class:'catalogPreview'},image,h('figcaption',{},artworkLabel(art),
        sourceLink(art.source_url,t('查看图源','View image source')),sourceLink(art.description,t('预览出处','Preview attribution')),
        sourceLink(art.license_url,t('图片许可','Image license')))));
      cover.hidden=false;
    })().catch(()=>{});
  }
  if(!downloaded){reader.append(h('p',{class:'notice'},t('仅保存来源和元数据，资料库中没有本地正文。','Only source metadata is available.')));return;}
  const visual=/^\.(?:html?|png|jpe?g|webp|gif|pdf)$/i.test(r.ext);
  if(visual)actions.prepend(button(t('预览','Preview'),()=>preview().catch(report)));
  if(r.type!=='skill')actions.append(button(t('原文','Source text'),()=>read().catch(report)));
  try {await (visual?preview():read());} catch(err){report(err);}
}


const repositoryTargets={
  skill:['library','Skill 资源库','Skill resources'],
  mcp:['mcp-library','MCP 资源库','MCP resources'],
  component:['components','组件','Components'],
};

export function openRepositoryImport(ui, onSaved=()=>{}) {
  const title=t('导入 GitHub 仓库','Import a GitHub repository');
  const address=h('input',{type:'text',inputmode:'url',placeholder:'https://github.com/owner/repo',maxlength:1600,
    required:true,autocomplete:'off','aria-label':t('GitHub 仓库地址','GitHub repository URL')});
  const inspect=h('button',{class:'btn btn-primary',type:'submit'},t('识别仓库','Inspect repository'));
  const feedback=h('div',{class:'repository-review','aria-live':'polite'});
  const form=h('form',{class:'actions repository-address'},address,inspect);
  const panel=h('section',{class:'docbody repository-import'},h('h2',{},title),
    h('p',{},t('粘贴公开仓库、目录或文件链接。AI Hub 会扫描所在仓库的默认分支，并把所选类别收录到资料库。',
      'Paste a public repository, folder, or file link. AI Hub scans the repository’s default branch and saves the selected categories to the library.')),form,feedback);
  let generation=0;
  const active=turn=>ui.isCurrent()&&panel.isConnected&&turn===generation;
  const showError=(err)=>h('p',{class:'notice',role:'alert'},err.message);
  address.oninput=()=>{generation++;inspect.disabled=false;feedback.replaceChildren();};
  form.onsubmit=async event=>{
    event.preventDefault();
    const turn=++generation;
    const url=address.value;
    inspect.disabled=true;
    feedback.replaceChildren(h('p',{class:'muted',role:'status'},t('正在读取 GitHub 仓库信息…','Reading GitHub repository…')));
    try{
      const review=await act('repository_scan',{url});
      if(!active(turn))return;
      const choices=h('fieldset',{class:'repository-types'},h('legend',{},t('收录到','Save to')));
      const checks=Object.entries(repositoryTargets).map(([kind,[,zh,en]])=>{
        const check=h('input',{type:'checkbox',checked:review.detected.includes(kind),value:kind});
        const signals=review.evidence[kind];
        choices.append(h('label',{class:'repository-choice'},check,h('span',{},h('strong',{},t(zh,en)),
          h('small',{},signals.slice(0,4).join(' · ')||t('可手动选择此类别','You can choose this category manually')))));
        return check;
      });
      const save=button(t('收录所选','Save selected'),async()=>{
        if(!active(turn))return;
        save.disabled=true;address.disabled=true;inspect.disabled=true;
        for(const check of checks)check.disabled=true;
        outcome.replaceChildren(h('p',{role:'status'},t('正在收录…','Saving…')));
        try{
          const saved=await act('repository_import',{url,revision:review.revision,
            types:checks.filter(check=>check.checked).map(check=>check.value)});
          if(!active(turn))return;
          choices.disabled=true;
          save.remove();
          onSaved();
          outcome.replaceChildren(h('p',{},saved.readme_downloaded?t('已收录仓库与可离线阅读的 README。','Repository and offline README saved.'):
            t('已收录仓库链接、版本和识别依据。','Repository link, revision, and evidence saved.')),
            h('div',{class:'actions'},saved.items.map(row=>{
              const [route,zh,en]=repositoryTargets[row.type];
              return button(t('打开 ','Open ')+t(zh,en),()=>ui.go(route));
            })));
        }catch(err){if(active(turn))outcome.replaceChildren(showError(err));}
        finally{
          if(active(turn)){
            address.disabled=false;inspect.disabled=false;
            for(const check of checks)check.disabled=false;
            sync();
          }
        }
      },{class:'btn btn-primary'});
      const outcome=h('div',{class:'repository-outcome','aria-live':'polite'});
      const sync=()=>{save.disabled=!checks.some(check=>check.checked);};
      choices.onchange=sync;
      const description=review.detected.includes('mcp')
        ?mcpPurpose({source:'github-repository',source_url:review.url,description:review.description}):review.description;
      feedback.replaceChildren(...[h('h3',{},review.repo),description?h('p',{class:'muted'},description):null,
        h('p',{class:'small muted'},review.default_branch+' · '+review.revision.slice(0,12)+' · '+review.license),
        review.partial?h('p',{class:'notice'},t('仓库目录过大，本次只核对了部分文件。可以手动补充类别。',
          'The repository tree is large. You can add categories based on the partial scan.')):null,
        review.detected.length?null:h('p',{class:'notice'},t('没有足够证据自动归类，请核对后手动选择。',
          'There was not enough evidence to classify this repository automatically.')),
        choices,save,outcome].filter(Boolean));
      sync();
    }catch(err){if(active(turn))feedback.replaceChildren(showError(err));}
    finally{if(active(turn))inspect.disabled=false;}
  };
  ui.openDrawer(title,panel);
  address.focus({preventScroll:true});
}


export async function renderKnowledge(view,ui) {
  const [caption,title,enTitle,fixedType]=views[view];
  const searchView=view==='search',docsView=view==='docs';
  const input=h('input',{id:'knowledgeInput',type:'search',maxlength:512,'aria-label':t('检索知识库','Search knowledge'),
    placeholder:searchView?t('搜索标题、标签或正文…','Search titles, tags or text…'):t('搜索此分类…','Search this collection…')});
  const restored=ui.restoredKnowledge;
  input.value=restored?.query??(searchView?(ui.opts?.query??''):'');
  const form=h('form',{class:searchView?'kb-search':'field field-sm'},icon('search'),input,
    h('button',{type:'submit',class:searchView?'btn btn-primary btn-sm':'text-btn'},t('检索','Search')));
  let searchMode=restored?.searchMode??'keyword';
  const modes=h('div',{class:'seg seg-sm retrieval-segment',role:'group','aria-label':t('检索方式','Search mode')},
    ...[['keyword',t('关键词','Keyword')],['hybrid',t('混合检索','Hybrid')],['semantic',t('语义检索','Semantic')]].map(([key,label])=>
      button(label,()=>{
        searchMode=key;offset=0;
        for(const option of modes.children){
          const selected=option.dataset.mode===key;
          option.classList.toggle('active',selected);option.setAttribute('aria-pressed',String(selected));
        }
        void update();
      },{'data-mode':key,class:key===searchMode?'active':'','aria-pressed':String(key===searchMode)})));
  const filters=h('div',{class:'filter-chips'}),result=h('div',{'aria-live':'polite'}),status=h('div',{class:'kb-results-head resultsCount',role:'status'});
  const sourcePanel=h('section',{class:'card indexPanel reveal',style:'--d:115ms'},cardHeading('INDEX',t('索引概览','Index overview'),h('span',{class:'pill pill-acid'},t('本地','Local'))));
  const tip=h('section',{class:'card kb-tip reveal',style:'--d:155ms'},h('div',{class:'tip-icon'},icon('sparkles')),
    h('strong',{},t('检索提示','Search tips')),h('p',{},t('可按类型或来源筛选。混合检索会结合本机可用的模型与关键词结果。','Filter by type or source. Hybrid search uses available local models and keyword results.')));
  const guideToc=h('aside',{class:'card guide-toc guideToc reveal'},h('div',{class:'card-kicker'},t('本页目录','On this page')));
  const quickStartCommand='.\\.venv\\Scripts\\python.exe -B launcher.py serve --no-seed --data .\\.work\\guide-local-data';
  const copyCommand=button(t('复制','Copy'),async()=>{
    try{await navigator.clipboard.writeText(quickStartCommand);ui.toast(t('已复制启动命令','Launch command copied'));}
    catch{ui.toast(t('剪贴板不可用','Clipboard unavailable'));}
  },{class:'copy-mini'});
  const quickStart=h('section',{class:'card guide-card reveal',id:'guide-quick'},
    h('div',{class:'guide-title-row'},h('div',{},h('div',{class:'card-kicker'},'QUICK START'),h('h2',{},t('本地快速开始','Local quick start')))),
    h('p',{class:'guide-lede'},t('从 AI Hub 项目目录启动环回服务，样例使用独立数据目录。','Start the loopback service from the AI Hub project with an isolated data directory.')),
    h('div',{class:'guide-steps'},[[t('准备环境','Set up'),t('使用项目虚拟环境','Use the project virtual environment')],
      [t('启动服务','Start the service'),t('选择独立资料目录','Choose an isolated data directory')],
      [t('阅读本地资料','Read the guides'),t('查看模块、配置和调用方法','Inspect modules, settings and actions')]].map(([title,sub],i)=>
        h('div',{class:'guide-step'},h('span',{},'0'+(i+1)),h('div',{},h('strong',{},title),h('small',{},sub))))),
    h('div',{class:'terminal'},h('div',{class:'terminal-head'},h('span',{},h('i',{}),'PowerShell'),copyCommand),h('pre',{},quickStartCommand)));
  const citations=new Map();
  const citationList=h('div',{class:'kb-chips'});
  const copyCitations=h('button',{class:'btn btn-sm btn-primary',type:'button',disabled:true,on:{click:async()=>{
    const text=[...citations.values()].map(row=>`${row.title} — ${row.citation||row.source_url||'resource:'+row.id}`).join('\n');
    try{await navigator.clipboard.writeText(text);ui.toast(t('已复制引用','References copied'));}
    catch{ui.toast(t('剪贴板不可用','Clipboard unavailable'));}
  }}},t('复制引用','Copy references'));
  function drawCitations(){
    citationList.replaceChildren(...(citations.size?[...citations.values()].map(row=>h('span',{class:'kb-chip'},row.title,
      h('button',{type:'button','aria-label':t('移除引用','Remove reference'),on:{click:()=>{citations.delete(row.id);drawCitations();}}},'×'))):
      [h('span',{class:'kb-chip-empty'},t('从上方结果中选择引用','Select references from the results'))]));
    copyCitations.disabled=!citations.size;
    for(const item of result.querySelectorAll('[data-cite]')){
      const cited=citations.has(item.dataset.cite);
      item.classList.toggle('cited',cited);item.setAttribute('aria-pressed',String(cited));
      item.textContent=cited?t('已引用','Cited'):t('引用','Cite');
    }
  }
  const layout=searchView
    ?h('div',{class:'knowledge-grid knowledgeLayout'},h('section',{class:'card kb-main reveal',style:'--d:60ms'},
      h('div',{class:'kb-mode-row'},modes,h('span',{class:'kb-engine'},h('i',{class:'live-dot'}),t('本地检索','Local retrieval'))),form,filters,status,result,
      h('div',{class:'kb-context'},h('div',{class:'kb-context-left'},icon('book'),h('b',{},t('引用','References')),citationList),h('div',{class:'kb-context-right'},copyCitations))),
      h('aside',{class:'kb-side'},sourcePanel,tip))
    :h('div',{class:docsView?'guideLayout':'galleryLayout'},docsView?guideToc:null,
      h('section',{class:docsView?'guide-main':'galleryBody'},docsView?quickStart:null,h('div',{class:'toolbar reveal',style:'--d:60ms'},filters,form),status,result));
  if(docsView)layout.classList.add('guide-layout');
  const archiveLink=h('a',{class:'btn primary',href:ui.manage('library')},icon('plus'),t('导入资源','Import resources'));
  const descriptions={
    search:t('检索本机资料，从匹配片段打开来源和原文。','Search local documents and open the source from a matching excerpt.'),
    components:t('按名称检索网页组件，打开后查看演示、提示词和代码。','Search web components and open their demos, prompts, and code.'),
    templates:t('浏览可复用的网页、演示文稿和应用模板，打开后查看演示、提示词和代码。','Browse reusable sites, slides, and app templates with their demos, prompts, and code.'),
    library:t('浏览本地 Skill 资料与说明。','Browse local Skill resources and instructions.'),
    'mcp-library':t('浏览已收录的 MCP 仓库、文档和来源。','Browse cataloged MCP repositories, documentation and sources.'),
    docs:t('按目录打开本地开发文档，查看完整原文和引用来源。','Open full guides and follow the original sources.'),
  };
  const importGitHub=['search','components','library','mcp-library'].includes(view)
    ?button(t('导入 GitHub 仓库','Import GitHub repository'),
      ()=>openRepositoryImport(ui,()=>ui.main.dispatchEvent(new Event('knowledge-change')))):null;
  ui.main.replaceChildren(heading(caption,t(title,enTitle),descriptions[view],importGitHub,archiveLink),layout);
  let type=restored?.type??fixedType, source=restored?.source??'', category=restored?.category??'',
    favorite=restored?.favorite??false, offset=restored?.offset??0, generation=0, timer;
  ui.captureKnowledge=()=>({query:input.value,searchMode,type,source,category,favorite,offset});
  const categories=[];
  const limit=12;
  const stale=current=>current!==generation||!ui.isCurrent()||!result.isConnected;
  function tabs() {
    const options=searchView?['',...Object.keys(types)]:['',...categories];
    filters.replaceChildren(...options.map(key=>button(key?(searchView?name(key):key):t('全部','All'),()=>{
      if(searchView)type=key;else category=key;
      favorite=false;offset=0;tabs();void update();
    },{class:'filter'+((searchView?key===type:key===category&&!favorite)?' active':''),'aria-pressed':String(searchView?key===type:key===category&&!favorite)})),
    button(t('已收藏','Favorites'),()=>{favorite=!favorite;offset=0;tabs();void update();},
      {class:'filter'+(favorite?' active':''),'aria-pressed':String(favorite)}));
  }
  function selectSource(id) {
    source=id;offset=0;
    for(const entry of sourcePanel.querySelectorAll('[data-source]')) entry.setAttribute('aria-pressed',String(entry.dataset.source===source));
    void update();
  }
  async function loadSources() {
    try {
      const {items}=await act('sources',{});
      if(!ui.isCurrent()||!sourcePanel.isConnected)return;
      const total=items.reduce((sum,row)=>sum+row.resource_count,0);
      const sourceButton=(id,title,count)=>h('button',{type:'button',class:'source','data-source':id,
        'aria-pressed':String(source===id),on:{click:()=>selectSource(id)}},h('span',{class:'source-ico'},icon(id?'file':'database')),
        h('span',{},h('strong',{},title),h('small',{},count+t(' 条',' entries'))),
        h('span',{class:'source-bar'},h('i',{style:'width:'+(total?count/total*100:0)+'%'})));
      sourcePanel.append(h('div',{class:'index-total'},h('b',{},total),h('span',{},t('可检索条目',' searchable entries'))),
        h('div',{class:'sourceList'},sourceButton('',t('全部来源','All sources'),total),items.map(row=>sourceButton(row.id,row.title,row.resource_count))));
    } catch(err) {
      if(ui.isCurrent()&&sourcePanel.isConnected)sourcePanel.append(h('p',{class:'notice'},err.message));
    }
  }
  const artworkNodes=new Map();
  const hasGallery=view==='components'||view==='templates';
  const artwork=hasGallery?artworkIndex().catch(()=>new Map()):Promise.resolve(new Map());
  const observer=hasGallery?new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(!entry.isIntersecting)continue;
      const node=entry.target;
      observer.unobserve(node);
      const item=artworkNodes.get(node);
      if(!item)continue;
      void artworkImage(item.art,item.title).then(img=>{
        if(ui.isCurrent()&&node.isConnected)node.replaceChildren(img,h('span',{class:'catalogArtLabel'},artworkLabel(item.art)));
      }).catch(()=>{if(node.isConnected)node.textContent=t('预览图不可读','Preview unavailable');});
    }
  },{rootMargin:'160px'}):null;
  const artSlot=(row,art)=>{
    const cls='catalogArt'+(view==='templates'?' tpl-art':'');
    const node=h('span',{class:cls+(art?' has-art':'')},art?t('正在读取预览图…','Loading preview…'):
      t('暂无来源预览','No source preview'));
    if(art)artworkNodes.set(node,{art,title:row.title});
    return node;
  };
  function card(r,index,art) {
    const label=name(r.type);
    const open=()=>hasDetail(r)&&ui.openDetail?ui.openDetail(r.type,r.id):openResource(r.id,ui).catch(e=>ui.toast(e.message));
    const attrs={type:'button','data-resource':r.id,on:{click:open}};
    if(searchView)return h('article',{class:'kb-result'},h('button',{...attrs,class:'live-result'},
      h('span',{class:'kb-res-top'},h('span',{class:'kb-res-ico'},icon(types[r.type]?.[2]||'file')),
        h('strong',{class:'kb-res-title'},r.title),h('span',{class:'kb-res-score'},label)),
      h('span',{class:'kb-res-snippet'},r.snippet||r.description||r.filename)),
      h('div',{class:'kb-res-foot'},icon('file'),[r.source,r.category,r.license].filter(Boolean).join(' · '),
        h('button',{class:'kb-cite',type:'button','data-cite':r.id,on:{click:()=>{
          if(citations.has(r.id))citations.delete(r.id);else citations.set(r.id,r);
          drawCitations();
        }}})));
    if(docsView)return h('article',{class:'card guide-card reveal'},cardHeading('DOCUMENT',r.title,h('span',{class:'tag'},r.ext)),
      h('p',{class:'guide-lede'},r.snippet||r.description||r.filename),
      h('button',{...attrs,class:'text-btn'},t('阅读原文','Read source'),icon('arrow')));
    if(r.source==='github-repository')return h('button',{...attrs,class:'skill-card live-result reveal'},
      h('div',{class:'skill-top'},h('span',{class:'skill-icon'},icon('code')),pill('GitHub')),
      h('h3',{},r.title),h('p',{},(r.type==='mcp'?mcpPurpose(r):r.description)||r.source_url),h('div',{class:'skill-tags'},pill(label),pill(r.license)));
    if(view==='components')return h('article',{class:'demo-card reveal',style:'--d:'+(index%6*30+70)+'ms'},
      h('div',{class:'demo-head'},pill(r.category||t('组件','Component')),h('button',{class:'icon-btn sm',type:'button',title:t('打开源文件','Open source file'),'aria-label':t('打开源文件','Open source file'),on:{click:()=>ui.openDetail?ui.openDetail(r.type,r.id,true):open()}},icon('code'))),
      h('button',{...attrs,class:'demo-stage catalogStage','aria-label':r.title},artSlot(r,art)),
      h('div',{class:'demo-foot'},h('h3',{},r.title),h('span',{},r.ext||r.source)));
    if(view==='templates')return h('button',{...attrs,class:'tpl-card live-result reveal',style:'--d:'+(index%6*30+70)+'ms'},artSlot(r,art),
      h('div',{class:'tpl-body'},h('div',{class:'tpl-title-row'},h('strong',{class:'tpl-title'},r.title),h('span',{class:'tpl-arrow'},icon('arrow-up-right'))),
        h('p',{class:'tpl-desc'},r.snippet||r.description||r.filename),h('div',{class:'tpl-meta'},[r.category,r.license].filter(Boolean).map(pill))));
    return h('button',{...attrs,class:'skill-card live-result reveal'},h('div',{class:'skill-top'},h('span',{class:'skill-icon'},icon('sparkles'))),
      h('h3',{},r.title),h('p',{},(r.type==='mcp'?mcpPurpose(r):t(r.description_zh||r.snippet,r.snippet))||r.description||r.filename),h('div',{class:'skill-tags'},[r.category,r.license].filter(Boolean).map(pill)));
  }
  async function update() {
    clearTimeout(timer);
    const current=++generation,query=input.value.trim();
    result.inert=true;result.setAttribute('aria-busy','true');
    try {
      const args={limit,offset,type,favorite,source,category,skill_purpose:view==='library'&&t(true,false)};
      const pending=query?act('search',{...args,query,mode:searchView?searchMode:'keyword',budget:limit*420}):act('resources',args);
      const [data,artById]=await Promise.all([pending,artwork]);
      if(stale(current))return;
      status.textContent=data.total+t(' 个结果',' results')+(data.fallback_reason?' · '+t('实际检索','Search used')+' '+data.mode+' · '+data.fallback_reason:'');
      const gridClass={search:'kb-results',docs:'guide-grid',components:'component-grid',templates:'template-grid',library:'skill-grid','mcp-library':'skill-grid'}[view];
      observer?.disconnect();
      artworkNodes.clear();
      const grid=h('div',{class:gridClass},data.items.map((row,index)=>card(row,index,artById.get(row.id))));
      if(docsView)guideToc.replaceChildren(h('div',{class:'card-kicker'},t('本页目录','On this page')),
        h('nav',{},button(t('快速开始','Quick start'),()=>quickStart.scrollIntoView({block:'start'}),{class:'guideEntry active'}),
          data.items.map(r=>button(r.title,()=>openResource(r.id,ui).catch(e=>ui.toast(e.message)),{class:'guideEntry'}))));
      result.replaceChildren(data.items.length?grid:h('div',{class:'card empty'},t('没有符合条件的资源。','No matching resources.')));
      for(const node of artworkNodes.keys())observer?.observe(node);
      if(searchView)drawCitations();
      if(offset||offset+data.items.length<data.total)result.append(h('div',{class:'actions live-pager'},
        button(t('上一页','Previous'),()=>{offset=Math.max(0,offset-limit);void update();},{disabled:!offset}),
        h('span',{class:'small muted'},(offset+1)+'–'+(offset+data.items.length)+' / '+data.total),
        button(t('下一页','Next'),()=>{offset+=data.items.length;void update();},{disabled:!data.items.length||offset+data.items.length>=data.total})));
    }catch(err){
      if(stale(current))return;
      status.textContent='';result.replaceChildren(h('section',{class:'notice',role:'alert'},err.message,' ',button(t('重试','Retry'),update)));
    }finally{if(!stale(current)){result.inert=false;result.setAttribute('aria-busy','false');}}
  }
  form.onsubmit=e=>{e.preventDefault();offset=0;void update();};
  input.oninput=()=>{
    offset=0;++generation;clearTimeout(timer);result.inert=true;result.setAttribute('aria-busy','true');
    if(searchMode==='keyword'||!searchView||!input.value.trim())timer=setTimeout(update,220);
    else {result.replaceChildren();result.inert=false;result.setAttribute('aria-busy','false');status.textContent=t('按 Enter 开始检索。','Press Enter to search.');}
  };
  ui.main.addEventListener('knowledge-change',update);
  ui.onDispose(()=>{
    ++generation;clearTimeout(timer);observer?.disconnect();artworkNodes.clear();ui.main.removeEventListener('knowledge-change',update);
  });
  tabs();
  if(searchView&&ui.opts?.focusSearch) input.focus({preventScroll:true});
  const loadCategories=async()=>{
    try{
      const {items}=await act('resources',{type:fixedType,limit:200});
      if(!ui.isCurrent()||!result.isConnected)return;
      const counts=new Map();
      for(const row of items)if(row.category)counts.set(row.category,(counts.get(row.category)||0)+1);
      categories.push(...[...counts].sort((a,b)=>b[1]-a[1]).slice(0,5).map(([key])=>key));tabs();
    }catch{ /* The catalog still supports text search and favorites. */ }
  };
  await Promise.all([update(),searchView?loadSources():view==='components'||view==='templates'?loadCategories():null]);
}
