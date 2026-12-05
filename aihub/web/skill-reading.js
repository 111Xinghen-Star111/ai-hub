import {api,copyText,h,readFullText,state,t} from './core.js';

export async function showSkillReading(target, original, current, {textClass='code', copy=false}={}) {
  const {resource,content}=original;
  const choices=h('div',{class:'actions skill-reading-tabs',role:'group','aria-label':t('Skill 阅读方式','Skill reading modes')});
  const body=h('div',{class:'skill-reading-pane','aria-live':'polite'});
  const purpose=h('section',{class:'skill-purpose',hidden:true});
  const describe=value=>{
    if(value){
      purpose.replaceChildren(h('h4',{},t('用途','What it does')),h('p',{},value));
      purpose.hidden=false;
    }
  };
  describe(resource.description);
  const actions=new Map();
  let mode='source', turn=0, manual=false;
  let translation=null, figure=null;
  const text=(value,language)=>h('div',{},copy?h('div',{class:'actions'},
    h('button',{type:'button',class:'button',on:{click:()=>copyText(value)}},t('复制全文','Copy full text'))):null,
    h('pre',{class:textClass+(language?' skill-translation':''),tabindex:'0',lang:language},value));

  function add(key,label){
    const button=h('button',{class:'btn button',type:'button','aria-pressed':'false','data-skill-reading':key,
      on:{click:()=>{manual=true;void render(key);}}},label);
    actions.set(key,button);choices.append(button);
  }
  async function render(key){
    mode=key;
    const token=++turn;
    const valid=()=>current()&&token===turn;
    for(const [name,button] of actions)button.setAttribute('aria-pressed',String(name===mode));
    if(key==='source'){body.replaceChildren(text(content));return;}
    body.replaceChildren(h('p',{class:'muted',role:'status'},t('正在读取本地内容…','Reading local content…')));
    try{
      if(key==='translation'){
        const value=await readFullText(translation,valid);
        if(!valid())return;
        body.replaceChildren(h('p',{class:'small muted'},t('简体中文 · 本机机器翻译','Simplified Chinese · Machine-translated locally')),text(value,'zh-CN'));
      }else{
        const image=await api('knowledge.preview',{id:figure.id,version:figure.version});
        if(!valid())return;
        if(image.kind!=='image'||!/^data:image\/(?:png|webp|jpeg);base64,[A-Za-z0-9+/=]+$/.test(image.data_url||''))
          throw Error(t('图解文件不可读。','The illustration could not be read.'));
        body.replaceChildren(h('figure',{class:'skill-diagram'},
          h('img',{src:image.data_url,alt:figure.description||figure.title,decoding:'async'}),
          h('figcaption',{class:'small muted'},figure.description||figure.title)));
      }
    }catch(err){
      if(valid())body.replaceChildren(h('p',{class:'notice',role:'alert'},err.message));
    }
  }
  target.replaceChildren(purpose,choices,body);
  add('source',t('原文','Original'));
  await render('source');
  if(!resource.sha256||!current())return;
  const [localized,illustrated]=await Promise.allSettled([
    api('knowledge.resources',{source:'skill-translation',tag:'original:'+resource.id,limit:1}),
    api('knowledge.resources',{source:'skill-visual',tag:'original-sha:'+resource.sha256,limit:1}),
  ]);
  if(!current())return;
  translation=localized.value?.items.find(row=>row.downloaded&&row.upstream_version===resource.sha256);
  if(translation){
    if(state.lang.startsWith('zh')&&translation.description)describe(translation.description);
    add('translation',t('中文全文','Chinese full text'));
    choices.prepend(actions.get('translation'));
    if(!manual&&state.lang.startsWith('zh'))void render('translation');
  }
  figure=illustrated.value?.items.find(row=>row.downloaded);
  if(figure)add('figure',t('图解','Illustration'));
}

