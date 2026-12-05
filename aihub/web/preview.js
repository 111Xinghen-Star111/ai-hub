// Untrusted resource markup stays in an inert template until it has been rebuilt.
// The only rendered copy lives in a script-free frame with an opaque origin.
const htmlNames = new Set('a abbr address article aside b bdi bdo blockquote br button caption cite code col colgroup dd del details dfn div dl dt em fieldset figcaption figure footer h1 h2 h3 h4 h5 h6 header hr i img input kbd label legend li main mark meter nav ol optgroup option output p picture pre progress q s samp section select small span strong style sub summary sup table tbody td textarea tfoot th thead time tr u ul var wbr'.split(' '));
const svgNames = new Set('svg g path circle ellipse line polygon polyline rect title desc defs radialGradient linearGradient stop clipPath'.split(' '));
const htmlAttrs = new Set('class id style dir lang title role open disabled checked selected type value min max step maxlength placeholder rows cols colspan rowspan width height alt scope start reversed'.split(' '));
const svgAttrs = new Set('viewBox preserveAspectRatio d x y x1 x2 y1 y2 cx cy r rx ry points fill fill-rule fill-opacity stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray stroke-opacity opacity transform offset stop-color stop-opacity gradientUnits gradientTransform clip-rule'.split(' '));
const ns = 'http://www.w3.org/2000/svg';
export function imageData(url) {
  return typeof url === 'string' && /^data:image\/(?:png|jpeg|gif|webp|avif|bmp);base64,[A-Za-z0-9+/=\s]+$/i.test(url);
}
function copySafe(input, doc, depth=0) {
  if (depth > 64) return null;
  if (input.nodeType === Node.TEXT_NODE) return doc.createTextNode(input.data);
  if (input.nodeType !== Node.ELEMENT_NODE) return null;
  const name = input.localName;
  const svg = input.namespaceURI === ns;
  if (!(svg ? svgNames : htmlNames).has(name)) return null;
  const result = svg ? doc.createElementNS(ns,name) : doc.createElement(name);
  for (const {name: key, value} of input.attributes) {
    if (name === 'img' && key === 'src' && imageData(value)) result.setAttribute(key,value);
    else if (name === 'input' && key === 'type' && !['text','range','number','checkbox','radio','color'].includes(value)) result.setAttribute('type','text');
    else if (htmlAttrs.has(key) || key.startsWith('aria-') || (svg && svgAttrs.has(key))) result.setAttribute(key,value);
  }
  for (const child of input.childNodes) {
    const safe = copySafe(child,doc,depth+1);
    if (safe) result.append(safe);
  }
  return result;
}
export function isolateHtml(markup,title,{keyboardReading=false}={}) {
  const frame = document.createElement('iframe');
  frame.className = 'preview-frame';
  frame.title = title;
  frame.setAttribute('sandbox','');
  frame.referrerPolicy = 'no-referrer';
  const doc = document.implementation.createHTMLDocument('');
  // A script-free document without controls still needs a keyboard entry point
  // for native PageDown and arrow-key scrolling inside the frame.
  if (keyboardReading) doc.body.tabIndex = 0;
  const csp = doc.createElement('meta');
  csp.httpEquiv = 'Content-Security-Policy';
  csp.content = "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; connect-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'";
  doc.head.prepend(csp);
  const base = doc.createElement('style');
  base.textContent = ':root{color-scheme:light;font:15px/1.6 system-ui,sans-serif}body{padding:12px;overflow-wrap:anywhere}img,svg{max-width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere}table{border-collapse:collapse}td,th{border:1px solid currentColor;padding:.35em .55em}';
  doc.head.append(base);
  const input = document.createElement('template');
  input.innerHTML = String(markup ?? '');
  for (const child of input.content.childNodes) {
    const safe = copySafe(child,doc);
    if (safe) doc.body.append(safe);
  }
  frame.srcdoc = '<!doctype html>'+doc.documentElement.outerHTML;
  return frame;
}
