"""Bounded local resource parsing and inert browser previews."""
import base64
import html
import io
import re
import stat
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath, PureWindowsPath
from xml.etree import ElementTree

from markdown_it import MarkdownIt


MAX_FILE = 12 * 1024 * 1024
MAX_TEXT = 1_500_000
MAX_BATCH = 64 * 1024 * 1024
MAX_ENTRIES = 1500
TEXT = {".txt", ".md", ".markdown", ".mdx", ".rst", ".html", ".htm", ".css", ".js",
        ".jsx", ".ts", ".tsx", ".json", ".yaml", ".yml", ".toml", ".py", ".sql",
        ".xml", ".rs", ".go", ".c", ".cpp", ".h", ".csv", ".sh", ".ps1"}
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
          ".gif": "image/gif"}
EXTENSIONS = TEXT | set(IMAGES) | {".pdf", ".docx", ".odt"}
TYPES = {"document", "component", "template", "skill", "mcp", "code", "image", "pdf"}
BLOCKED = {".git", ".ssh", ".gnupg", ".codex", ".aws", ".azure", ".kube", ".config",
           "node_modules", ".venv", "__pycache__", ".env", "credentials", "credentials.json",
           "auth.json", "tokens.json", "secrets.json", "id_rsa", "id_ed25519", ".npmrc", ".pypirc"}
SECRET = re.compile(r"""(?im)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|authorization|secret[_-]?key|token)\b["']?\s*[:=]\s*["']?)(?:Bearer\s+)?[^\s"'\x60,;}{<>]{4,}""")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)
TOKEN = re.compile(r"\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b")
CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
       "script-src 'none'; connect-src 'none'; frame-src 'none'; object-src 'none'; "
       "base-uri 'none'; form-action 'none'; font-src 'none'; media-src 'none'")


def redact(s):
    return TOKEN.sub("[REDACTED]", SECRET.sub(r"\1[REDACTED]", PRIVATE_KEY.sub("[REDACTED]", s)))


def safe_member(name):
    if not name or len(name) > 500 or "\\" in name or ":" in name or "\x00" in name:
        return False
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or PureWindowsPath(name).drive:
        return False
    return all(part and not part.endswith((" ", ".")) and not sensitive_name(part)
               and not PureWindowsPath(part).is_reserved() for part in p.parts)


def sensitive_name(name):
    n = name.casefold()
    return n in BLOCKED or n.startswith(".env.") or n.endswith((".pem", ".key", ".pfx", ".p12", ".kdbx"))


def is_link(p):
    s = p.lstat()
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s, "st_file_attributes", 0) & 0x400)


def archive_entries(z):
    entries = z.infolist()
    if len(entries) > MAX_ENTRIES:
        raise ValueError("压缩包条目过多")
    total = 0
    seen = set()
    for info in entries:
        name = info.filename.rstrip("/")
        if not safe_member(name) or name.casefold() in seen:
            raise ValueError("压缩包包含越界、敏感、重名或设备路径")
        mode = info.external_attr >> 16
        kind = stat.S_IFMT(mode)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or info.flag_bits & 1:
            raise ValueError("不支持链接、特殊文件或加密压缩包")
        total += info.file_size
        if (info.file_size > MAX_FILE or total > MAX_BATCH
                or (info.file_size > 1_000_000 and info.file_size > max(info.compress_size, 1) * 200)):
            raise ValueError("压缩包超出解压大小或压缩率限制")
        seen.add(name.casefold())
    return [x for x in entries if not x.is_dir()]


def infer_type(name, supplied=None):
    if supplied and supplied not in TYPES:
        raise ValueError("未知的资源类型")
    if supplied:
        return supplied
    f = PurePosixPath(name)
    ext = f.suffix.lower()
    if f.name.lower() == "skill.md":
        return "skill"
    if f.name.lower() in {"mcp.json", ".mcp.json", "mcp.toml"}:
        return "mcp"
    if ext in IMAGES:
        return "image"
    if ext == ".pdf":
        return "pdf"
    if ext in {".htm", ".html"}:
        return "template"
    if ext in {".tsx", ".jsx"}:
        return "component"
    if ext in TEXT - {".txt", ".md", ".markdown", ".mdx", ".rst", ".csv"}:
        return "code"
    return "document"


def decode(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\x00" in data:
        raise ValueError("文件含有二进制内容")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("文本编码无法识别")


def office_text(data, ext):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        archive_entries(z)
        member = "word/document.xml" if ext == ".docx" else "content.xml"
        xml = z.read(member)
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)", xml, re.I):
        raise ValueError("文档不接受外部实体")
    root = ElementTree.fromstring(xml)
    if ext == ".docx":
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p"))
    return "\n".join("".join(p.itertext()) for p in root.iter() if p.tag.endswith(("}p", "}h")))


def pdf_reader(data):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("PDF 已加密")
    if len(reader.pages) > 500:
        raise ValueError("PDF 超过 500 页")
    return reader


def extract(data, ext):
    if len(data) > MAX_FILE or ext not in EXTENSIONS:
        raise ValueError("资源格式或容量超出支持范围")
    if ext in IMAGES:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 30_000_000 or Image.MIME.get(im.format) != IMAGES[ext]:
                raise ValueError("图片类型不符或尺寸过大")
            im.verify()
        return data, ""
    if ext == ".pdf":
        reader = pdf_reader(data)
        parts, chars = [], 0
        for page in reader.pages:
            txt = page.extract_text() or ""
            chars += len(txt)
            if chars > MAX_TEXT:
                raise ValueError("PDF 提取文本过长")
            parts.append(txt)
        text = "\n\n".join(parts)
    elif ext in {".docx", ".odt"}:
        text = office_text(data, ext)
    else:
        text = decode(data)
    if len(text) > MAX_TEXT:
        raise ValueError("文本超过单文件字符限制")
    clean = redact(text)
    if clean != text:
        if ext not in TEXT:
            raise ValueError("文档含可识别凭据，请移除后重新导入")
        data = clean.encode("utf-8")
    return data, clean


class InertHTML(HTMLParser):
    """Allow only inert structural elements and local styling, within an opaque frame."""
    allowed = set(("article section header footer main nav aside div span p h1 h2 h3 h4 h5 h6 pre code "
                   "blockquote ul ol li strong em b i small sub sup br hr table thead tbody tr th td "
                   "caption colgroup col details summary figure figcaption time mark dl dt dd label "
                   "fieldset legend button a img style s u kbd samp abbr hr progress meter hgroup").split())
    drop = {"script", "iframe", "object", "embed", "svg", "math", "template", "noscript",
            "textarea", "title", "video", "audio", "canvas"}
    void = {"br", "hr", "img", "col", "embed"}
    attributes = {"class", "id", "title", "lang", "dir", "style", "role", "open", "colspan",
                  "rowspan", "alt", "aria-label", "aria-hidden", "width", "height", "value", "max"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output, self.blocked, self.references = [], [], set()
        self.style = False

    def css(self, value):
        if re.search(r"(?i)(?:url\s*\(|@import|image-set\s*\(|src\s*\()", value):
            self.references.add("CSS 外部或引用资源")
            return ""
        return value

    def handle_starttag(self, tag, attrs):
        if tag in self.drop or self.blocked:
            if tag in self.drop and tag not in self.void:
                self.blocked.append(tag)
            return
        rendered = []
        for key, value in attrs:
            value = value or ""
            if key in {"src", "href", "srcset", "action", "poster"} and value and not value.startswith(("#", "data:")):
                self.references.add("外部或相对路径资源")
            if tag == "img" and key == "src" and re.fullmatch(r"data:image/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=\s]+", value, re.I):
                rendered.append(' src="' + html.escape(value, quote=True) + '"')
            if key in self.attributes:
                val = self.css(value) if key == "style" else value
                rendered.append(' ' + key + '="' + html.escape(val, quote=True) + '"')
        if tag in self.allowed:
            self.output.append("<" + tag + "".join(rendered) + ">")
            self.style = tag == "style" or self.style

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
        elif tag in self.allowed and tag not in self.void:
            self.output.append("</" + tag + ">")
            if tag == "style":
                self.style = False

    def handle_data(self, data):
        if not self.blocked:
            self.output.append(self.css(data).replace("<", "") if self.style else html.escape(data))


def html_frame(markup):
    parser = InertHTML()
    parser.feed(markup)
    parser.close()
    page = ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="' + CSP + '">'
            '<meta name="referrer" content="no-referrer"><style>body{font:15px/1.5 system-ui,sans-serif;'
            'overflow-wrap:anywhere}pre{white-space:pre-wrap}img{max-width:100%}</style></head><body>'
            + "".join(parser.output) + '</body></html>')
    return {"kind": "html", "html": page, "external_dependencies": sorted(parser.references)}


def preview(data, ext, text, page=1):
    if ext in {".html", ".htm"}:
        return html_frame(text)
    if ext in {".md", ".mdx", ".markdown"}:
        return html_frame(MarkdownIt("commonmark", {"html": False, "maxNesting": 30}).render(text))
    if ext in IMAGES:
        return {"kind": "image", "mime": IMAGES[ext],
                "data_url": "data:" + IMAGES[ext] + ";base64," + base64.b64encode(data).decode()}
    if ext == ".pdf":
        reader = pdf_reader(data)
        if not 1 <= page <= len(reader.pages):
            raise ValueError("页码超出范围")
        result = {"kind": "pdf", "page": page, "pages": len(reader.pages),
                  "content": (reader.pages[page-1].extract_text() or "")[:50_000]}
        try:
            import pypdfium2 as pdfium
        except ImportError:
            return result
        with pdfium.PdfDocument(data) as pdf:
            pdf_page = pdf[page - 1]
            try:
                scale = min(1.5, 1350 / max(pdf_page.get_size()))
                bmp = pdf_page.render(scale=scale)
                try:
                    buf = io.BytesIO()
                    bmp.to_pil().save(buf, format="PNG")
                finally:
                    bmp.close()
            finally:
                pdf_page.close()
        result["data_url"] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        return result
    return {"kind": "code" if ext in TEXT - {".txt", ".rst", ".csv"} else "text", "content": text}
