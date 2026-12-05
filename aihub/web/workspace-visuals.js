import {h} from './core.js';

const shapes = {
  logo: '<path d="m7 7 10 2-6 9-4-11Z"/><circle cx="7" cy="7" r="2.5" fill="currentColor"/><circle cx="17" cy="9" r="2.5" fill="currentColor"/><circle cx="11" cy="18" r="2.5" fill="currentColor"/>',
  dashboard: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  blocks: '<rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="13" width="8" height="8" rx="1.5"/><path d="M15 3h6v6M21 3l-6 6M3 15h6v6H3z"/>',
  template: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M9 9v11"/>',
  library: '<path d="M4 4h4v16H4zM11 4h4v16h-4zM17 5l3-1 4 15-3 1z"/>',
  book: '<path d="M12 6c-3-3-6-3-10-2v15c4-1 7-1 10 2 3-3 6-3 10-2V4c-4-1-7-1-10 2ZM12 6v15"/>',
  puzzle: '<path d="M4 4h6a3 3 0 1 1 6 0h4v6a3 3 0 1 0 0 6v4h-6a3 3 0 1 0-6 0H4v-6a3 3 0 1 0 0-6z"/>',
  plug: '<path d="M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-7 7v4M5 11a7 7 0 0 0 7 7"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8l10-5Zm-10 9 10 5 10-5M2 16l10 5 10-5"/>',
  activity: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  network: '<rect x="9" y="2" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="16" y="16" width="6" height="6" rx="1"/><path d="M12 8v4H5v4m7-4h7v4"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="m10 2 4 0 1 3 3 1 3-1 2 4-2 2v3l2 2-2 4-3-1-3 1-1 3h-4l-1-3-3-1-3 1-2-4 2-2v-3L1 9l2-4 3 1 3-1z"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10H3z"/>',
  chev: '<path d="m9 18 6-6-6-6"/>',
  chevdown: '<path d="m6 9 6 6 6-6"/>',
  panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
  moon: '<path d="M20 15a9 9 0 0 1-11-11 9 9 0 1 0 11 11Z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9ZM10 21h4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5M5 9a8 8 0 0 1 13-4l2 3M19 15a8 8 0 0 1-13 4l-2-3"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  code: '<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-2-15-4 18"/>',
  box: '<path d="m12 3 9 5v8l-9 5-9-5V8l9-5ZM3 8l9 5 9-5M12 13v8"/>',
  file: '<path d="M5 3h9l5 5v13H5zM14 3v6h5M8 13h8m-8 4h8"/>',
  zap: '<path d="m13 2-9 12h7l-1 8 10-12h-7l1-8Z"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  checkcircle: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  alert: '<path d="m12 3 10 18H2L12 3Zm0 6v5m0 3v.2"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 4 16 4 16 0V5M4 12v7c0 4 16 4 16 0v-7"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m6 8 4 4-4 4m7 0h5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  git: '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="7" r="2"/><path d="M6 7v10m12-8c0 6-12 3-12 8"/>',
  palette: '<path d="M12 3a9 9 0 1 0 0 18h2a2 2 0 0 0 1-4 2 2 0 0 1 1-4h3a2 2 0 0 0 2-2 9 9 0 0 0-9-8Z"/><path d="M7 10h.1M11 7h.1M16 8h.1M7 15h.1"/>',
  bookmark: '<path d="M6 3h12v18l-6-4-6 4z"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V3H3v13h5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  dots: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  monitor: '<rect x="3" y="3" width="18" height="14" rx="2"/><path d="M12 17v4m-5 0h10"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
  shield: '<path d="m12 3 9 4v5c0 5-4 8-9 10-5-2-9-5-9-10V7l9-4Z"/><path d="m8 12 3 3 5-6"/>',
};

const spriteAliases={dashboard:'grid',blocks:'layers',template:'layout',library:'book',puzzle:'sparkles',network:'layers',
  settings:'sliders',chev:'chevron-right',chevdown:'chevron-down',panel:'menu',arrow:'arrow-right',git:'git',
  bookmark:'file',monitor:'server',checkcircle:'check'};
export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('class','i');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  const id='i-'+(spriteAliases[name]||name);
  if(document.getElementById(id)){
    const use=document.createElementNS(svg.namespaceURI,'use');
    use.setAttribute('href','#'+id);svg.append(use);
  }else svg.innerHTML = shapes[name] || shapes.box;
  return svg;
}

export function heading(eyebrow, title, description, ...actions) {
  const [group,detail]=eyebrow.split(' / ');
  return h('header',{class:'page-head reveal'},h('div',{},h('div',{class:'eyebrow'},group,
    detail?h('span',{class:'eyebrow-sep'},' / '):null,detail),
    h('h1',{class:'page-title'},title),h('p',{class:'page-desc'},description)),h('div',{class:'page-actions'},...actions));
}

export function cardHeading(kicker,title,...action) {
  return h('div',{class:'card-head'},h('div',{},h('div',{class:'card-kicker'},kicker),h('h2',{class:'card-title'},title)),action);
}
